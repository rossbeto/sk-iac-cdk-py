# sk-iac-cdk-py: the skeleton contract for IaC (masterplan §4.1, §6). `make help` lists the targets.
.DEFAULT_GOAL := help
.PHONY: help setup fmt lint typecheck test config-check audit docs synth iac-synth snapshots emu-up emu-down deploy destroy diff ci deploy-shared-aws deploy-aws

STAGE ?= ci
IMAGE_TAG ?= latest
AWS_TARGET ?= floci
TARGET ?=
REGION = $(shell awk '/^region:/ {print $$2}' config/$(STAGE).yaml)
OUT = cdk.out/$(STAGE)$(if $(TARGET),-$(TARGET))
CONTEXT = {"stage": "$(STAGE)"$(if $(TARGET),$(comma) "target": "$(TARGET)")}
STACKS = sk-iac-cdk-py-shared sk-iac-cdk-py-$(STAGE)-deploy-access sk-iac-cdk-py-$(STAGE)-network sk-iac-cdk-py-$(STAGE)-data sk-iac-cdk-py-$(STAGE)-service
comma := ,

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

UV ?= uv
APP_ENV ?= local
export APP_ENV

setup: ## Install dependencies (creates uv.lock: commit it) and the git hooks
	$(UV) sync
	-$(UV) run pre-commit install --hook-type pre-commit --hook-type commit-msg

fmt: ## Format and auto-fix
	$(UV) run ruff format .
	$(UV) run ruff check --fix .

lint: ## ruff, import-linter (layers), deptry (dependencies)
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	$(UV) run lint-imports
	$(UV) run deptry src

typecheck: ## mypy --strict and basedpyright
	$(UV) run mypy
	$(UV) run basedpyright

test: ## Unit + architecture tests with branch coverage (fails under 85 %)
	$(UV) run pytest -m "not integration" --cov --cov-report=term --cov-report=xml

config-check: ## Validate config/{local,ci,stg,prod} (parity, secrets, invariants) and load each one
	$(UV) run python scripts/config_check.py
	$(UV) run python -c "from sk_iac_cdk_py.config import STAGES, StageConfig; [print('stage ok:', StageConfig.load(s).stage) for s in STAGES]"

audit: ## Known vulnerabilities in dependencies (needs network)
	$(UV) run pip-audit --progress-spinner off --skip-editable

docs: ## Build the docs (mkdocs-material + mkdocstrings)
	$(UV) run mkdocs build --strict


synth: ## Synthesise every stage into cdk.out/<stage> (cdk-nag runs on every stack)
	@for s in ci stg prod; do $(MAKE) --no-print-directory iac-synth STAGE=$$s || exit 1; done

iac-synth: ## Synthesise one stage: STAGE=ci|stg|prod (TARGET=emulator: bootstrap-less, for the local emulator)
	CDK_OUTDIR=$(OUT) CDK_CONTEXT_JSON='$(CONTEXT)' $(UV) run python -m sk_iac_cdk_py.app
	@echo "synth $(STAGE): $$(find $(OUT) -name '*.template.json' | wc -l) templates in $(OUT)"

snapshots: ## Re-record the template snapshots (tests/snapshots) after an intended change
	UPDATE_SNAPSHOTS=1 $(UV) run pytest -q tests/test_snapshots.py

emu-up: ## Start the local AWS emulator: AWS_TARGET=floci|aws-emulator
	scripts/emu.sh up $(AWS_TARGET)

emu-down: ## Stop the local AWS emulators
	scripts/emu.sh down

deploy: ## Deploy STAGE to the local emulator (AWS_TARGET=floci|aws-emulator); real AWS: see the README
	@if [ "$(AWS_TARGET)" = aws ]; then echo "refused: real AWS deploys use 'npx cdk deploy' with ALLOW_REAL_AWS=yes (README)"; exit 3; fi
	$(MAKE) --no-print-directory iac-synth STAGE=$(STAGE) TARGET=emulator
	scripts/cfn-deploy.sh deploy $(AWS_TARGET) $(REGION) cdk.out/$(STAGE)-emulator $(STACKS)

destroy: ## Delete STAGE's stacks from the local emulator
	scripts/cfn-deploy.sh destroy $(AWS_TARGET) $(REGION) cdk.out/$(STAGE)-emulator $(STACKS)

diff: ## cdk diff against real AWS for STAGE (needs your credentials and ALLOW_REAL_AWS=yes)
	@[ "$$ALLOW_REAL_AWS" = yes ] || { echo "refused: set ALLOW_REAL_AWS=yes to talk to real AWS"; exit 3; }
	npx --yes aws-cdk@2.1149.0 diff -c stage=$(STAGE) 'sk-iac-cdk-py-$(STAGE)-*'

deploy-shared-aws: ## Real AWS: deploy the shared image repository (ci account; ALLOW_REAL_AWS=yes)
	@[ "$$ALLOW_REAL_AWS" = yes ] || { echo "refused: set ALLOW_REAL_AWS=yes (the deploy pipeline does; see the README)"; exit 3; }
	npx --yes aws-cdk@2.1149.0 deploy -c stage=ci --require-approval never 'sk-iac-cdk-py-shared'

deploy-aws: ## Real AWS: deploy STAGE with IMAGE_TAG (ALLOW_REAL_AWS=yes; used by the deploy pipeline)
	@[ "$$ALLOW_REAL_AWS" = yes ] || { echo "refused: set ALLOW_REAL_AWS=yes (the deploy pipeline does; see the README)"; exit 3; }
	npx --yes aws-cdk@2.1149.0 deploy -c stage=$(STAGE) -c image_tag=$(IMAGE_TAG) --require-approval never 'sk-iac-cdk-py-$(STAGE)-*'

ci: setup lint typecheck test config-check synth ## Everything the PR pipeline runs
