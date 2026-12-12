#!/usr/bin/env bash
# The running lab's network must carry traffic between lab containers and nothing past the host.
set -euo pipefail

project=${1:?project}
network=$(docker network ls --quiet \
  --filter "label=com.docker.compose.project=$project" \
  --filter "label=com.docker.compose.network=default")
[ "$(docker network inspect --format '{{.Internal}}' "$network")" = true ]

hub=$(docker ps --quiet \
  --filter "label=com.docker.compose.project=$project" \
  --filter "label=com.docker.compose.service=hub")
image=$(docker inspect --format '{{.Config.Image}}' "$hub")
dial='timeout 5 bash -c "</dev/tcp/$0/$1"'

# Control: the same check from the default bridge reaches the internet,
# so a failure below is the network refusing, not a broken check.
docker run --rm --entrypoint bash "$image" -c "$dial" 1.1.1.1 443

if docker run --rm --network "$network" --entrypoint bash "$image" -c "$dial" 1.1.1.1 443; then
  echo "a container on the lab network reached 1.1.1.1:443" >&2
  exit 1
fi
