#!/usr/bin/env python3
"""Check the per-environment configuration files of this project (masterplan §5.3).

Rules, read from ``config/config-check.toml``:

1. **Parity**: every environment file defines the same set of keys, so no key is forgotten in prod.
2. **No secret literals**: a key that looks like a secret (``*_PASSWORD``, ``*_TOKEN`` ...) must be
   empty or hold a reference (``secretsmanager:...``, ``ssm:...``, ``env:...``), never a value.
3. **Invariants**: per environment (or for all deployed environments) a key must have a value.
   A rule value is matched as: ``re:<regex>`` (full match), ``not:<value>``, ``set`` (non-empty),
   otherwise equality (case-insensitive for true/false).
4. **Forbidden values**: values that must not appear in an environment (``localhost`` in prod).

Formats: ``dotenv`` (stdlib), ``json`` (stdlib), ``yaml`` (needs PyYAML; nested keys become
``a.b.c``). Stdlib only for dotenv/json, so every stack can run it with any Python 3.11+.

    python3 scripts/config_check.py [--root .] [--config config/config-check.toml]

Exit code 0 when clean, 1 with one line per problem otherwise.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_SECRET_PATTERNS = (
    "*_PASSWORD",
    "*_SECRET",
    "*_SECRET_KEY",
    "SECRET_KEY",
    "*_TOKEN",
    "*_API_KEY",
    "*_PRIVATE_KEY",
    "*.password",
    "*.secret",
    "*.token",
    "*.api-key",
)
DEFAULT_REFERENCE_PREFIXES = ("secretsmanager:", "ssm:", "env:", "${")
DEPLOYED = "deployed"


@dataclass(frozen=True)
class Settings:
    fmt: str
    files: Mapping[str, str]
    deployed: Sequence[str]
    secret_patterns: Sequence[str] = DEFAULT_SECRET_PATTERNS
    reference_prefixes: Sequence[str] = DEFAULT_REFERENCE_PREFIXES
    invariants: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    forbidden: Mapping[str, Sequence[str]] = field(default_factory=dict)
    parity_ignore: Sequence[str] = ()


def load_settings(path: Path) -> Settings:
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    layout = raw.get("layout", {})
    secrets = raw.get("secrets", {})
    return Settings(
        fmt=layout.get("format", "dotenv"),
        files=dict(layout["files"]),
        deployed=tuple(layout.get("deployed", ("ci", "stg", "prod"))),
        secret_patterns=tuple(secrets.get("key_patterns", DEFAULT_SECRET_PATTERNS)),
        reference_prefixes=tuple(secrets.get("reference_prefixes", DEFAULT_REFERENCE_PREFIXES)),
        invariants={env: dict(rules) for env, rules in raw.get("invariants", {}).items()},
        forbidden={env: tuple(vals) for env, vals in raw.get("forbidden", {}).items()},
        parity_ignore=tuple(layout.get("parity_ignore", ())),
    )


# ---------------------------------------------------------------------------- parsing


def parse_dotenv(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        stripped = stripped.removeprefix("export ")
        if "=" not in stripped:
            raise ValueError(f"line {number}: expected KEY=VALUE")
        key, value = stripped.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def flatten(data: Mapping[str, Any], prefix: str = "") -> dict[str, str]:
    flat: dict[str, str] = {}
    for key, value in data.items():
        name = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(value, Mapping):
            flat.update(flatten(value, name))
        elif isinstance(value, bool):
            flat[name] = "true" if value else "false"
        elif value is None:
            flat[name] = ""
        elif isinstance(value, list):
            flat[name] = json.dumps(value)
        else:
            flat[name] = str(value)
    return flat


def parse(fmt: str, text: str) -> dict[str, str]:
    if fmt == "dotenv":
        return parse_dotenv(text)
    if fmt == "json":
        return flatten(json.loads(text) or {})
    if fmt == "yaml":
        import yaml  # noqa: PLC0415  (optional dependency, only for yaml layouts)

        return flatten(yaml.safe_load(text) or {})
    raise ValueError(f"unknown format {fmt!r}")


# ---------------------------------------------------------------------------- rules


def is_secret_key(key: str, patterns: Sequence[str]) -> bool:
    return any(fnmatch.fnmatchcase(key.upper(), p.upper()) for p in patterns)


def matches(rule: str, value: str) -> bool:
    if rule == "set":
        return value != ""
    if rule.startswith("re:"):
        return re.fullmatch(rule[3:], value) is not None
    if rule.startswith("not:"):
        return value.lower() != rule[4:].lower()
    return value.lower() == rule.lower()


def check(settings: Settings, configs: Mapping[str, Mapping[str, str]]) -> list[str]:
    problems: list[str] = []
    all_keys = set().union(*(set(c) for c in configs.values())) if configs else set()
    ignored = {
        k for k in all_keys if any(fnmatch.fnmatchcase(k, p) for p in settings.parity_ignore)
    }
    for env, values in configs.items():
        for key in sorted(all_keys - set(values) - ignored):
            problems.append(f"{env}: missing key {key} (defined in another environment)")
        for key, value in sorted(values.items()):
            if (
                is_secret_key(key, settings.secret_patterns)
                and value
                and not value.startswith(tuple(settings.reference_prefixes))
            ):
                problems.append(
                    f"{env}: {key} holds a literal secret; use a reference or leave empty"
                )
    for scope, rules in settings.invariants.items():
        envs = settings.deployed if scope == DEPLOYED else (scope,)
        for env in envs:
            found = configs.get(env)
            if found is None:
                problems.append(f"{scope}: invariant for unknown environment {env}")
                continue
            for key, rule in rules.items():
                if key not in found:
                    problems.append(f"{env}: invariant key {key} is not defined")
                elif not matches(str(rule), found[key]):
                    problems.append(f"{env}: {key}={found[key]!r} breaks invariant {rule!r}")
    for scope, needles in settings.forbidden.items():
        envs = settings.deployed if scope == DEPLOYED else (scope,)
        for env in envs:
            for key, value in sorted(configs.get(env, {}).items()):
                for needle in needles:
                    if needle.lower() in value.lower():
                        problems.append(f"{env}: {key} contains forbidden value {needle!r}")
    return problems


def run(root: Path, config: Path) -> list[str]:
    settings = load_settings(config)
    configs: dict[str, dict[str, str]] = {}
    problems: list[str] = []
    for env, rel in settings.files.items():
        path = root / rel
        if not path.is_file():
            problems.append(f"{env}: file {rel} does not exist")
            continue
        try:
            configs[env] = parse(settings.fmt, path.read_text(encoding="utf-8"))
        except ValueError as exc:
            problems.append(f"{env}: {rel}: {exc}")
    for env in settings.deployed:
        if env not in settings.files:
            problems.append(f"{env}: deployed environment has no configuration file")
    return problems + check(settings, configs)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path())
    parser.add_argument("--config", type=Path, default=None)
    args = parser.parse_args(argv)
    config = args.config or args.root / "config" / "config-check.toml"
    problems = run(args.root, config)
    for problem in problems:
        print(f"config-check: {problem}")
    if not problems:
        print(f"config-check: ok ({config})")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
