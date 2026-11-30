"""Template snapshots per stage: any change to the synthesised CloudFormation shows up in review.

The first run records tests/snapshots/<stack>.json; later runs compare. After an intended change, run
`make snapshots` and commit the updated files with the change that caused them.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from .conftest import synth

SNAPSHOTS = Path(__file__).parent / "snapshots"


@pytest.mark.parametrize("stage", ["ci", "stg", "prod"])
def test_templates_match_their_snapshots(stage: str) -> None:
    synthesised = synth(stage)
    for stack in synthesised.stacks:
        current = json.dumps(synthesised.template(stack).to_json(), indent=1, sort_keys=True) + "\n"
        path = SNAPSHOTS / f"{stack.stack_name}.json"
        if os.environ.get("UPDATE_SNAPSHOTS") or not path.exists():
            path.write_text(current)
            continue
        assert current == path.read_text(), f"{path.name} changed: review, then `make snapshots`"
