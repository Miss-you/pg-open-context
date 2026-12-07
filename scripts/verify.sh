#!/usr/bin/env bash
# Unified verification gate for pg-open-context:
# 1. Python unit tests
# 2. Go MCP server tests & vet
# 3. Public repo release & copyright red-line validator
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

echo "==> [1/3] Python unit tests"
python3 -m unittest discover -s tests -v

echo "==> [2/3] Go MCP server tests & vet"
(cd mcp_server && go test ./... && go vet ./...)

echo "==> [3/3] Release integrity & copyright red-line validation"
python3 scripts/validate_release.py

echo "All verification gates passed."
