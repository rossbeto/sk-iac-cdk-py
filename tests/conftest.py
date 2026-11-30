from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from aws_cdk import App, Stack
from aws_cdk.assertions import Template

from sk_iac_cdk_py.app import build, new_app
from sk_iac_cdk_py.stage import ServiceStage


@dataclass(frozen=True)
class Synth:
    """One synthesised stage: its stacks as assertion templates."""

    stage: ServiceStage
    app: App

    def template(self, stack: Stack) -> Template:
        return Template.from_stack(stack)

    @property
    def stacks(self) -> list[Stack]:
        return [c for c in self.stage.node.children if isinstance(c, Stack)]


def synth(stage: str, **context: Any) -> Synth:
    app = new_app({"stage": stage, **context})
    (built,) = build(app)
    app.synth()  # runs cdk-nag (a validation plugin): a finding without an acknowledgement fails here
    return Synth(built, app)


@pytest.fixture(scope="session", params=["ci", "stg", "prod"])
def staged(request: pytest.FixtureRequest) -> Synth:
    return synth(request.param)


@pytest.fixture(scope="session")
def prod() -> Synth:
    return synth("prod")


@pytest.fixture(scope="session")
def ci() -> Synth:
    return synth("ci")
