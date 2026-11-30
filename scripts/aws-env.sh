#!/usr/bin/env bash
# Print the environment for one AWS target; use it in a subshell:   ( . <(scripts/aws-env.sh floci) && aws ... )
# Real-credential variables are always unset first, so a local run can never reach a real account by accident.
# Targets: floci | aws-emulator | aws (real AWS: refused unless ALLOW_REAL_AWS=yes).
set -euo pipefail
target=${1:-${AWS_TARGET:-floci}}
region=${2:-${AWS_REGION:-us-east-1}}
emu_dir="$HOME/.aws/emulator/14297"
if [ "$target" != aws ]; then
cat <<UNSET
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_PROFILE AWS_DEFAULT_PROFILE \\
  AWS_WEB_IDENTITY_TOKEN_FILE AWS_ROLE_ARN AWS_ROLE_SESSION_NAME AWS_CONTAINER_CREDENTIALS_RELATIVE_URI \\
  AWS_CONTAINER_CREDENTIALS_FULL_URI AWS_CONTAINER_AUTHORIZATION_TOKEN AWS_CA_BUNDLE \\
  AWS_SHARED_CREDENTIALS_FILE AWS_CONFIG_FILE AWS_ENDPOINT_URL
export AWS_REGION=$region AWS_DEFAULT_REGION=$region AWS_EC2_METADATA_DISABLED=true AWS_PAGER=""
UNSET
fi
case "$target" in
  floci)
    echo 'export AWS_ENDPOINT_URL=http://127.0.0.1:14566 AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test' ;;
  aws-emulator)
    echo "export AWS_ENDPOINT_URL=https://127.0.0.1:14297"
    echo "export AWS_SHARED_CREDENTIALS_FILE=$emu_dir/emulator_credentials AWS_CONFIG_FILE=$emu_dir/config"
    echo "export AWS_CA_BUNDLE=$emu_dir/ca.pem" ;;
  aws)
    if [ "${ALLOW_REAL_AWS:-}" = yes ]; then echo ": real AWS, credentials from your own environment"
    else echo "echo 'refused: real AWS needs ALLOW_REAL_AWS=yes (and is a deliberate, manual step)' >&2; false"; fi ;;
  *) echo "echo 'unknown AWS target: $target (floci | aws-emulator | aws)' >&2; false" ;;
esac
