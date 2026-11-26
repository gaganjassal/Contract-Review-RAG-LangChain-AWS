# deploy -> demo -> destroy. Each target runs the PowerShell script of the same name
# (pwsh runs on Windows, macOS and Linux). Set AWS_PROFILE first.
#
#   make bootstrap   one time: state bucket, GitHub OIDC roles, budget alert
#   make github-secrets  one time: copy role ARNs, state bucket and API keys into GitHub
#   make plan        show what deploy would change (no changes made)
#   make deploy      registry, image, secrets, infrastructure, web app, sample library
#   make smoke       end-to-end check through CloudFront (API + browser) as a signed-in user
#   make destroy     remove everything, then prove nothing billable is left
#   make leftovers   just the "nothing left?" check

PWSH := pwsh -NoProfile -File

.PHONY: bootstrap github-secrets plan deploy seed smoke destroy leftovers

bootstrap:
	$(PWSH) scripts/aws/bootstrap.ps1

github-secrets:
	$(PWSH) scripts/aws/github-secrets.ps1

plan:
	$(PWSH) scripts/aws/plan.ps1

deploy:
	$(PWSH) scripts/aws/deploy.ps1

seed:
	$(PWSH) scripts/aws/seed.ps1

smoke:
	$(PWSH) scripts/aws/smoke.ps1 -Ui

destroy:
	$(PWSH) scripts/aws/destroy.ps1

leftovers:
	$(PWSH) scripts/aws/leftovers.ps1
