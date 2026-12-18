#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 run.py env
compose_gpu() {
    docker compose -p nimbus --profile gpu "$@"
}
export MODE=real PORT=8000 OLLAMA_URL=http://ollama:11434
if [[ ${1:-} == stop ]]; then
    compose_gpu down
    exit
fi
compose_gpu config -q
python3 -m unittest discover -s linux
docker info >/dev/null
python3 run.py test 2>&1 | tee reports/local-tests.txt
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv | tee reports/local-device.txt
compose_gpu up -d --wait ollama
for key in model embed; do
    name=$(python3 -c 'import json,sys; print(json.load(open("config.json"))[sys.argv[1]])' "$key")
    compose_gpu exec -T ollama ollama show "$name" >/dev/null 2>&1 ||
        compose_gpu exec -T ollama ollama pull "$name"
done
compose_gpu up -d --build --wait
python3 run.py demo
cp demo.json reports/local-demo.json
compose_gpu exec -T ollama ollama ps | tee reports/local-ps.txt
python3 linux/results.py
python3 linux/package.py
