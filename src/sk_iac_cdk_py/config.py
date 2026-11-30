"""Typed stage configuration (masterplan §6.1): one YAML file per stage, validated before anything is built.

The prod rules live here *and* in config/config-check.toml: the typed check stops a wrong value at synth time,
the file check stops it in review.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
STAGES = ("ci", "stg", "prod")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class WafMode(StrEnum):
    OFF = "off"
    COUNT = "count"
    BLOCK = "block"


class Network(Strict):
    cidr: str = "10.0.0.0/16"
    az_count: int = Field(ge=2, le=3)
    nat_gateways: int = Field(ge=0, le=3)
    flow_logs: bool


class Service(Strict):
    cpu: Literal[256, 512, 1024, 2048, 4096]
    memory_mib: int = Field(ge=512)
    min_count: int = Field(ge=1)
    max_count: int = Field(ge=1)
    spot: bool
    log_retention_days: Literal[1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365]
    container_insights: Literal["disabled", "enabled", "enhanced"]
    image_tag: str = "latest"


class Database(Strict):
    instance_class: str
    multi_az: bool
    allocated_storage_gib: int = Field(ge=20)
    backup_retention_days: int = Field(ge=1, le=35)
    deletion_protection: bool
    performance_insights: bool


class Alarms(Strict):
    enabled: bool
    email: str = ""


class Github(Strict):
    create_oidc_provider: bool


class StageConfig(Strict):
    stage: Literal["ci", "stg", "prod"]
    account: str = Field(pattern=r"^\d{12}$")
    region: str
    certificate_arn: str = ""
    retain_data: bool
    network: Network
    service: Service
    database: Database | None = None
    alarms: Alarms
    github: Github
    waf: WafMode
    nag_acknowledgements: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.service.min_count > self.service.max_count:
            raise ValueError("service.min_count must not exceed service.max_count")
        if self.stage == "prod":
            problems = [
                msg
                for ok, msg in (
                    (self.network.az_count >= 3, "network.az_count must be 3"),
                    (self.network.nat_gateways == self.network.az_count, "one NAT gateway per AZ"),
                    (self.network.flow_logs, "VPC flow logs on"),
                    (self.service.min_count >= 2, "service.min_count >= 2"),
                    (not self.service.spot, "no Spot capacity"),
                    (self.database is None or self.database.multi_az, "database.multi_az on"),
                    (
                        self.database is None or self.database.deletion_protection,
                        "database.deletion_protection on",
                    ),
                    (
                        self.database is None or self.database.backup_retention_days >= 30,
                        "database backups >= 30 days",
                    ),
                    (self.alarms.enabled, "alarms on"),
                    (self.waf is WafMode.BLOCK, "WAF in block mode"),
                    (self.retain_data, "retain_data on"),
                    (bool(self.certificate_arn), "certificate_arn set (HTTPS)"),
                )
                if not ok
            ]
            if problems:
                raise ValueError("prod rules: " + "; ".join(problems))
        return self

    @classmethod
    def load(cls, stage: str, config_dir: Path = CONFIG_DIR) -> StageConfig:
        if stage not in STAGES:
            raise ValueError(f"unknown stage {stage!r}; one of {', '.join(STAGES)}")
        data = yaml.safe_load((config_dir / f"{stage}.yaml").read_text(encoding="utf-8"))
        return cls.model_validate(data)
