"""The stage's VPC: AZ and NAT counts come from the stage config; flow logs where configured."""

from __future__ import annotations

from typing import Any

from aws_cdk import RemovalPolicy, Stack
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_logs as logs
from constructs import Construct

from sk_iac_cdk_py.config import StageConfig
from sk_iac_cdk_py.naming import name


class NetworkStack(Stack):
    def __init__(self, scope: Construct, stack_id: str, cfg: StageConfig, **kwargs: Any) -> None:
        super().__init__(
            scope, stack_id, description=f"{name(cfg.stage, 'network')}: VPC", **kwargs
        )
        self.vpc = ec2.Vpc(
            self,
            "Vpc",
            vpc_name=name(cfg.stage, "vpc"),
            ip_addresses=ec2.IpAddresses.cidr(cfg.network.cidr),
            # Explicit AZs: synth never needs an AWS context lookup (no credentials in the PR pipeline).
            availability_zones=[
                f"{cfg.region}{letter}" for letter in "abc"[: cfg.network.az_count]
            ],
            nat_gateways=cfg.network.nat_gateways,
            subnet_configuration=[
                ec2.SubnetConfiguration(
                    name="public", subnet_type=ec2.SubnetType.PUBLIC, cidr_mask=24
                ),
                ec2.SubnetConfiguration(
                    name="app", subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS, cidr_mask=22
                ),
                ec2.SubnetConfiguration(
                    name="data", subnet_type=ec2.SubnetType.PRIVATE_ISOLATED, cidr_mask=24
                ),
            ],
        )
        if cfg.network.flow_logs:
            group = logs.LogGroup(
                self,
                "FlowLogs",
                retention=logs.RetentionDays.ONE_MONTH,
                removal_policy=RemovalPolicy.RETAIN if cfg.retain_data else RemovalPolicy.DESTROY,
            )
            self.vpc.add_flow_log(
                "All", destination=ec2.FlowLogDestination.to_cloud_watch_logs(group)
            )
