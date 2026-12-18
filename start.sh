#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
docker compose version
docker info >/dev/null
ollama list >/dev/null
gateway=$(docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}')
exec python3 linux/launch.py "$gateway"
