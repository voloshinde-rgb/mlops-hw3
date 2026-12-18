#!/usr/bin/env bash
# Usage: bash experiments/run.sh [host|gpu] [all|baseline|candidate|load] [new-output-directory]
set -euo pipefail
cd "$(dirname "$0")/.."
hardware=${1:-host}
task=${2:-all}
out=${3:-runs/$(date +%Y%m%d-%H%M%S)}
case "$task" in all|baseline|candidate|load) ;; *) exit 2 ;; esac
case "$hardware" in host|gpu) ;; *) exit 2 ;; esac
python3 run.py env
mkdir -p "$(dirname "$out")"
mkdir "$out"
echo "Output: $out"
export MODE=real PORT=${PORT:-18083} VARIANT=baseline
project="nimbuslab$$"
dc() {
  docker compose -p "$project" -f compose.yaml -f experiments/compose.yaml "$@"
}
cleanup() { dc --profile gpu down; }
trap cleanup EXIT
if [[ "$hardware" == gpu ]]; then
  export OLLAMA_URL=http://ollama:11434
  dc --profile gpu up -d --wait ollama
  for model in qwen3:1.7b paraphrase-multilingual:latest; do
    dc --profile gpu exec -T ollama ollama pull "$model"
  done
fi
cases=$(cat data/cases_eval.jsonl)
dc build agent
for variant in baseline candidate; do
  if [[ $task != all && $task != "$variant" && ! ( $task == load && $variant == baseline ) ]]; then
    continue
  fi
  export VARIANT=$variant
  dc up -d --wait --no-build agent
  if [[ $task != load ]]; then
    dc exec -T agent python - "$cases" <experiments/evaluate.py | tee "$out/$variant.jsonl"
  fi
  if [[ $variant == baseline && ( $task == all || $task == load ) ]]; then
    dc exec -T agent python - "$cases" <experiments/load.py | tee "$out/load.jsonl"
  fi
done
if [[ $task == all ]]; then
  python3 experiments/score.py "$out" | tee "$out/summary.json"
fi
