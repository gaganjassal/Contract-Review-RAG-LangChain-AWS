"""Where the original uploads (PDF / DOCX / Markdown, one per contract version) are kept.

    FILE_STORE=db  in Postgres (`document_files.data`) - simple, fine for local work
    FILE_STORE=s3  in an S3 bucket (KMS-encrypted, private) - the deployed setup; the database
                   keeps only the clause text and vectors, and backups stay small

Object layout: s3://<bucket>/contracts/<contract_id>/v<version>/<filename>
"""

from __future__ import annotations

from typing import Protocol

from app.core.config import Settings


class FileStore(Protocol):
    def put(
        self, contract_id: str, version: int, filename: str, content_type: str, data: bytes
    ) -> None: ...

    def get(self, contract_id: str, version: int) -> dict | None: ...

    def delete_contract(self, contract_id: str) -> None: ...


class S3FileStore:
    def __init__(self, bucket: str, client=None, region: str | None = None) -> None:
        if client is None:
            import boto3

            client = boto3.client("s3", region_name=region)
        self.bucket = bucket
        self.s3 = client

    @staticmethod
    def _prefix(contract_id: str, version: int | None = None) -> str:
        base = f"contracts/{contract_id}/"
        return base if version is None else f"{base}v{version}/"

    def put(
        self, contract_id: str, version: int, filename: str, content_type: str, data: bytes
    ) -> None:
        # One object per version: replace whatever was there (re-uploads overwrite).
        self._delete_prefix(self._prefix(contract_id, version))
        self.s3.put_object(
            Bucket=self.bucket,
            Key=self._prefix(contract_id, version) + filename,
            Body=data,
            ContentType=content_type,
        )

    def get(self, contract_id: str, version: int) -> dict | None:
        listed = self.s3.list_objects_v2(
            Bucket=self.bucket, Prefix=self._prefix(contract_id, version)
        )
        objects = listed.get("Contents", [])
        if not objects:
            return None
        key = objects[0]["Key"]
        obj = self.s3.get_object(Bucket=self.bucket, Key=key)
        return {
            "filename": key.rsplit("/", 1)[-1],
            "content_type": obj.get("ContentType", "application/octet-stream"),
            "data": obj["Body"].read(),
        }

    def delete_contract(self, contract_id: str) -> None:
        self._delete_prefix(self._prefix(contract_id))

    def _delete_prefix(self, prefix: str) -> None:
        token = None
        while True:
            kwargs = {"Bucket": self.bucket, "Prefix": prefix}
            if token:
                kwargs["ContinuationToken"] = token
            page = self.s3.list_objects_v2(**kwargs)
            keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if keys:
                self.s3.delete_objects(Bucket=self.bucket, Delete={"Objects": keys})
            if not page.get("IsTruncated"):
                return
            token = page.get("NextContinuationToken")


def build_file_store(settings: Settings) -> FileStore | None:
    """None = keep files in Postgres (the ClauseStore default)."""
    if settings.file_store == "db":
        return None
    if not settings.s3_documents_bucket:
        raise ValueError("FILE_STORE=s3 needs S3_DOCUMENTS_BUCKET")
    return S3FileStore(settings.s3_documents_bucket, region=settings.aws_region)
