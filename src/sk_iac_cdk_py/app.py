"""The CDK app: the shared stack plus one ServiceStage per stage, with cdk-nag on everything.

    uv run python -m sk_iac_cdk_py.app            (`make synth` / `make iac-synth STAGE=...`)

Context (``-c key=value`` or CDK_CONTEXT_JSON): ``stage`` (default: all), ``target`` (``aws`` or ``emulator``:
bootstrap-less templates without assets for the local emulator), ``image_tag`` (override the config's tag).
"""

from __future__ import annotations

from typing import Any

from aws_cdk import (
    Acknowledgment,
    App,
    BootstraplessSynthesizer,
    Environment,
    IStackSynthesizer,
    Validations,
)
from cdk_nag import AwsSolutionsChecks

from sk_iac_cdk_py.config import STAGES, StageConfig
from sk_iac_cdk_py.naming import tag
from sk_iac_cdk_py.stacks.shared import SharedStack
from sk_iac_cdk_py.stage import ServiceStage


def new_app(context: dict[str, Any] | None = None, outdir: str | None = None) -> App:
    """Version reporting and path metadata off, so templates (and snapshots) hold only real content."""
    ctx = {
        **(context or {}),
        "aws:cdk:version-reporting": False,
        "aws:cdk:enable-path-metadata": False,
    }
    return App(analytics_reporting=False, context=ctx, outdir=outdir)


def build(app: App) -> list[ServiceStage]:
    only = app.node.try_get_context("stage")
    emulator = app.node.try_get_context("target") == "emulator"
    image_tag = app.node.try_get_context("image_tag")
    synthesizer: IStackSynthesizer | None = BootstraplessSynthesizer() if emulator else None
    image_account = StageConfig.load(
        "ci"
    ).account  # the shared repository's account (one image for all)
    stages = []
    for stage in [only] if only else STAGES:
        cfg = StageConfig.load(stage)
        if image_tag:
            cfg = cfg.model_copy(
                update={"service": cfg.service.model_copy(update={"image_tag": image_tag})}
            )
        built = ServiceStage(app, cfg, synthesizer, image_account=image_account, emulator=emulator)
        for rule, reason in cfg.nag_acknowledgements.items():
            Validations.of(built).acknowledge(
                Acknowledgment(id=f"AwsSolutions::{rule}", reason=reason)
            )
        stages.append(built)
    shared_cfg = StageConfig.load("ci")  # the image repository lives with the tooling (ci) account
    pull_accounts = sorted({StageConfig.load(s).account for s in STAGES} - {shared_cfg.account})
    shared = SharedStack(
        app,
        "Shared",
        pull_accounts=pull_accounts,
        stack_name="sk-iac-cdk-py-shared",
        env=Environment(account=shared_cfg.account, region=shared_cfg.region),
        **({"synthesizer": synthesizer} if synthesizer else {}),
    )
    tag(shared, "shared")
    Validations.of(app).add_plugins(AwsSolutionsChecks(app, verbose=True))
    return stages


def main() -> None:
    app = new_app()
    build(app)
    app.synth()


if __name__ == "__main__":
    main()
