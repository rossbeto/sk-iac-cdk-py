# sk-iac-cdk-py

sk-iac-cdk-py: generated from the skeletons catalog

Generated from the `iac-cdk-py` template of the skeletons catalog: an AWS CDK v2 app in Python that deploys the
**standard service shape** for the container service `sk-iac-cdk-py` in three stages, **ci**, **stg** and
**prod**, each sized and protected by its own file in `config/`.

## Quick start

```bash
make setup          # uv sync (creates uv.lock: commit it) + git hooks
make ci             # lint, typecheck, tests (assertions, cdk-nag, snapshots), config-check, synth of all stages
make emu-up         # a local AWS emulator (Floci by default; AWS_TARGET=aws-emulator for the other one)
make deploy STAGE=ci
make emu-down
```

Synth and tests need Python and Node.js (the CDK library runs on jsii), but not the CDK CLI and no AWS
credentials: availability zones are explicit, so no context lookup ever runs.

## What each stage creates

| Stack | Resources |
|---|---|
| `sk-iac-cdk-py-shared` | ECR repository (immutable tags, scan on push, keeps 50 images): one image, promoted by digest |
| `sk-iac-cdk-py-<stage>-network` | VPC over 2 or 3 AZs: public, private-with-egress (app) and isolated (data) subnets, NAT gateways, flow logs |
| `sk-iac-cdk-py-<stage>-data` | RDS Postgres 17 (encrypted, IAM auth, generated credentials in Secrets Manager `sk-iac-cdk-py/<stage>/db`) |
| `sk-iac-cdk-py-<stage>-service` | ECS cluster, Fargate service behind an ALB (HTTPS when a certificate is set), log group, CPU autoscaling, deployment circuit breaker with rollback, alarms → SNS, WAF |

## How the stages differ (from `config/<stage>.yaml`)

| | ci | stg | prod |
|---|---|---|---|
| AZs / NAT gateways | 2 / 1 | 2 / 1 | 3 / 3 |
| Flow logs, ALB access logs | off | on | on |
| Tasks (min–max), capacity | 1–1, Fargate Spot | 2–3, Fargate | 2–6, Fargate |
| Container Insights | off | on | enhanced |
| Database | t4g.micro, single-AZ, 1-day backups, no deletion protection | t4g.small, single-AZ, 7 days, protected | m7g.large, Multi-AZ, 30 days, protected, Performance Insights |
| Alarms (5xx, p99 latency, CPU) | off | on | on |
| WAF (AWS common rule set) | off | count | block |
| Data on stack deletion | destroyed | destroyed | retained / snapshot |

The prod rules are checked twice: `StageConfig` refuses an unsafe prod when the app loads its file, and
`make config-check` (`config/config-check.toml`) refuses it in review. Each stage file also lists the cdk-nag
findings it accepts, each with a reason; any other finding fails synth.

## Environment model

`APP_ENV=<stage>` and `LOG_FORMAT=json` are set on the container; `DB_HOST`/`DB_PORT`/`DB_NAME`/`DB_USER`
come from the database, and `DB_PASSWORD` is injected from Secrets Manager (never a plain environment value).
This matches the service templates' `config/<env>.env` files and their secret references.

## Promoting an image

`make iac-synth STAGE=stg` uses the config's `image_tag`; pass `-c image_tag=<tag>` (or `CDK_CONTEXT_JSON`) to
deploy exactly what was tested in the previous stage.

## Real AWS (a manual step)

1. Put your account IDs, Region and ACM certificate ARNs in `config/{ci,stg,prod}.yaml`.
2. Bootstrap each account once: `npx cdk bootstrap aws://<account>/<region>`.
3. `ALLOW_REAL_AWS=yes make diff STAGE=ci`, then `npx cdk deploy -c stage=ci 'sk-iac-cdk-py-*'`.

The catalog never deploys to real AWS for you: `make deploy` refuses `AWS_TARGET=aws`.

## Local emulators: what was observed (ci stage, 2026-11-24)

`make deploy` synthesises with `-c target=emulator` (bootstrap-less, no assets, the service created with no tasks
because emulators do not run containers) and deploys with `aws cloudformation deploy`.

| Stack | Floci 2.5.0 | AWS Emulator 1.0.598 |
|---|---|---|
| shared (ECR) | complete | complete |
| network (27 resources) | complete | complete |
| data (RDS + secret) | complete (the instance reports `available`) | complete |
| service | complete (18 resources) | **fails**: `Ref` of `AWS::SecretsManager::SecretTargetAttachment` is not the secret ARN (on AWS it is), so the IAM policy is rejected; the template stays AWS-correct |

AWS Emulator also rejects tags on `AWS::ApplicationAutoScaling::ScalableTarget`; emulator synth leaves that one
type untagged (`naming.EMULATOR_UNTAGGED`). The GitHub OIDC provider is left out in emulator synth (Floci's CloudFormation does not support
`AWS::IAM::OIDCProvider`); the deploy role is still created. Neither emulator runs the ECS tasks, so health checks, the ALB
data plane and autoscaling are covered by assertions only.

## Layout

```
src/sk_iac_cdk_py/app.py      the app: shared stack + one ServiceStage per stage, cdk-nag on everything
src/sk_iac_cdk_py/config.py   StageConfig (pydantic, CDK-free: import-linter enforces it)
src/sk_iac_cdk_py/stage.py    ServiceStage: network, data, service
src/sk_iac_cdk_py/stacks/     one stack per concern
tests/                             assertions per stage, prod rules, nag gate, snapshots, layers
```
