#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
export PYTHONPATH="${REPO_DIR}/src"
exec /usr/bin/env python3 -m unittest discover -s "${REPO_DIR}/tests" -p 'test_*.py' -v
