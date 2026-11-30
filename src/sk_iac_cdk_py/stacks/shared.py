"""Resources shared by all stages: the image repository (one image, promoted ci → stg → prod by digest)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from aws_cdk import RemovalPolicy, Stack
from aws_cdk import aws_ecr as ecr
from aws_cdk import aws_iam as iam
from constructs import Construct

from sk_iac_cdk_py.naming import SERVICE


class SharedStack(Stack):
    def __init__(
        self, scope: Construct, stack_id: str, *, pull_accounts: Sequence[str] = (), **kwargs: Any
    ) -> None:
        super().__init__(
            scope, stack_id, description=f"{SERVICE}: shared image repository", **kwargs
        )
        self.repository = ecr.Repository(
            self,
            "Images",
            repository_name=SERVICE,
            image_tag_mutability=ecr.TagMutability.IMMUTABLE,
            image_scan_on_push=True,
            removal_policy=RemovalPolicy.RETAIN,
            lifecycle_rules=[
                ecr.LifecycleRule(description="keep the last 50 images", max_image_count=50)
            ],
        )
        if pull_accounts:
            # The stg and prod accounts pull the image that was tested in ci (same digest, no rebuild).
            self.repository.add_to_resource_policy(
                iam.PolicyStatement(
                    sid="PullFromStageAccounts",
                    principals=[iam.AccountPrincipal(account) for account in pull_accounts],
                    actions=[
                        "ecr:BatchCheckLayerAvailability",
                        "ecr:BatchGetImage",
                        "ecr:GetDownloadUrlForLayer",
                    ],
                )
            )
