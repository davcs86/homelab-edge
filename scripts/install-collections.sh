#!/usr/bin/env bash
# Galaxy's server fails now and then; an attempt that fails is retried with the response cache cleared.
set -euo pipefail
for attempt in 1 2 3; do
  if ansible-galaxy collection install -r requirements.yml -p collections --clear-response-cache; then
    exit 0
  fi
  [ "$attempt" = 3 ] || sleep "$((attempt * ${GALAXY_RETRY_SECONDS:-20}))"
done
echo "::error::ansible-galaxy could not install the pinned collections after 3 attempts" >&2
exit 1
