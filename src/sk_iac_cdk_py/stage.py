"""One deployment stage (ci, stg or prod): the same stacks, sized by that stage's config."""

from __future__ import annotations

from typing import Any

from aws_cdk import Environment, IStackSynthesizer, Stage
from constructs import Construct

from sk_iac_cdk_py.config import StageConfig
from sk_iac_cdk_py.naming import name, tag
from sk_iac_cdk_py.stacks.data import DataStack
from sk_iac_cdk_py.stacks.deploy_access import DeployAccessStack
from sk_iac_cdk_py.stacks.network import NetworkStack
from sk_iac_cdk_py.stacks.service import ServiceStack


class ServiceStage(Stage):
    def __init__(
        self,
        scope: Construct,
        cfg: StageConfig,
        synthesizer: IStackSynthesizer | None = None,
        *,
        image_account: str,
        emulator: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            scope, cfg.stage, env=Environment(account=cfg.account, region=cfg.region), **kwargs
        )
        common: dict[str, Any] = {"synthesizer": synthesizer} if synthesizer else {}
        self.network = NetworkStack(
            self, "Network", cfg, stack_name=name(cfg.stage, "network"), **common
        )
        self.data = DataStack(
            self, "Data", cfg, self.network.vpc, stack_name=name(cfg.stage, "data"), **common
        )
        self.service = ServiceStack(
            self,
            "Service",
            cfg,
            self.network.vpc,
            self.data,
            stack_name=name(cfg.stage, "service"),
            image_account=image_account,
            run_tasks=not emulator,
            **common,
        )
        self.deploy_access = DeployAccessStack(
            self,
            "DeployAccess",
            cfg,
            emulator=emulator,
            stack_name=name(cfg.stage, "deploy-access"),
            description=f"{name(cfg.stage, 'deploy-access')}: GitHub OIDC deploy role",
            **common,
        )
        tag(self, cfg.stage, emulator=emulator)
