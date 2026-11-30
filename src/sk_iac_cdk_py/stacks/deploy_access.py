"""The stage's deploy role for GitHub Actions (OIDC): no long-lived AWS keys anywhere.

Only the repository's workflow, running in the GitHub Environment named like the stage, can assume it. With CDK the
role needs nothing but the right to assume the CDK bootstrap roles of its account; the ci role may also push images
to the shared repository (the pipeline builds once, in ci).
"""

from __future__ import annotations

from typing import Any

from aws_cdk import Acknowledgment, Stack, Validations
from aws_cdk import aws_iam as iam
from constructs import Construct

from sk_iac_cdk_py.config import StageConfig
from sk_iac_cdk_py.naming import GITHUB_REPOSITORY, SERVICE, name

GITHUB_OIDC = "token.actions.githubusercontent.com"


class DeployAccessStack(Stack):
    def __init__(
        self,
        scope: Construct,
        stack_id: str,
        cfg: StageConfig,
        *,
        emulator: bool = False,
        **kwargs: Any,
    ) -> None:
        """``emulator=True``: no OIDC provider (Floci's CloudFormation does not support the type); the role stays."""
        super().__init__(scope, stack_id, **kwargs)
        provider_arn = f"arn:aws:iam::{cfg.account}:oidc-provider/{GITHUB_OIDC}"
        if cfg.github.create_oidc_provider and not emulator:
            # L1 on purpose: the L2 provider deploys a Lambda-backed custom resource (an asset).
            iam.CfnOIDCProvider(
                self,
                "GithubOidc",
                url=f"https://{GITHUB_OIDC}",
                client_id_list=["sts.amazonaws.com"],
            )
        self.role = iam.Role(
            self,
            "DeployRole",
            role_name=name(cfg.stage, "deploy"),
            description=f"GitHub Actions ({GITHUB_REPOSITORY}, environment {cfg.stage}) deploys {SERVICE}",
            assumed_by=iam.WebIdentityPrincipal(
                provider_arn,
                conditions={
                    "StringEquals": {
                        f"{GITHUB_OIDC}:aud": "sts.amazonaws.com",
                        f"{GITHUB_OIDC}:sub": f"repo:{GITHUB_REPOSITORY}:environment:{cfg.stage}",
                    }
                },
            ),
        )
        self.role.add_to_policy(
            iam.PolicyStatement(
                sid="AssumeCdkBootstrapRoles",
                actions=["sts:AssumeRole"],
                resources=[f"arn:aws:iam::{cfg.account}:role/cdk-hnb659fds-*"],
            )
        )
        Validations.of(self.role).acknowledge(
            Acknowledgment(
                id=f"AwsSolutions::AwsSolutions-IAM5[Resource::arn:aws:iam::{cfg.account}:role/cdk-hnb659fds-*]",
                reason="the CDK bootstrap roles of this account: the only thing a CDK deploy role needs to assume",
            )
        )
        if cfg.stage == "ci":
            self.role.add_to_policy(
                iam.PolicyStatement(
                    sid="PushImages",
                    actions=[
                        "ecr:BatchCheckLayerAvailability",
                        "ecr:CompleteLayerUpload",
                        "ecr:InitiateLayerUpload",
                        "ecr:PutImage",
                        "ecr:UploadLayerPart",
                    ],
                    resources=[f"arn:aws:ecr:{cfg.region}:{cfg.account}:repository/{SERVICE}"],
                )
            )
            self.role.add_to_policy(
                iam.PolicyStatement(
                    sid="EcrLogin", actions=["ecr:GetAuthorizationToken"], resources=["*"]
                )
            )
