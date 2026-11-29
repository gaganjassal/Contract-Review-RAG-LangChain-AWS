# Project maturity: one score for the whole project

<!-- maturity-rubric-version: 3 -->

`assess-metrics` scores a project as its one primary type. This rubric scores
**everything the project contains**: the domain it is about, the other
technology it uses, whether it actually works, its code quality and its
security. The domain the project is about counts most, but every other area
still counts.

Same rules as the metrics rubric:

1. **Rate the artifact, not the effort.**
2. **Never round up.** A partly met gate is not met. The overall score is
   floored to one decimal, and that exact score is what assessments are
   compared on. Only its display is rounded (see below).
3. **Evidence or it did not happen.** Every gate records how it was checked.
   A gate only the README claims never passes.

Documentation quality is deliberately **not** scored: the assistant that
scores the project can also write its docs, so the score would grade its own
work. What is scored is whether the docs are *true*: the Works gates follow
the README on a clean clone and fail when a step is wrong.

## Areas

| Area | Kind | Applies when | Weight |
|---|---|---|---|
| **Works** | core | always | 2 |
| **Quality** | core | always | 1 |
| **Security** | core | always | 1 |
| **Infrastructure** | domain | Terraform, CDK, CloudFormation, SAM, Bicep, Kubernetes manifests | 3 if primary, else 1 |
| **LLM / agents** | domain | LLM SDKs, LangGraph/LangChain, RAG, tools | 3 if primary, else 1 |
| **ML model** | domain | training code, a model artifact, an evaluation metric | 3 if primary, else 1 |
| **App / API** | domain | an API, UI, CLI or package people call | 3 if primary, else 1 |
| **Data** | domain | databases, migrations, pipelines, dbt, ETL | 3 if primary, else 1 |

The **primary** area is the one the project is about (the same choice as
`type.primary` in `docs/metrics.json`). Exactly one domain area is primary.
Domain areas the project does not contain are marked not applicable and leave
the average untouched.

## Area level

Each area is scored 1 to 5 on fixed gates. An area is at the **highest level
whose gates, and every gate below it, are all met**. Level 1 means the area is
present but its level 2 gates are not all met.

How a gate was checked (`how`):

| how | Means | Can pass? |
|---|---|---|
| `ran` | You ran it in this assessment (tests, plan, demo, scan) | yes |
| `user-ran` | The user ran it and reported the result (cloud deploys, paid calls) | yes |
| `static` | You read the code or config and it is there | yes, except gates marked *run it* |
| `n/a` | The gate does not apply here, with the reason in `evidence` | yes |
| `claimed` | Only the docs say so | **no** |
| `missing` | Not there | no |

Gates marked *run it* need `ran` or `user-ran`. Never run anything that needs
cloud credentials, costs money or changes shared state: list it for the user
to run, and keep the gate `missing` until they report back.

## Overall score

    overall = sum(level × weight) / sum(weight), over the areas that apply

- **Works caps it:** the overall can be at most one level above Works. A
  project that does not run is not mature, however good the rest looks.
- **Floored to one decimal** (2.79 → 2.7). This **exact score** is kept in
  `result.overall` for calculation only: the next assessment is compared
  with it, and `main` is only ever replaced by a score that is not lower. It
  is never displayed.
- **Displayed as a whole level**, the exact score rounded to the nearest
  level (2.5 rounds up). The `display` block holds that level, its name and
  the tag name, and is used for display only: the README headline, the tag
  and what the user is told. An exact 2.9 shows as **Hardened demo (3/5)**.

| Exact score | Shown as |
|---|---|
| 1.0-1.4 | 1 Prototype |
| 1.5-2.4 | 2 Dev / demo |
| 2.5-3.4 | 3 Hardened demo |
| 3.5-4.4 | 4 Pre-production |
| 4.5-5.0 | 5 Production |

Always show the per-area table next to the number, so a weak area stays
visible inside the average.

## Next steps

For every area below 5, the script computes how much the overall score rises
if that area goes up one level, and lists the gates blocking it. Fixes are
ordered by that gain, so the backlog starts with the work that matters most
for the whole project. The gains stay in `result.next_steps` for that
ordering; the README lists the fixes biggest first and never shows a gain.

## Assessment log: tags, and main at the highest score

Every recorded assessment is kept, and `main` always carries the highest
score.

- **Every run starts on an improvement branch**, `improve/maturity-<date>`,
  cut from `main` (or the current `improve/` branch on a re-assessment).
  Assessments are never committed on `main` directly.
- **A tag only when the user is happy.** After scoring, the user is asked
  whether they are happy with the new maturity. Yes: the improvements and
  the scorecard are committed and tagged. No: everything stays uncommitted on
  the branch while they keep improving, and the next run asks again. Merging
  into `main` is a second, separate yes.
- **Each recorded assessment is one commit** on that branch with `docs/maturity.json`,
  the README block and this rubric, and gets an **annotated tag**
  `maturity/<whole level>-<level name>`, e.g. `maturity/3-hardened-demo`. If
  the name is taken, the date is appended. The tag message holds the summary and each
  area's level.
- **Tags are never moved or deleted.** `git tag -l "maturity/*"` is the
  project's maturity history, and `git diff maturity/2-dev-demo
  maturity/3-hardened-demo` shows what moved the score.
- **Merge into `main` only if the exact score is not lower** than the one
  committed on `main`, even when both show the same whole level. A lower score keeps its tag as a record and is not merged.

## Gates

Generated from `gates.json` (`score_maturity.py --rubric`). *run it* gates
need `ran` or `user-ran`.

### Works (every project)

| Level | Gates |
|---|---|
| **2 Dev / demo** | `works.readme-setup` Setup from the README works on a clean clone *(run it)*<br>`works.entry-point` Main entry point starts (app, CLI, plan, notebook) *(run it)* |
| **3 Hardened demo** | `works.tests-pass` Test suite passes *(run it)*<br>`works.demo-output` Demo path produces the documented output *(run it)* |
| **4 Pre-production** | `works.clean-env` Builds and runs from scratch in a second environment (CI or container)<br>`works.limits` Known limitations documented |
| **5 Production** | `works.real-use` Measured in real use: load test, SLO or usage record |

### Quality (every project)

| Level | Gates |
|---|---|
| **2 Dev / demo** | `quality.tests` Automated tests for the core logic<br>`quality.pinned` Dependencies pinned (lockfile or exact versions) |
| **3 Hardened demo** | `quality.ci` CI runs the tests on every push<br>`quality.lint` Linter or formatter configured and passing |
| **4 Pre-production** | `quality.failure-tests` Tests for failure modes and edge cases on the critical path<br>`quality.static` Type checks or static analysis in CI |
| **5 Production** | `quality.coverage-gate` Test coverage measured with a threshold in CI<br>`quality.releases` Versioned releases (tags and a changelog) |

### Security (every project)

| Level | Gates |
|---|---|
| **2 Dev / demo** | `security.prepublish` prepublish-scan clean: no secrets, account IDs or local paths in files or history *(run it)*<br>`security.gitignore` .env and credential files are git-ignored |
| **3 Hardened demo** | `security.secrets` Secrets come from env or a secret store, never from code<br>`security.least-privilege` Least privilege for every credential and role |
| **4 Pre-production** | `security.dep-scan` Dependency scanning in CI<br>`security.code-scan` SAST or IaC scanning in CI |
| **5 Production** | `security.threat-model` Threat model documented<br>`security.rotation` Credential rotation and access review |

### Infrastructure

| Level | Gates |
|---|---|
| **2 Dev / demo** | `infra.iac-all` Every resource defined in IaC<br>`infra.plan` validate and plan (or synth) run clean with documented variables *(run it)*<br>`infra.teardown` Teardown documented and removes everything |
| **3 Hardened demo** | `infra.state` Remote, locked state<br>`infra.alarms` Alarms on the failure signals<br>`infra.retries` Retries and a DLQ on async paths |
| **4 Pre-production** | `infra.policy` Policy-as-code or IaC scanning<br>`infra.envs` Multiple environments from the same code |
| **5 Production** | `infra.dr` Disaster recovery tested<br>`infra.cost` Budgets or cost alarms |

### LLM / agents

| Level | Gates |
|---|---|
| **2 Dev / demo** | `llm.eval-set` Eval set scores real model output on fixed inputs<br>`llm.cost` Cost per run measured |
| **3 Hardened demo** | `llm.tracing` Each model call traced with its cost<br>`llm.timeouts` Timeouts and retries around model calls<br>`llm.guardrails` Input and output guardrails |
| **4 Pre-production** | `llm.eval-ci` Evals run in CI as a regression gate<br>`llm.injection` Prompt-injection tests |
| **5 Production** | `llm.human-review` Human review loop for low-confidence answers<br>`llm.usage-policy` Usage policy |

### ML model

| Level | Gates |
|---|---|
| **2 Dev / demo** | `ml.repro` Reproducible training (pinned data and seed)<br>`ml.holdout` Held-out evaluation reported |
| **3 Hardened demo** | `ml.model-card` Model card<br>`ml.data-validation` Input data validation<br>`ml.tracking` Experiment tracking |
| **4 Pre-production** | `ml.registry` Model registry with versions<br>`ml.drift` Drift monitoring |
| **5 Production** | `ml.retrain` Retraining pipeline<br>`ml.rollback` One-step rollback |

### App / API

| Level | Gates |
|---|---|
| **2 Dev / demo** | `app.validation` Input validation on every entry point<br>`app.errors` Errors return clear messages, not stack traces |
| **3 Hardened demo** | `app.auth` Auth and rate limiting<br>`app.error-tracking` Error tracking |
| **4 Pre-production** | `app.health` Health checks and structured logs<br>`app.perf` Performance budget or load test |
| **5 Production** | `app.slo` SLOs<br>`app.semver` Semantic versioning and a support policy |

### Data

| Level | Gates |
|---|---|
| **2 Dev / demo** | `data.schema` Schema documented<br>`data.sample` Sample or fixture data in the repo |
| **3 Hardened demo** | `data.migrations` Versioned migrations<br>`data.validation` Validation on ingest |
| **4 Pre-production** | `data.backups` Backups with a tested restore<br>`data.lineage` Lineage documented |
| **5 Production** | `data.retention` Retention policy<br>`data.access-audit` Access audit |
