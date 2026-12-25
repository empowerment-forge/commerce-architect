#!/usr/bin/env bash
set -euo pipefail

source scripts/ci/images.sh

readonly PROJECT=3ee1b9eb-3197-4b93-9ddd-de9e3f09c433
readonly ENVIRONMENT=ce144653-b03a-4d0f-b306-3b0aabff8dda
readonly BACKEND_SERVICE=93c267b7-e8cd-49c4-be9b-abe34aaa4373
readonly FRONTEND_SERVICE=430aa8c4-88a5-4b7f-b433-9c0a3ff6e642
readonly RECORD_IMAGE=ghcr.io/empowerment-forge/commerce-architect-promotion-records
readonly DEVELOPMENT_URL=https://dev-commerce.empowerment-forge.com

railway() {
  npx --yes @railway/cli@5.49.6 "$@"
}

latest_deployment() {
  railway deployment list --project "$PROJECT" --environment "$ENVIRONMENT" \
    --service "$1" --limit 1 --json | jq -ce '.[0] // {}'
}

ensure_idle() {
  local row=$1 status
  status=$(jq -r '.status // "NOT_FOUND"' <<<"$row")
  case "$status" in
    SUCCESS|FAILED|CRASHED|SLEEPING|SKIPPED|REMOVED|NOT_FOUND) ;;
    *) echo "Railway deployment is unresolved ($status). Inspect Railway and retry." >&2; return 1 ;;
  esac
}

deploy() {
  local service=$1 image=$2 name=$3 row old_id current_id status actual_image
  row=$(latest_deployment "$service")
  ensure_idle "$row"
  old_id=$(jq -r '.id // ""' <<<"$row")
  if jq -e --arg image "$image" '.status == "SUCCESS" and .meta.image == $image' <<<"$row" >/dev/null; then
    echo "$name already running $image ($old_id)"
    return
  fi

  jq -n --arg service "$service" --arg image "$image" \
    '{services: {($service): {source: {image: $image}}}}' \
    | railway environment edit --project "$PROJECT" --environment "$ENVIRONMENT" \
        --message "Deploy $name $GITHUB_SHA" --json

  for _ in {1..60}; do
    row=$(latest_deployment "$service")
    current_id=$(jq -r '.id // ""' <<<"$row")
    if [[ -n $current_id && $current_id != "$old_id" ]]; then
      actual_image=$(jq -r '.meta.image // ""' <<<"$row")
      if [[ -n $actual_image && $actual_image != "$image" ]]; then
        echo "$name deployment $current_id reported a different image ($actual_image)" >&2
        return 1
      fi
      status=$(jq -r '.status' <<<"$row")
      case "$status" in
        SUCCESS)
          [[ $actual_image == "$image" ]]
          echo "$name deployment $current_id succeeded ($image)"
          return
          ;;
        QUEUED|INITIALIZING|WAITING|BUILDING|DEPLOYING) ;;
        *) echo "$name deployment $current_id reached $status" >&2; return 1 ;;
      esac
    fi
    sleep 10
  done
  echo "$name did not report a new successful deployment. If its exact digest is already configured, use Railway to redeploy that digest, then retry preparation." >&2
  return 1
}

write_record() {
  local backend_digest=$1 frontend_digest=$2
  jq --null-input \
    --arg source_sha "${GITHUB_SHA}" \
    --arg backend_image "${BACKEND_IMAGE}" \
    --arg backend_digest "$backend_digest" \
    --arg frontend_image "${FRONTEND_IMAGE}" \
    --arg frontend_digest "$frontend_digest" '
      {
        schema: "commerce-architect-promotion/v1",
        source_sha: $source_sha,
        backend: {
          image: $backend_image,
          digest: $backend_digest
        },
        frontend: {
          image: $frontend_image,
          digest: $frontend_digest
        },
        development: {
          environment_id: "ce144653-b03a-4d0f-b306-3b0aabff8dda",
          backend_service_id: "93c267b7-e8cd-49c4-be9b-abe34aaa4373",
          frontend_service_id: "430aa8c4-88a5-4b7f-b433-9c0a3ff6e642",
          deployment_completed: true
        }
      }
    ' >"$record_dir/promotion.json"
}

verify_public_routes() {
  scripts/health-smoke.sh "${DEVELOPMENT_URL}" 200 ok ok
  test "$(curl --silent --show-error --output /dev/null \
    --write-out '%{http_code}' "${DEVELOPMENT_URL}/")" = "200"
  test "$(curl --silent --show-error --output /dev/null \
    --write-out '%{http_code}' \
    "${DEVELOPMENT_URL}/client-side-route")" = "200"
  test "$(curl --silent --show-error --output /dev/null \
    --write-out '%{http_code}' \
    "${DEVELOPMENT_URL}/api/products/")" = "200"
  test "$(curl --silent --show-error --output /dev/null \
    --write-out '%{http_code}' \
    "${DEVELOPMENT_URL}/api/auth/me/")" = "401"
  test "$(curl --silent --show-error --output /dev/null \
    --write-out '%{http_code}' "${DEVELOPMENT_URL}/api/")" = "404"
  test "$(curl --silent --show-error --output /dev/null \
    --write-out '%{http_code}' "${DEVELOPMENT_URL}/admin/")" = "302"
  curl --fail --silent --show-error \
    "${DEVELOPMENT_URL}/static/admin/css/base.css" >/dev/null

  for prefix in api admin static health; do
    headers="/tmp/development-${prefix}-headers"
    status=$(curl --silent --show-error --output /dev/null \
      --dump-header "${headers}" --write-out '%{http_code}' \
      "${DEVELOPMENT_URL}/${prefix}")
    test "${status}" = "308"
    location=$(awk 'tolower($1) == "location:" {
      sub(/\r$/, "", $2); print $2
    }' "${headers}")
    test "${location}" = "/${prefix}/"
    case "${location}" in
      http://*|*railway.internal*|*:8080*|*:8000*)
        echo "Unsafe bare-prefix redirect: ${location}"
        exit 1
        ;;
    esac
  done
}

main() {
  local tags record_digest="" record_ref="${RECORD_IMAGE}:$GITHUB_SHA"
  local backend_ref="${BACKEND_IMAGE}:$GITHUB_SHA" frontend_ref="${FRONTEND_IMAGE}:$GITHUB_SHA"
  local backend_digest frontend_digest candidates record_dir backend_source frontend_source
  local backend_tags frontend_tags
  record_dir=$(mktemp -d)
  trap "rm -rf -- $(printf '%q' "$record_dir")" EXIT

  python3 scripts/ci/changes.py freshness
  tags=$(oras repo tags "$RECORD_IMAGE")
  # A prepared docs descendant can already have deployed even when its tree
  # differs only in documentation. A queued ancestor must never replace it.
  candidates=$(git rev-list --ancestry-path "$GITHUB_SHA..FETCH_HEAD")
  if [[ -n $candidates ]]; then
    backend_tags=$(oras repo tags "$BACKEND_IMAGE")
    frontend_tags=$(oras repo tags "$FRONTEND_IMAGE")
    if grep -Fxf <(printf '%s\n' "$candidates") <<<"$tags"$'\n'"$backend_tags"$'\n'"$frontend_tags"; then
      echo "A newer source commit has published development artifacts. Prepare current develop to reconcile." >&2
      exit 1
    fi
  fi

  backend_digest=$(check_image "$backend_ref" "$backend_ref")
  frontend_digest=$(check_image "$frontend_ref" "$frontend_ref")
  if grep -Fxq "$GITHUB_SHA" <<<"$tags"; then
    record_digest=$(oras resolve "$record_ref")
    [[ $record_digest =~ ^sha256:[0-9a-f]{64}$ ]]
    [[ -n $backend_digest && -n $frontend_digest ]]
    write_record "$backend_digest" "$frontend_digest"
    mkdir "$record_dir/existing"
    oras pull "$RECORD_IMAGE@$record_digest" --output "$record_dir/existing"
    if ! cmp -s "$record_dir/promotion.json" "$record_dir/existing/promotion.json"; then
      echo "Existing promotion record conflicts with validated images for $GITHUB_SHA." >&2
      exit 1
    fi
  fi

  local backend_current frontend_current
  backend_current=$(latest_deployment "$BACKEND_SERVICE")
  frontend_current=$(latest_deployment "$FRONTEND_SERVICE")
  ensure_idle "$backend_current"
  ensure_idle "$frontend_current"
  backend_digest=$(publish_image "$backend_ref" "$backend_ref")
  frontend_digest=$(publish_image "$frontend_ref" "$frontend_ref")
  backend_source="$BACKEND_IMAGE@$backend_digest"
  frontend_source="$FRONTEND_IMAGE@$frontend_digest"
  python3 scripts/ci/changes.py freshness

  echo "Development candidate $GITHUB_SHA: $backend_source / $frontend_source"
  deploy "$BACKEND_SERVICE" "$backend_source" backend
  deploy "$FRONTEND_SERVICE" "$frontend_source" frontend
  verify_public_routes
  latest_deployment "$BACKEND_SERVICE" | jq -e --arg image "$backend_source" \
    '.status == "SUCCESS" and .meta.image == $image' >/dev/null
  latest_deployment "$FRONTEND_SERVICE" | jq -e --arg image "$frontend_source" \
    '.status == "SUCCESS" and .meta.image == $image' >/dev/null

  if [[ -z $record_digest ]]; then
    write_record "$backend_digest" "$frontend_digest"
    # Local writers share the development lock. Fail closed on registry errors.
    tags=$(oras repo tags "$RECORD_IMAGE")
    if grep -Fxq "$GITHUB_SHA" <<<"$tags"; then
      echo "Promotion record appeared during deployment. Inspect before retrying." >&2
      exit 1
    fi
    (
      cd "$record_dir"
      oras push --artifact-type application/vnd.commerce-architect.promotion.v1 \
        "$record_ref" promotion.json:application/vnd.commerce-architect.promotion.v1+json
    )
    record_digest=$(oras resolve "$record_ref")
    [[ $record_digest =~ ^sha256:[0-9a-f]{64}$ ]]
    mkdir "$record_dir/published"
    oras pull "$RECORD_IMAGE@$record_digest" --output "$record_dir/published"
    cmp "$record_dir/promotion.json" "$record_dir/published/promotion.json"
  fi

  {
    printf 'Development verified at `%s`\n\n' "$GITHUB_SHA"
    printf -- '- Backend `%s`\n- Frontend `%s`\n- Record `%s`\n' \
      "$backend_source" "$frontend_source" "$record_digest"
  } | tee -a "$GITHUB_STEP_SUMMARY"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  main
fi
