"""The container service: ECS Fargate behind an ALB, logs, autoscaling, alarms and WAF, per stage."""

from __future__ import annotations

from typing import Any

from aws_cdk import Duration, RemovalPolicy, Stack
from aws_cdk import aws_certificatemanager as acm
from aws_cdk import aws_cloudwatch as cw
from aws_cdk import aws_cloudwatch_actions as cw_actions
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_ecr as ecr
from aws_cdk import aws_ecs as ecs
from aws_cdk import aws_ecs_patterns as patterns
from aws_cdk import aws_elasticloadbalancingv2 as elbv2
from aws_cdk import aws_logs as logs
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subs
from aws_cdk import aws_wafv2 as wafv2
from constructs import Construct

from sk_iac_cdk_py.config import StageConfig, WafMode
from sk_iac_cdk_py.naming import SERVICE, name
from sk_iac_cdk_py.stacks.data import DB_NAME, DataStack

CONTAINER_PORT = 8000
HEALTH_PATH = "/healthz"
# CDK's RetentionDays is keyed by name in Python; StageConfig only allows these day counts.
RETENTION = {
    1: logs.RetentionDays.ONE_DAY,
    3: logs.RetentionDays.THREE_DAYS,
    5: logs.RetentionDays.FIVE_DAYS,
    7: logs.RetentionDays.ONE_WEEK,
    14: logs.RetentionDays.TWO_WEEKS,
    30: logs.RetentionDays.ONE_MONTH,
    60: logs.RetentionDays.TWO_MONTHS,
    90: logs.RetentionDays.THREE_MONTHS,
    120: logs.RetentionDays.FOUR_MONTHS,
    150: logs.RetentionDays.FIVE_MONTHS,
    180: logs.RetentionDays.SIX_MONTHS,
    365: logs.RetentionDays.ONE_YEAR,
}


class ServiceStack(Stack):
    def __init__(
        self,
        scope: Construct,
        stack_id: str,
        cfg: StageConfig,
        vpc: ec2.IVpc,
        database: DataStack,
        *,
        image_account: str,
        run_tasks: bool = True,
        **kwargs: Any,
    ) -> None:
        """``run_tasks=False`` (local emulators): the service is created with no tasks, because emulators run the
        ECS control plane but not containers, and CloudFormation would wait forever for them to start."""
        super().__init__(
            scope, stack_id, description=f"{name(cfg.stage, 'service')}: Fargate + ALB", **kwargs
        )
        desired = cfg.service.min_count if run_tasks else 0
        removal = RemovalPolicy.RETAIN if cfg.retain_data else RemovalPolicy.DESTROY
        cluster = ecs.Cluster(
            self,
            "Cluster",
            cluster_name=name(cfg.stage, "cluster"),
            vpc=vpc,
            container_insights_v2=ecs.ContainerInsights(cfg.service.container_insights.upper()),
            enable_fargate_capacity_providers=True,
        )
        log_group = logs.LogGroup(
            self,
            "Logs",
            log_group_name=f"/ecs/{name(cfg.stage, 'service')}",
            retention=RETENTION[cfg.service.log_retention_days],
            removal_policy=removal,
        )
        # One image for every stage: it lives in the shared repository of the ci (tooling) account, which lets the
        # stg and prod accounts pull (SharedStack).
        repository = ecr.Repository.from_repository_arn(
            self, "Images", f"arn:aws:ecr:{cfg.region}:{image_account}:repository/{SERVICE}"
        )
        environment = {"APP_ENV": cfg.stage, "LOG_FORMAT": "json"}
        secrets: dict[str, ecs.Secret] = {}
        environment |= {
            "DB_HOST": database.instance.db_instance_endpoint_address,
            "DB_PORT": database.instance.db_instance_endpoint_port,
            "DB_NAME": DB_NAME,
            "DB_USER": "appadmin",
        }
        secrets["DB_PASSWORD"] = ecs.Secret.from_secrets_manager(database.secret, "password")
        certificate = (
            acm.Certificate.from_certificate_arn(self, "Certificate", cfg.certificate_arn)
            if cfg.certificate_arn
            else None
        )
        self.service = patterns.ApplicationLoadBalancedFargateService(
            self,
            "Service",
            cluster=cluster,
            service_name=name(cfg.stage, "service"),
            cpu=cfg.service.cpu,
            memory_limit_mib=cfg.service.memory_mib,
            desired_count=cfg.service.min_count,
            capacity_provider_strategies=[
                ecs.CapacityProviderStrategy(
                    capacity_provider="FARGATE_SPOT" if cfg.service.spot else "FARGATE", weight=1
                )
            ],
            task_image_options=patterns.ApplicationLoadBalancedTaskImageOptions(
                image=ecs.ContainerImage.from_ecr_repository(repository, cfg.service.image_tag),
                container_port=CONTAINER_PORT,
                environment=environment,
                secrets=secrets,
                log_driver=ecs.LogDrivers.aws_logs(stream_prefix="app", log_group=log_group),
            ),
            certificate=certificate,
            redirect_http=certificate is not None,
            protocol=elbv2.ApplicationProtocol.HTTPS
            if certificate
            else elbv2.ApplicationProtocol.HTTP,
            public_load_balancer=True,
            circuit_breaker=ecs.DeploymentCircuitBreaker(rollback=True),
            min_healthy_percent=100,
            max_healthy_percent=200,
            health_check_grace_period=Duration.seconds(30),
        )
        self.service.task_definition.default_container.add_ulimits(  # type: ignore[union-attr]
            ecs.Ulimit(name=ecs.UlimitName.NOFILE, soft_limit=65536, hard_limit=65536)
        )
        if not run_tasks:
            # The pattern insists on desiredCount > 0; the generated resource can still say 0 (escape hatch).
            cfn_service = self.service.service.node.default_child
            if not isinstance(
                cfn_service, ecs.CfnService
            ):  # pragma: no cover - CDK internals changed
                raise TypeError("unexpected ECS service resource")
            cfn_service.desired_count = 0
        self.service.target_group.configure_health_check(path=HEALTH_PATH, healthy_http_codes="200")
        self.service.target_group.set_attribute("deregistration_delay.timeout_seconds", "30")
        # The rule lives in this stack (not on the database's group in the Data stack): Service depends on Data,
        # never the other way round, so there is no cross-stack cycle.
        ec2.CfnSecurityGroupIngress(
            self,
            "PostgresFromService",
            group_id=database.security_group.security_group_id,
            source_security_group_id=self.service.service.connections.security_groups[
                0
            ].security_group_id,
            ip_protocol="tcp",
            from_port=5432,
            to_port=5432,
            description="service to Postgres",
        )
        scaling = self.service.service.auto_scale_task_count(
            min_capacity=desired, max_capacity=cfg.service.max_count
        )
        scaling.scale_on_cpu_utilization("Cpu", target_utilization_percent=60)
        if cfg.stage != "ci":
            self._access_logs(cfg, removal)
        if cfg.alarms.enabled:
            self._alarms(cfg)
        if cfg.waf is not WafMode.OFF:
            self._waf(cfg)

    def _access_logs(self, cfg: StageConfig, removal: RemovalPolicy) -> None:
        bucket = s3.Bucket(
            self,
            "AccessLogs",
            encryption=s3.BucketEncryption.S3_MANAGED,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True,
            removal_policy=removal,
            auto_delete_objects=False,
            lifecycle_rules=[s3.LifecycleRule(expiration=Duration.days(90))],
        )
        self.service.load_balancer.log_access_logs(bucket, prefix=name(cfg.stage, "alb"))

    def _alarms(self, cfg: StageConfig) -> None:
        topic = sns.Topic(self, "Alarms", topic_name=name(cfg.stage, "alarms"), enforce_ssl=True)
        if cfg.alarms.email:
            topic.add_subscription(subs.EmailSubscription(cfg.alarms.email))
        action = cw_actions.SnsAction(topic)
        metrics = self.service.load_balancer.metrics
        for alarm_id, metric, threshold in (
            ("Http5xx", metrics.http_code_target(elbv2.HttpCodeTarget.TARGET_5XX_COUNT), 10),
            ("LatencyP99", metrics.target_response_time(statistic="p99"), 2),
            ("Cpu", self.service.service.metric_cpu_utilization(), 85),
        ):
            alarm = metric.with_(period=Duration.minutes(5)).create_alarm(
                self,
                alarm_id,
                alarm_name=name(cfg.stage, alarm_id.lower()),
                threshold=threshold,
                evaluation_periods=2,
                treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
            )
            alarm.add_alarm_action(action)

    def _waf(self, cfg: StageConfig) -> None:
        override = (
            wafv2.CfnWebACL.OverrideActionProperty(count={})
            if cfg.waf is WafMode.COUNT
            else wafv2.CfnWebACL.OverrideActionProperty(none={})
        )
        acl = wafv2.CfnWebACL(
            self,
            "WebAcl",
            name=name(cfg.stage, "waf"),
            scope="REGIONAL",
            default_action=wafv2.CfnWebACL.DefaultActionProperty(allow={}),
            visibility_config=wafv2.CfnWebACL.VisibilityConfigProperty(
                cloud_watch_metrics_enabled=True,
                metric_name=name(cfg.stage, "waf"),
                sampled_requests_enabled=True,
            ),
            rules=[
                wafv2.CfnWebACL.RuleProperty(
                    name="aws-common",
                    priority=0,
                    override_action=override,
                    statement=wafv2.CfnWebACL.StatementProperty(
                        managed_rule_group_statement=wafv2.CfnWebACL.ManagedRuleGroupStatementProperty(
                            vendor_name="AWS", name="AWSManagedRulesCommonRuleSet"
                        )
                    ),
                    visibility_config=wafv2.CfnWebACL.VisibilityConfigProperty(
                        cloud_watch_metrics_enabled=True,
                        metric_name=name(cfg.stage, "waf-common"),
                        sampled_requests_enabled=True,
                    ),
                )
            ],
        )
        wafv2.CfnWebACLAssociation(
            self,
            "WebAclAssociation",
            resource_arn=self.service.load_balancer.load_balancer_arn,
            web_acl_arn=acl.attr_arn,
        )
