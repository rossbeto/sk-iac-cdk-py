"""The stage config: every file loads, and the prod rules refuse an unsafe prod."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from sk_iac_cdk_py.config import CONFIG_DIR, STAGES, StageConfig, WafMode


@pytest.mark.parametrize("stage", STAGES)
def test_every_stage_file_loads(stage: str) -> None:
    assert StageConfig.load(stage).stage == stage


def test_unknown_stage() -> None:
    with pytest.raises(ValueError, match="unknown stage"):
        StageConfig.load("qa")


def unsafe_prod(tmp_path: Path, **changes: object) -> Path:
    data = yaml.safe_load((CONFIG_DIR / "prod.yaml").read_text())
    for dotted, value in changes.items():
        *path, key = dotted.split("__")
        target = data
        for part in path:
            target = target[part]
        target[key] = value
    (tmp_path / "prod.yaml").write_text(yaml.safe_dump(data))
    return tmp_path


@pytest.mark.parametrize(
    ("change", "value", "message"),
    [
        ("network__az_count", 2, "az_count"),
        ("network__flow_logs", False, "flow logs"),
        ("service__min_count", 1, "min_count"),
        ("service__spot", True, "Spot"),
        ("alarms__enabled", False, "alarms"),
        ("waf", "count", "WAF"),
        ("retain_data", False, "retain_data"),
        ("certificate_arn", "", "certificate"),
        ("database__multi_az", False, "multi_az"),
        ("database__deletion_protection", False, "deletion_protection"),
        ("database__backup_retention_days", 7, "backups"),
    ],
)
def test_prod_rules(tmp_path: Path, change: str, value: object, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        StageConfig.load("prod", unsafe_prod(tmp_path, **{change: value}))


def test_min_count_cannot_exceed_max_count(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="min_count must not exceed"):
        StageConfig.load("prod", unsafe_prod(tmp_path, service__min_count=9))


def test_unknown_keys_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="extra"):
        StageConfig.load("prod", unsafe_prod(tmp_path, network__typo=1))


def test_waf_modes() -> None:
    assert [StageConfig.load(s).waf for s in STAGES] == [WafMode.OFF, WafMode.COUNT, WafMode.BLOCK]
