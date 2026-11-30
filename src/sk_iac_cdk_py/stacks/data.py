"""RDS Postgres for the stage: size, Multi-AZ, backups and protection from the stage config."""

from __future__ import annotations

from typing import Any

from aws_cdk import Duration, RemovalPolicy, Stack
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_rds as rds
from constructs import Construct

from sk_iac_cdk_py.config import StageConfig
from sk_iac_cdk_py.naming import SERVICE, name

DB_NAME = SERVICE.replace("-", "_")


class DataStack(Stack):
    def __init__(
        self, scope: Construct, stack_id: str, cfg: StageConfig, vpc: ec2.IVpc, **kwargs: Any
    ) -> None:
        super().__init__(
            scope, stack_id, description=f"{name(cfg.stage, 'data')}: Postgres", **kwargs
        )
        if cfg.database is None:
            raise ValueError(f"{cfg.stage}: the stage config has no database section")
        db = cfg.database
        self.security_group = ec2.SecurityGroup(
            self,
            "DbSg",
            vpc=vpc,
            description="Postgres: only the service may connect",
            allow_all_outbound=False,
        )
        self.instance = rds.DatabaseInstance(
            self,
            "Postgres",
            instance_identifier=name(cfg.stage, "db"),
            engine=rds.DatabaseInstanceEngine.postgres(version=rds.PostgresEngineVersion.VER_17),
            instance_type=ec2.InstanceType(db.instance_class),
            vpc=vpc,
            vpc_subnets=ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_ISOLATED),
            security_groups=[self.security_group],
            database_name=DB_NAME,
            credentials=rds.Credentials.from_generated_secret(
                "appadmin", secret_name=f"{SERVICE}/{cfg.stage}/db"
            ),
            multi_az=db.multi_az,
            allocated_storage=db.allocated_storage_gib,
            storage_encrypted=True,
            backup_retention=Duration.days(db.backup_retention_days),
            deletion_protection=db.deletion_protection,
            enable_performance_insights=db.performance_insights,
            iam_authentication=True,
            auto_minor_version_upgrade=True,
            removal_policy=RemovalPolicy.SNAPSHOT if cfg.retain_data else RemovalPolicy.DESTROY,
        )
        if (
            self.instance.secret is None
        ):  # pragma: no cover - from_generated_secret always creates one
            raise RuntimeError("the database has no generated secret")
        self.secret = self.instance.secret
