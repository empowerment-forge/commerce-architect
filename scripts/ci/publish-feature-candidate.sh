#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/images.sh"

verify_local_pair() {
  [[ $IMAGE_SHA =~ ^[0-9a-f]{40}$ ]]
  [[ $BACKEND_ID =~ ^sha256:[0-9a-f]{64}$ && $FRONTEND_ID =~ ^sha256:[0-9a-f]{64}$ ]]
  if [[ $(docker image inspect --format '{{.Id}}' "$BACKEND_IMAGE:$IMAGE_SHA") != "$BACKEND_ID" ||
        $(docker image inspect --format '{{.Id}}' "$FRONTEND_IMAGE:$IMAGE_SHA") != "$FRONTEND_ID" ]]; then
    echo "Loaded image IDs differ from the validated pair." >&2
    return 1
  fi
}

publish_candidate_pair() {
  local backend="$BACKEND_IMAGE:$IMAGE_SHA" frontend="$FRONTEND_IMAGE:$IMAGE_SHA"
  local backend_tag="$BACKEND_IMAGE:feature-candidate-$IMAGE_SHA"
  local frontend_tag="$FRONTEND_IMAGE:feature-candidate-$IMAGE_SHA"
  local backend_digest frontend_digest verified_backend verified_frontend

  # Check both for conflicts before attempting either write.
  check_image "$backend" "$backend_tag" >/dev/null
  check_image "$frontend" "$frontend_tag" >/dev/null
  backend_digest=$(publish_image "$backend" "$backend_tag")
  frontend_digest=$(publish_image "$frontend" "$frontend_tag")

  verified_backend=$(check_image "$backend" "$backend_tag")
  verified_frontend=$(check_image "$frontend" "$frontend_tag")
  [[ -n $backend_digest && -n $frontend_digest &&
     $backend_digest == "$verified_backend" && $frontend_digest == "$verified_frontend" ]]

  if [[ -n ${FEATURE_CANDIDATE_RECEIPT:-} ]]; then
    jq -n --arg sha "$IMAGE_SHA" --arg run "$GITHUB_RUN_ID" --arg attempt "$GITHUB_RUN_ATTEMPT" \
      --arg backend "$BACKEND_IMAGE@$backend_digest" --arg backend_id "$BACKEND_ID" \
      --arg frontend "$FRONTEND_IMAGE@$frontend_digest" --arg frontend_id "$FRONTEND_ID" \
      '{
        schema: "commerce-architect-feature-candidate/v1",
        source_sha: $sha, run_id: ($run | tonumber), run_attempt: ($attempt | tonumber),
        backend: {image: $backend, config_digest: $backend_id},
        frontend: {image: $frontend, config_digest: $frontend_id}
      }' > "$FEATURE_CANDIDATE_RECEIPT"
  fi

  {
    printf '## Feature candidate ready for manual Railway sandbox installation\n\n'
    printf 'Feature commit `%s`\n\n' "$IMAGE_SHA"
    printf '| Service | Digest-pinned image |\n| --- | --- |\n'
    printf '| Backend | `%s@%s` |\n' "$BACKEND_IMAGE" "$backend_digest"
    printf '| Frontend | `%s@%s` |\n' "$FRONTEND_IMAGE" "$frontend_digest"
  } >> "$GITHUB_STEP_SUMMARY"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  verify_local_pair
  case $1 in
    verify-local) ;;
    publish) publish_candidate_pair ;;
    *) exit 2 ;;
  esac
fi
