"""Names and tags: <service>-<stage>-<part>, the same in every IaC template of the catalog."""

from __future__ import annotations

from aws_cdk import Tags
from constructs import IConstruct

SERVICE = "sk-iac-cdk-py"
GITHUB_REPOSITORY = "OWNER/sk-iac-cdk-py"


def name(stage: str, part: str) -> str:
    return f"{SERVICE}-{stage}-{part}"


# Resource types a local emulator rejects when they carry tags (recorded in the template README's parity table).
EMULATOR_UNTAGGED = ["AWS::ApplicationAutoScaling::ScalableTarget"]


def tag(scope: IConstruct, stage: str, *, emulator: bool = False) -> None:
    exclude = EMULATOR_UNTAGGED if emulator else []
    for key, value in (
        ("env", stage),
        ("service", SERVICE),
        ("owner", "sk-iac-cdk-py"),
        ("cost-center", SERVICE),
        ("managed-by", "cdk"),
    ):
        Tags.of(scope).add(key, value, exclude_resource_types=exclude)
