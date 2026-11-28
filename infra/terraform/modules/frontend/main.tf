# CloudFront in front of everything, on its free *.cloudfront.net HTTPS address.
#   /        -> S3 (the built React app; private bucket, readable only by this distribution
#               through Origin Access Control)
#   /api/*   -> the ALB (no caching; "/api" is stripped, the X-Origin-Verify header added)
#
# Two CloudFront Functions replace what nginx does locally:
#   spa  - a path without a file extension (/library, /auth/callback) serves /index.html, so deep
#          links work. (CloudFront's distribution-wide custom error pages would also rewrite the
#          API's own 403/404 responses into index.html, which is why a function is used instead.)
#   api  - /api/documents -> /documents before the request reaches the backend

data "aws_cloudfront_cache_policy" "optimized" {
  name = "Managed-CachingOptimized"
}

data "aws_cloudfront_cache_policy" "disabled" {
  name = "Managed-CachingDisabled"
}

data "aws_cloudfront_origin_request_policy" "all_viewer_except_host" {
  name = "Managed-AllViewerExceptHostHeader"
}

data "aws_cloudfront_response_headers_policy" "security" {
  name = "Managed-SecurityHeadersPolicy"
}

# ---------------------------------------------------------------------- site bucket
resource "aws_s3_bucket" "site" {
  #checkov:skip=CKV_AWS_18:Access logs need a separate log bucket; CloudFront is the only reader
  #checkov:skip=CKV_AWS_144:Rebuilt from git on every deploy; no replica needed
  #checkov:skip=CKV_AWS_145:SSE-S3 so CloudFront OAC can read without a KMS grant
  #checkov:skip=CKV2_AWS_61:Objects are replaced on every deploy
  #checkov:skip=CKV2_AWS_62:No consumers for bucket events
  #checkov:skip=CKV_AWS_21:Build output, reproducible from git
  bucket        = var.bucket_name
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "site" {
  bucket                  = aws_s3_bucket.site.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "site" {
  bucket = aws_s3_bucket.site.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "site" {
  bucket = aws_s3_bucket.site.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256" # CloudFront OAC reads SSE-S3 objects without a KMS grant
    }
  }
}

resource "aws_cloudfront_origin_access_control" "site" {
  name                              = "${var.name}-site"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_s3_bucket_policy" "site" {
  bucket = aws_s3_bucket.site.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "CloudFrontRead"
        Effect    = "Allow"
        Principal = { Service = "cloudfront.amazonaws.com" }
        Action    = "s3:GetObject"
        Resource  = "${aws_s3_bucket.site.arn}/*"
        Condition = { StringEquals = { "AWS:SourceArn" = aws_cloudfront_distribution.this.arn } }
      },
      {
        Sid       = "DenyInsecureTransport"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"
        Resource  = [aws_s3_bucket.site.arn, "${aws_s3_bucket.site.arn}/*"]
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      },
    ]
  })
  depends_on = [aws_s3_bucket_public_access_block.site]
}

# ---------------------------------------------------------------------- functions
resource "aws_cloudfront_function" "spa" {
  name    = "${var.name}-spa"
  runtime = "cloudfront-js-2.0"
  publish = true
  code    = <<-JS
    function handler(event) {
      var r = event.request;
      var last = r.uri.split("/").pop();
      if (last.indexOf(".") === -1) { r.uri = "/index.html"; }
      return r;
    }
  JS
}

resource "aws_cloudfront_function" "api" {
  name    = "${var.name}-api"
  runtime = "cloudfront-js-2.0"
  publish = true
  code    = <<-JS
    function handler(event) {
      var r = event.request;
      r.uri = r.uri.replace(/^\/api/, "") || "/";
      return r;
    }
  JS
}

# ---------------------------------------------------------------------- distribution
resource "aws_cloudfront_distribution" "this" {
  #checkov:skip=CKV_AWS_86:Access logging needs a log bucket; enable for production
  #checkov:skip=CKV_AWS_310:Two distinct origins (site, API); failover between them is meaningless
  #checkov:skip=CKV_AWS_374:No geo restriction for a public demo
  #checkov:skip=CKV_AWS_174:The default *.cloudfront.net certificate can't set a minimum TLS version; a custom domain + ACM certificate can
  #checkov:skip=CKV_AWS_68:WAF (~USD 5+/month) is the production next step
  #checkov:skip=CKV2_AWS_47:See CKV_AWS_68
  #checkov:skip=CKV2_AWS_42:No custom domain in the demo (docs/infra.md)
  enabled             = true
  comment             = var.name
  default_root_object = "index.html"
  price_class         = "PriceClass_100" # North America + Europe edges: cheapest
  http_version        = "http2and3"
  is_ipv6_enabled     = true

  origin {
    origin_id                = "site"
    domain_name              = aws_s3_bucket.site.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.site.id
  }

  origin {
    origin_id   = "api"
    domain_name = var.alb_dns_name
    custom_header {
      name  = "X-Origin-Verify"
      value = var.origin_verify_secret
    }
    custom_origin_config {
      http_port                = 80
      https_port               = 443
      origin_protocol_policy   = "http-only"
      origin_ssl_protocols     = ["TLSv1.2"]
      origin_read_timeout      = 60 # max without a quota increase; SSE keeps the stream busy
      origin_keepalive_timeout = 60
    }
  }

  default_cache_behavior {
    target_origin_id           = "site"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = data.aws_cloudfront_cache_policy.optimized.id
    response_headers_policy_id = data.aws_cloudfront_response_headers_policy.security.id
    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.spa.arn
    }
  }

  ordered_cache_behavior {
    path_pattern               = "/api/*"
    target_origin_id           = "api"
    viewer_protocol_policy     = "https-only"
    allowed_methods            = ["DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = false # don't buffer the SSE stream for compression
    cache_policy_id            = data.aws_cloudfront_cache_policy.disabled.id
    origin_request_policy_id   = data.aws_cloudfront_origin_request_policy.all_viewer_except_host.id
    response_headers_policy_id = data.aws_cloudfront_response_headers_policy.security.id
    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.api.arn
    }
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true
  }
}
