#!/usr/bin/env bash
# Local emulator lifecycle: up | down | health | assert-local  [floci | aws-emulator]
set -euo pipefail
cd "$(dirname "$0")/.."
cmd=${1:?usage: emu.sh up|down|health|assert-local [target]}
target=${2:-${AWS_TARGET:-floci}}
emu_dir="$HOME/.aws/emulator/14297"
compose() { docker compose -f emulator/compose.yaml "$@"; }
health() {
  case "$target" in
    floci) curl -sf -o /dev/null http://127.0.0.1:14566/_floci/info || curl -sf -o /dev/null http://127.0.0.1:14566/_localstack/health ;;
    aws-emulator) curl -sf --cacert "$emu_dir/ca.pem" https://127.0.0.1:14297/__admin/health >/dev/null ;;
    *) echo "no local emulator for target '$target'" >&2; return 2 ;;
  esac
}
case "$cmd" in
  up)
    if [ "$target" = aws-emulator ]; then
      mkdir -p "$emu_dir"  # must exist before the mount, or Docker creates it as root
      echo "AWS Emulator telemetry is on by default upstream; it is started here with EMULATOR_TELEMETRY=off."
      # Always the latest release (security fixes and coverage ship only there): rebuild without the layer cache.
      EMU_UID=$(id -u) EMU_GID=$(id -g) compose --profile aws-emulator build --pull --no-cache aws-emulator >/dev/null
      EMU_UID=$(id -u) EMU_GID=$(id -g) compose --profile aws-emulator up -d aws-emulator
      docker compose -f emulator/compose.yaml exec -T aws-emulator aws-emulator -v | head -1
    else
      compose --profile "$target" up -d "$target"
    fi
    for _ in $(seq 90); do health 2>/dev/null && break; sleep 1; done
    health || { echo "emulator $target is not healthy" >&2; exit 1; }
    "$0" assert-local "$target"
    echo "emulator $target: healthy" ;;
  down)
    compose --profile floci --profile aws-emulator down --remove-orphans >/dev/null 2>&1 || true ;;
  health) health && echo "emulator $target: healthy" ;;
  assert-local)
    account=$( ( . <(scripts/aws-env.sh "$target") && aws sts get-caller-identity --query Account --output text ) )
    [ "$account" = "000000000000" ] || { echo "REFUSED: caller account is '$account', not the emulator's 000000000000" >&2; exit 1; }
    echo "assert-local $target: account 000000000000" ;;
  *) echo "unknown command $cmd" >&2; exit 2 ;;
esac
