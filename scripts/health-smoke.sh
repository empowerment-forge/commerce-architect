#!/usr/bin/env bash
set -euo pipefail

base_url=$1
expected_status=$2
expected_health=$3
expected_database=$4
host=${5:-}
tmp_dir=$(mktemp -d)
trap 'rm -rf "${tmp_dir}"' EXIT
headers=(-H 'X-Forwarded-Proto: https')
if [ -n "${host}" ]; then
  headers+=(-H "Host: ${host}")
fi
status=$(curl --silent --show-error --dump-header "${tmp_dir}/headers" \
  --output "${tmp_dir}/body" --write-out '%{http_code}' \
  "${headers[@]}" "${base_url}/health/")
test "${status}" = "${expected_status}"
content_type=$(awk 'tolower($1) == "content-type:" {sub(/\r$/, "", $2); print tolower($2)}' "${tmp_dir}/headers")
test "${content_type}" = 'application/json'
jq --exit-status --arg status "${expected_health}" --arg database "${expected_database}" \
  '. == {status: $status, database: $database}' "${tmp_dir}/body" >/dev/null
