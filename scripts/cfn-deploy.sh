#!/usr/bin/env bash
# Deploy synthesised CloudFormation templates to a LOCAL emulator, in the order given, then report every stack's
# status and how many of its resources really exist. Real AWS is refused: use the IaC tool's own deploy with real
# credentials for that (a manual, reviewed step).
#   scripts/cfn-deploy.sh deploy|destroy <target> <region> <template-dir> <stack-name>...
# <template-dir> is a CDK cloud assembly (templates found by stack name through manifest.json, nested assemblies
# included) or a plain directory of <stack-name>.template.json / .yaml files, optionally with <stack-name>.params
# (Key=Value lines) and a `tags` file (Key=Value lines).
set -euo pipefail
cd "$(dirname "$0")/.."
cmd=${1:?deploy|destroy}; target=${2:?target}; region=${3:?region}; dir=${4:?template dir}; shift 4
[ "$target" != aws ] || { echo "refused: this script deploys to local emulators only" >&2; exit 3; }
scripts/emu.sh assert-local "$target" >/dev/null
# shellcheck disable=SC1090
. <(scripts/aws-env.sh "$target" "$region")

template_for() {
  python3 - "$dir" "$1" <<'PY'
import json, sys
from pathlib import Path

root, wanted = Path(sys.argv[1]), sys.argv[2]
for manifest in sorted(root.rglob("manifest.json")):
    for artifact in json.loads(manifest.read_text()).get("artifacts", {}).values():
        props = artifact.get("properties", {})
        if artifact.get("type") == "aws:cloudformation:stack" and props.get("stackName") == wanted:
            print(manifest.parent / props["templateFile"])
            sys.exit(0)
for suffix in (".template.json", ".template.yaml", ".yaml"):
    if (root / f"{wanted}{suffix}").is_file():
        print(root / f"{wanted}{suffix}")
        sys.exit(0)
sys.exit(1)
PY
}

case "$cmd" in
  deploy)
    for stack in "$@"; do
      template=$(template_for "$stack") || { echo "no template for stack $stack in $dir" >&2; exit 2; }
      echo "deploy $stack ($target) from ${template#"$dir"/}"
      extra=()
      # Optional, written by the template's own tooling: Key=Value lines per stack, and tags for all stacks.
      if [ -f "$dir/$stack.params" ]; then mapfile -t params < "$dir/$stack.params"; extra+=(--parameter-overrides "${params[@]}"); fi
      if [ -f "$dir/tags" ]; then mapfile -t tags < "$dir/tags"; extra+=(--tags "${tags[@]}"); fi
      aws cloudformation deploy --stack-name "$stack" --template-file "$template" "${extra[@]}" \
        --no-fail-on-empty-changeset --capabilities CAPABILITY_IAM CAPABILITY_NAMED_IAM >/dev/null
      status=$(aws cloudformation describe-stacks --stack-name "$stack" --query 'Stacks[0].StackStatus' --output text)
      complete=$(aws cloudformation list-stack-resources --stack-name "$stack" \
        --query 'length(StackResourceSummaries[?ends_with(ResourceStatus, `_COMPLETE`)])' --output text)
      total=$(aws cloudformation list-stack-resources --stack-name "$stack" \
        --query 'length(StackResourceSummaries)' --output text)
      echo "  $stack: $status, $complete/$total resources complete"
    done ;;
  destroy)
    for (( i=$#; i>0; i-- )); do
      stack=${!i}; echo "delete $stack"
      aws cloudformation delete-stack --stack-name "$stack"
      aws cloudformation wait stack-delete-complete --stack-name "$stack" || true
    done ;;
  *) echo "unknown command $cmd" >&2; exit 2 ;;
esac
