#!/usr/bin/env bash
# The local image passed to publish has already passed the workflow gates.
set -euo pipefail
shopt -s inherit_errexit

image_digest() {
  local ref=$1 inspection
  # The existing image packages are authoritative for commit-tag presence.
  local tags
  tags=$(oras repo tags "${ref%:*}") || return 1
  if ! grep -Fxq "${ref##*:}" <<<"$tags"; then
    return 0
  fi
  inspection=$(docker buildx imagetools inspect "$ref" --format '{{.Manifest.Digest}}') || return 1
  [[ $inspection =~ ^sha256:[0-9a-f]{64}$ ]] || return 1
  printf '%s\n' "$inspection"
}

select_image() {
  local ref=$1 digest
  digest=$(image_digest "$ref")
  if [[ -n $digest ]]; then
    docker pull "${ref%:*}@$digest"
    docker tag "${ref%:*}@$digest" "$ref"
    echo "Validating previously published $ref at $digest"
  fi
}

check_image() {
  local local_ref=$1 target=$2 digest
  digest=$(image_digest "$target")
  if [[ -n $digest ]]; then
    local local_id remote_id
    docker pull "${target%:*}@$digest" >&2
    local_id=$(docker image inspect --format '{{.Id}}' "$local_ref")
    remote_id=$(docker image inspect --format '{{.Id}}' "${target%:*}@$digest")
    if [[ $local_id != "$remote_id" ]]; then
      echo "Immutable publication conflict at $target. Registry image differs from the validated image." >&2
      return 1
    fi
  fi
  printf '%s' "$digest"
}

publish_image() {
  local local_ref=$1 target=$2 digest
  digest=$(check_image "$local_ref" "$target")
  if [[ -z $digest ]]; then
    docker tag "$local_ref" "$target"
    docker push "$target" >&2
    digest=$(check_image "$local_ref" "$target")
    [[ -n $digest ]]
  fi
  printf '%s\n' "$digest"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  case $1 in
    select) select_image "$2" ;;
    publish) publish_image "$2" "$3" ;;
    *) exit 2 ;;
  esac
fi
