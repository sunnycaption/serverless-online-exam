#!/usr/bin/env bash
# Environment audit. Reports what is installed, what is missing, and what is
# only needed for part of the work. Run it first on a new machine; its output
# belongs in evidence/week1/ as proof of the environment check.
set -uo pipefail

ok=0; missing=0
row() { printf '  %-22s %-12s %s\n' "$1" "$2" "$3"; }

printf '==========================================================\n'
printf ' Environment audit  %s\n' "$(date -u '+%Y-%m-%d %H:%M:%S') UTC"
printf '==========================================================\n'
printf '  %-22s %-12s %s\n' "TOOL" "STATUS" "DETAIL"
printf '  %s\n' "--------------------------------------------------------"

probe() { # probe <name> <command> <version args> <requirement>
  local name="$1" cmd="$2" args="$3" need="$4"
  if command -v "${cmd}" >/dev/null 2>&1; then
    local version; version="$(${cmd} ${args} 2>&1 | head -1 | cut -c1-48)"
    row "${name}" "installed" "${version}"
    ok=$((ok+1))
  else
    row "${name}" "MISSING" "${need}"
    missing=$((missing+1))
  fi
}

probe "git"          git          "--version"        "required: install from git-scm.com"
probe "python3"      python3      "--version"        "required: 3.10 or newer"
probe "pip3"         pip3         "--version"        "required: ships with python"
probe "aws (CLI v2)" aws          "--version"        "required: AWS CLI v2"
probe "docker"       docker       "--version"        "required for the local dev container"
probe "docker compose" docker     "compose version"  "required: bundled with Docker Desktop"
probe "node"         node         "--version"        "optional: not used by this project"
probe "zip"          zip          "-v"               "required by infra/package.sh"
probe "curl"         curl         "--version"        "required by infra/verify.sh"
probe "sam"          sam          "--version"        "optional: this project deploys with plain CloudFormation"

printf '\n--- Python version check ---\n'
python3 - <<'PY'
import sys
major, minor = sys.version_info[:2]
status = "OK" if (major, minor) >= (3, 10) else "TOO OLD"
print("  python %d.%d.%d  -> %s (3.10+ required)" % (sys.version_info[:3] + (status,)))
PY

printf '\n--- Python packages (development only; Lambda needs none of these) ---\n'
python3 - <<'PY'
import importlib
for module, why in [
    ("pytest", "test runner"),
    ("jwt", "cross-validates the hand-written JWT implementation"),
    ("locust", "load testing"),
    ("requests", "integration tests"),
    ("yaml", "CloudFormation template validator"),
    ("boto3", "only needed if you script AWS locally; Lambda provides its own"),
]:
    try:
        importlib.import_module(module)
        print("  %-10s installed    %s" % (module, why))
    except ImportError:
        print("  %-10s MISSING      %s" % (module, why))
PY

printf '\n--- Docker daemon ---\n'
if command -v docker >/dev/null 2>&1; then
  if docker info >/dev/null 2>&1; then
    printf '  daemon is running: %s\n' "$(docker info --format '{{.ServerVersion}}' 2>/dev/null)"
  else
    printf '  Docker CLI is present but the daemon is NOT reachable.\n'
    printf '  Start Docker Desktop. Having the CLI is not the same as having Docker running.\n'
  fi
fi

printf '\n--- AWS credentials ---\n'
if command -v aws >/dev/null 2>&1; then
  if aws sts get-caller-identity >/dev/null 2>&1; then
    aws sts get-caller-identity --output table
    printf '  region: %s\n' "${AWS_REGION:-${AWS_DEFAULT_REGION:-not set}}"
  else
    printf '  Not authenticated. Run: source scripts/set-aws-creds.sh\n'
  fi
fi

printf '\n==========================================================\n'
printf ' %d tool(s) present, %d missing\n' "${ok}" "${missing}"
printf '==========================================================\n'
