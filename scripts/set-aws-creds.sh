#!/usr/bin/env bash
# Load AWS Academy Learner Lab credentials into the current shell.
#
# IMPORTANT: run it with `source`, not as a normal script. A child process
# cannot change its parent shell's environment.
#
#   source scripts/set-aws-creds.sh
#
# Where to get the values: in the Learner Lab page click "AWS Details", then
# "Show" next to "AWS CLI". You get a block beginning [default] with
# aws_access_key_id, aws_secret_access_key and aws_session_token.
#
# These credentials are temporary. They expire when the lab session ends, and
# every lab session issues new ones, so expect to re-run this each sitting.
#
# This script never writes the values to a file, and nothing here is committed:
# .gitignore excludes .env and aws-creds.*.

if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
  echo "ERROR: use 'source scripts/set-aws-creds.sh', not './scripts/set-aws-creds.sh'." >&2
  exit 1
fi

echo "Paste the Learner Lab AWS CLI block, then press Ctrl-D:"
echo "(the [default] line can be included or left out)"
CREDS_BLOCK="$(cat)"

_extract() { printf '%s' "${CREDS_BLOCK}" | grep -E "^[[:space:]]*$1[[:space:]]*=" | head -1 | cut -d= -f2- | tr -d '[:space:]'; }

AWS_ACCESS_KEY_ID="$(_extract aws_access_key_id)"
AWS_SECRET_ACCESS_KEY="$(_extract aws_secret_access_key)"
AWS_SESSION_TOKEN="$(_extract aws_session_token)"

if [[ -z "${AWS_ACCESS_KEY_ID}" || -z "${AWS_SECRET_ACCESS_KEY}" ]]; then
  echo "ERROR: could not find aws_access_key_id / aws_secret_access_key in that text." >&2
  unset CREDS_BLOCK AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
  return 1
fi
if [[ -z "${AWS_SESSION_TOKEN}" ]]; then
  echo "WARNING: no aws_session_token found. Learner Lab credentials always include one;" >&2
  echo "         without it most calls will fail with InvalidClientTokenId." >&2
fi

export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
export AWS_REGION="${AWS_REGION:-us-east-1}"
export AWS_DEFAULT_REGION="${AWS_REGION}"
unset CREDS_BLOCK

echo
echo "Exported credentials for region ${AWS_REGION}."
echo "Access key ends with: ...${AWS_ACCESS_KEY_ID: -4}"
echo
if aws sts get-caller-identity --output table 2>/dev/null; then
  echo "Authentication works. You can now run ./infra/deploy.sh"
else
  echo "Authentication FAILED. The credentials are probably expired; start the lab again." >&2
  return 1
fi
