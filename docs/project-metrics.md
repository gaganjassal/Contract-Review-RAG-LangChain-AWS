# Project metrics: a reusable rubric

<!-- rubric-version: 3 -->

A short table at the top of a project README, so a reader knows in ten seconds
what they are looking at. The same rubric scores every repo, so the numbers can
be compared across projects.

The point is **calibration**. The same words have to mean the same thing in
every project, or the numbers are decoration. Three rules make that work:

1. **Rate the artifact, not the effort.** A thing that took three weeks is not
   "advanced" if the result is three services on a happy path.
2. **Never round up.** A reader who finds the project weaker than the badge
   claimed stops trusting the rest of the README. Understating costs nothing.
3. **Count from the code, not from memory.** Every number traces to a file, a
   command or a measurement. A figure that was never measured says so
   ("target", "est.").

Every project is first given one **primary type**, which decides its stat
tiles and the extra maturity gates it must pass:

| Type | Typical signals |
|---|---|
| **Cloud / IaC** | Terraform, CDK, CloudFormation, SAM; the deployable *is* the infrastructure |
| **LLM / agent app** | LLM SDKs (OpenAI, Anthropic, Bedrock), LangGraph/LangChain, RAG, tools |
| **ML model** | Training code, scikit-learn/XGBoost/PyTorch, a model artifact, an evaluation metric |
| **Web app / library** | An API, UI or package with no model or infrastructure at its centre |

An LLM app deployed with Terraform is still an LLM app if the model work is the
point of the project; record the secondary type, but score with the primary.

---

## Scores: exact and shown

Difficulty, Depth and Maturity each keep **two numbers**:

- **`score`, one decimal, for calculation only.** The whole part is the
  highest level the project fully meets; the decimal is how far it is toward
  the next (3.4: Moderate, and four tenths of the way to Deep). Never rounded
  up, never displayed. The next assessment starts from it.
- **`level`, a whole number, for display only.** The score rounded to the
  nearest level (2.5 rounds up). The README table and the portfolio slide
  show this, and nothing is calculated from it: a score of 3.6 shows as
  **Deep (4/5)**.

For Maturity the score comes from the gates, not judgement: the highest
level whose gates (and every gate below) are met, plus the share of the next
level's gates that pass, floored to one decimal. Level 3 met and 2 of 6
level 4 gates passing gives 3.3, shown as Hardened demo (3/5).

## Difficulty: how hard this was to get right

| | Level | Means |
|---|---|---|
| **1/5** | Beginner | One service or one model. Guided path, no integration. |
| **2/5** | Easy | Two or three parts, a single integration point. |
| **3/5** | Intermediate | Many parts wired together. The difficulty is integration, permissions, ordering or orchestration, not algorithms. |
| **4/5** | Advanced | Non-obvious design decisions. Concurrency, consistency, latency, scale or model-quality constraints that shape the architecture. |
| **5/5** | Expert | Novel architecture or genuine algorithmic depth. Few references exist; you worked it out. |

> Most integration projects are a **3**. That is not a weak score; it is the
> honest centre of the scale.

## Depth: how far past the happy path it goes

| | Level | Means |
|---|---|---|
| **1/5** | Demo | One path, one example input. Breaks if you look at it oddly. |
| **2/5** | Broad, shallow | Touches a lot. Each piece is the happy path only. |
| **3/5** | Moderate | Input validation and the main edge cases on the critical path, with tests for them. |
| **4/5** | Deep | Failure modes handled (retries, idempotency, partial failure, bad model output) **and tests that prove it**. |
| **5/5** | Exhaustive | Load and failure tested. Documented limits, SLOs and known breaking points. |

> Depth and Difficulty move independently. Broad-and-shallow (3/5 difficulty,
> 2/5 depth) is the normal shape for an integration showcase, and saying so is
> more credible than claiming both are high.

## Maturity: how close to production

Five levels, shown as **n/5**. A project has fully reached the **highest level
whose gates, and every gate below it, are all met**; its score adds the share
of the next level's gates already met, and the level shown is that score
rounded to the nearest whole level. Each level has core gates that apply to
every type, plus gates for the project's primary type.

| Level | Core gates (every type) | Cloud / IaC | LLM / agent app | ML model | Web app / library |
|---|---|---|---|---|---|
| **1 Prototype** | Runs on your machine by following the README | | | | |
| **2 Dev / demo** | Reproducible setup (IaC, or lockfile + documented commands) · automated tests · documented teardown or cleanup | Least-privilege IAM | Eval set that scores real model output on fixed inputs · measured cost per run | Reproducible training (pinned data + seed) · held-out evaluation reported | Input validation on every entry point |
| **3 Hardened demo** | CI on every push · observability (logs you can query, errors that surface) | Alarms · retries + DLQ · remote, locked state | Tracing of each model call with cost · timeouts and retries around model calls · input/output guardrails | Model card · input data validation · experiment tracking | Auth and rate limiting · error tracking |
| **4 Pre-production** | Multiple environments · managed secrets · runbook · load tested | Policy-as-code or IaC scanning | Evals run in CI as a regression gate · prompt-injection tests | Model registry with versions · drift monitoring | Dependency scanning · performance budget |
| **5 Production** | SLOs · on-call · disaster recovery · cost controls · access review | | Human review loop for low-confidence answers · usage policy | Retraining pipeline · one-step rollback | Semantic versioning and a support policy |

Short names for the five levels, used on meters: **Prototype · Demo ·
Hardened · Pre-prod · Prod**.

> **Leave a low maturity visible rather than hiding it.** Someone who labels
> their own demo accurately reads stronger than someone who oversells. Pair it
> with a **Hardening backlog** listing the gaps to the next level.

## Scope: the size, stated as facts

No scale here. Just counts, so the reader can calibrate the rows above.

Counting rules, so every repo is counted the same way:

- **Lines of code** are non-blank, non-comment lines in files tracked by git.
  Docs, previews, generated files, lockfiles and vendored code are excluded.
  Application code, front end, tests and infrastructure are stated separately:
  "1.5k lines" reads very differently if it is 1.3k of Terraform and 230 of
  Python.
- **Cloud services** count the services the architecture is built from.
  Plumbing every project needs (IAM, CloudWatch Logs, STS) is not counted.
- **Resources** are resource *instances* after `count` and `for_each`
  (what `terraform plan` would create), not resource blocks. Data sources are
  not counted.
- **Agents** count every node that makes its own model call, including a
  supervisor or router. **Tools** count functions the model can call.
- **Tests** count test cases as the runner reports them (parametrized cases
  count individually). Prefer the runner's own count over a static estimate.

## Cost & build time

Two numbers people actually want: money to run it, and time to stand it up.
State deploy time and from-scratch build time separately if they differ by an
order of magnitude. A cost that has not been measured is labelled **target**.

## Stat tiles

Five tiles, always in this order, so every project page reads the same way.

| Slot | Cloud / IaC | LLM / agent app | ML model | Web app / library |
|---|---|---|---|---|
| **Size A** | AWS (or cloud) services | agents | features | endpoints (or public modules) |
| **Size B** | resources | tools | training rows | components (or modules) |
| **Proof** | tests | tests (or eval cases) | held-out metric, e.g. `0.87` AUC | tests |
| **Cost** | to run a demo | per chat (or per run) | to train | to run a demo |
| **Time** | to stand up | to stand up | to train | to stand up |

Append **", target"** or **", est."** to the cost label when it was not
measured.

---

## Optional rows

Add only when they say something:

| Metric | Use it when |
|---|---|
| **Data sensitivity** | It touches PII, payments or regulated data, or would in a real deployment |
| **Reusability** | Parts genuinely lift into another project: modules, a library |
| **Ops burden** | It runs continuously and someone has to care for it |

## Table template

```markdown
| Metric | Value | Why |
|---|---|---|
| **Difficulty** | <Level> (<n>/5) | <what makes it that, in one clause> |
| **Depth** | <Level> (<n>/5) | <how far past the happy path> |
| **Maturity** | <Level> (<n>/5) | <the gates that stop it being the next level up> |
| **Scope** | <counts> | <what kind of project this is> |
| **Cost & build time** | <$n cost label> · <n time label> | <what drives the cost> |
```

This table is generated by the `jassalcorp` plugin (`assess-metrics` skill) from
`docs/metrics.json`. Edit the JSON, not the table.
