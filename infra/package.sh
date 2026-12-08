#!/usr/bin/env bash
# Build one deployment zip per Lambda function.
#
# Layout inside each zip:
#   handler.py      <- src/<function>/handler.py
#   common/         <- src/common/
# which is why the code says "from common import ..." and the template sets
# Handler: handler.lambda_handler.
#
# No pip install step: the functions use only the Python standard library plus
# the boto3 that the Lambda runtime already provides. That is what keeps this
# deployable in a Learner Lab session with no build tooling.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="${ROOT}/build"
FUNCTIONS=(auth exams submissions grading reports)

command -v zip >/dev/null 2>&1 || { echo "ERROR: 'zip' is not installed." >&2; exit 1; }

rm -rf "${BUILD_DIR}"
mkdir -p "${BUILD_DIR}"

for fn in "${FUNCTIONS[@]}"; do
  stage="${BUILD_DIR}/stage-${fn}"
  mkdir -p "${stage}"
  cp "${ROOT}/src/${fn}/handler.py" "${stage}/handler.py"
  cp -r "${ROOT}/src/common" "${stage}/common"
  # Strip caches so the zip is byte-stable and its hash only changes with code.
  find "${stage}" -name '__pycache__' -type d -prune -exec rm -rf {} +
  find "${stage}" -name '*.pyc' -delete
  ( cd "${stage}" && zip -q -r -X "${BUILD_DIR}/${fn}.zip" . )
  rm -rf "${stage}"
  size=$(wc -c < "${BUILD_DIR}/${fn}.zip")
  printf '  built %-12s %6s bytes\n' "${fn}.zip" "${size}"
done

echo "Packages are in ${BUILD_DIR}"
