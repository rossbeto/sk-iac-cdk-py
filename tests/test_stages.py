"""What every stage creates, and how the stages differ (masterplan §6.1)."""

from __future__ import annotations

import json
from typing import Any

from aws_cdk import Stack
from aws_cdk.assertions import Template

from sk_iac_cdk_py.app import build, new_app
from sk_iac_cdk_py.config import StageConfig
from sk_iac_cdk_py.naming import SERVICE

from .conftest import Synth, synth


def resources(s: Synth, kind: str) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for stack in s.stacks:
        found.update(s.template(stack).find_resources(kind))
    return found


def props(s: Synth, kind: str) -> list[dict[str, Any]]:
    return [r["Properties"] for r in resources(s, kind).values()]


def test_every_stage_has_the_service_shape(staged: Synth) -> None:
    stage = staged.stage.stage_name
    assert {stack.stack_name for stack in staged.stacks} == {
        f"{SERVICE}-{stage}-network",
        f"{SERVICE}-{stage}-data",
        f"{SERVICE}-{stage}-service",
        f"{SERVICE}-{stage}-deploy-access",
    }
    assert len(resources(staged, "AWS::EC2::VPC")) == 1
    assert len(resources(staged, "AWS::ECS::Service")) == 1
    assert len(resources(staged, "AWS::ElasticLoadBalancingV2::LoadBalancer")) == 1
    assert len(resources(staged, "AWS::RDS::DBInstance")) == 1


def test_service_gets_its_stage_and_secrets_from_the_platform(staged: Synth) -> None:
    (task,) = props(staged, "AWS::ECS::TaskDefinition")
    (container,) = task["ContainerDefinitions"]
    env = {e["Name"]: e["Value"] for e in container["Environment"]}
    assert env["APP_ENV"] == staged.stage.stage_name
    assert env["LOG_FORMAT"] == "json"
    assert [s["Name"] for s in container["Secrets"]] == ["DB_PASSWORD"]
    assert "DB_PASSWORD" not in env
    assert container["PortMappings"][0]["ContainerPort"] == 8000


def test_tags_on_everything(staged: Synth) -> None:
    (vpc,) = props(staged, "AWS::EC2::VPC")
    tags = {t["Key"]: t["Value"] for t in vpc["Tags"]}
    assert tags["env"] == staged.stage.stage_name
    assert tags["service"] == SERVICE


def test_prod_is_protected_and_highly_available(prod: Synth) -> None:
    assert len(props(prod, "AWS::EC2::NatGateway")) == 3
    assert len(props(prod, "AWS::EC2::FlowLog")) == 1
    (db,) = props(prod, "AWS::RDS::DBInstance")
    assert db["MultiAZ"] is True
    assert db["DeletionProtection"] is True
    assert db["BackupRetentionPeriod"] == 30
    assert db["StorageEncrypted"] is True
    (db_resource,) = resources(prod, "AWS::RDS::DBInstance").values()
    assert db_resource["DeletionPolicy"] == "Snapshot"
    (acl,) = props(prod, "AWS::WAFv2::WebACL")
    assert acl["Rules"][0]["OverrideAction"] == {"None": {}}
    assert len(props(prod, "AWS::CloudWatch::Alarm")) == 3
    listeners = props(prod, "AWS::ElasticLoadBalancingV2::Listener")
    assert {lst["Protocol"] for lst in listeners} == {"HTTP", "HTTPS"}  # HTTP only redirects


def test_ci_is_small_and_disposable(ci: Synth) -> None:
    assert len(props(ci, "AWS::EC2::NatGateway")) == 1
    assert props(ci, "AWS::WAFv2::WebACL") == []
    assert props(ci, "AWS::CloudWatch::Alarm") == []
    (service,) = props(ci, "AWS::ECS::Service")
    assert service["CapacityProviderStrategy"][0]["CapacityProvider"] == "FARGATE_SPOT"
    (db,) = props(ci, "AWS::RDS::DBInstance")
    assert db["MultiAZ"] is False
    assert db["DeletionProtection"] is False


def test_stg_counts_waf_findings_instead_of_blocking() -> None:
    (acl,) = props(synth("stg"), "AWS::WAFv2::WebACL")
    assert acl["Rules"][0]["OverrideAction"] == {"Count": {}}


def test_image_tag_can_be_promoted_by_context() -> None:
    (task,) = props(synth("stg", image_tag="sha-abc123"), "AWS::ECS::TaskDefinition")
    image = task["ContainerDefinitions"][0]["Image"]
    assert "sha-abc123" in str(image)


def test_emulator_target_needs_no_bootstrap() -> None:
    emulator = synth("ci", target="emulator")
    for stack in emulator.stacks:
        template = emulator.template(stack).to_json()
        assert "BootstrapVersion" not in template.get("Parameters", {})


def test_emulator_target_runs_no_tasks() -> None:
    (service,) = props(synth("ci", target="emulator"), "AWS::ECS::Service")
    assert service["DesiredCount"] == 0


def test_emulator_target_leaves_untaggable_types_untagged(ci: Synth) -> None:
    """Real templates tag everything; the emulator build rejects tags on scalable targets (README, parity)."""
    (real,) = props(ci, "AWS::ApplicationAutoScaling::ScalableTarget")
    (local,) = props(synth("ci", target="emulator"), "AWS::ApplicationAutoScaling::ScalableTarget")
    assert "Tags" in real
    assert "Tags" not in local


def test_every_stage_pulls_the_one_image_from_the_ci_account() -> None:
    ci_account = StageConfig.load("ci").account
    for stage in ("stg", "prod"):
        (task,) = props(synth(stage), "AWS::ECS::TaskDefinition")
        assert f"{ci_account}.dkr.ecr" in json.dumps(task["ContainerDefinitions"][0]["Image"])


def test_the_shared_repository_lets_stg_and_prod_pull() -> None:
    app = new_app({"stage": "ci"})
    build(app)
    shared = next(
        c for c in app.node.children if isinstance(c, Stack) and c.stack_name.endswith("-shared")
    )
    (repo,) = Template.from_stack(shared).find_resources("AWS::ECR::Repository").values()
    (statement,) = repo["Properties"]["RepositoryPolicyText"]["Statement"]
    principals = json.dumps(statement["Principal"])
    for stage in ("stg", "prod"):
        assert StageConfig.load(stage).account in principals
    assert "ecr:BatchGetImage" in statement["Action"]


def test_deploy_role_trusts_only_this_repository_and_stage_environment(staged: Synth) -> None:
    stage = staged.stage.stage_name
    (role,) = [
        r
        for r in props(staged, "AWS::IAM::Role")
        if r.get("RoleName") == f"{SERVICE}-{stage}-deploy"
    ]
    (statement,) = role["AssumeRolePolicyDocument"]["Statement"]
    assert statement["Action"] == "sts:AssumeRoleWithWebIdentity"
    condition = statement["Condition"]["StringEquals"]
    assert (
        condition["token.actions.githubusercontent.com:sub"]
        == f"repo:OWNER/sk-iac-cdk-py:environment:{stage}"
    )
    assert condition["token.actions.githubusercontent.com:aud"] == "sts.amazonaws.com"
    assert len(props(staged, "AWS::IAM::OIDCProvider")) == 1


def test_emulator_target_has_the_deploy_role_but_no_oidc_provider() -> None:
    local = synth("ci", target="emulator")
    assert props(local, "AWS::IAM::OIDCProvider") == []
    assert any(r.get("RoleName", "").endswith("-ci-deploy") for r in props(local, "AWS::IAM::Role"))
