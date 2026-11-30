"""cdk-nag really gates synth, and the import-linter contracts hold (with negative tests)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from aws_cdk import Stack, Validations
from aws_cdk import aws_s3 as s3
from cdk_nag import AwsSolutionsChecks

from sk_iac_cdk_py.app import new_app

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "sk_iac_cdk_py"
LINT_IMPORTS = Path(sys.executable).parent / "lint-imports"


def test_nag_fails_synth_on_an_unacknowledged_finding() -> None:
    """A bucket without encryption-in-transit rules: the plugin must reject it (proves the gate is on)."""
    app = new_app()
    stack = Stack(app, "Insecure")
    s3.Bucket(stack, "Open")
    Validations.of(app).add_plugins(AwsSolutionsChecks(app, verbose=True))
    with pytest.raises(Exception, match="AwsSolutions"):
        app.synth()


def lint_imports(src: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(LINT_IMPORTS), "--config", str(ROOT / "pyproject.toml"), "--no-cache"],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(src)},
        capture_output=True,
        text=True,
        check=False,
    )


def test_contracts_hold() -> None:
    result = lint_imports(ROOT / "src")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "0 broken" in result.stdout


@pytest.mark.parametrize(
    ("module", "bad_import", "contract"),
    [
        ("stacks/network.py", f"import {PACKAGE}.stage", "layers"),
        ("config.py", "import aws_cdk", "CDK-free"),
    ],
)
def test_contract_fires_on_a_violation(
    tmp_path: Path, module: str, bad_import: str, contract: str
) -> None:
    shutil.copytree(ROOT / "src", tmp_path / "src")
    target = tmp_path / "src" / PACKAGE / module
    target.write_text(
        target.read_text(encoding="utf-8") + f"\n{bad_import}  # deliberate violation\n"
    )
    result = lint_imports(tmp_path / "src")
    assert result.returncode != 0
    assert contract in result.stdout
