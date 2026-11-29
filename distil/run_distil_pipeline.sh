#!/usr/bin/env bash
# Reproducible Distil Labs Pipeline (Iter 0 -> Iter 1 -> Adapter Download -> ai2 MLX Q4/Q8 Merge)
#
# Usage:
#   ./distil/run_distil_pipeline.sh sync
#   ./distil/run_distil_pipeline.sh balance
#   ./distil/run_distil_pipeline.sh status
#   ./distil/run_distil_pipeline.sh poll-live
#   ./distil/run_distil_pipeline.sh iter0
#   ./distil/run_distil_pipeline.sh iter1 <seed_dataset_id> [iter1_synth_dataset_id]
#   ./distil/run_distil_pipeline.sh download-and-merge <slm_id> <run_name> [base_model_override]
#
# Safety invariants:
# - Runs Distil CLI strictly on `mbp:~/bip_distil_cli` (never touches `~/bip_eval_mbp`).
# - Runs PEFT merge + MLX Q4/Q8 convert strictly on `ai2:~/bip_distil_work` (never touches `ai3`).
# - Enforces hard budget cap: spent <= $120.00 (remaining balance >= $80.00 out of $200.00).
# - Never prints or echoes API keys or Distil tokens.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIP_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

MBP_HOST="${MBP_HOST:-mbp}"
AI2_HOST="${AI2_HOST:-ai2}"
MBP_DIR="${MBP_DIR:-~/bip_distil_cli}"
AI2_DIR="${AI2_DIR:-~/bip_distil_work}"
MIN_BALANCE_USD="${MIN_BALANCE_USD:-80.0}"
REMOTE_PATH='export PATH="/opt/homebrew/bin:$HOME/.local/bin:$PATH"'

validate_safe_arg() {
  local val="$1"
  local label="$2"
  if [[ -z "${val}" || "${val}" == -* || "${val}" == *".."* || ! "${val}" =~ ^[A-Za-z0-9._/-]+$ ]]; then
    echo "ERROR: Invalid ${label} '${val}': must match ^[A-Za-z0-9._/-]+$ without leading '-' or '..'" >&2
    exit 2
  fi
}

validate_safe_arg "${MBP_HOST}" "MBP_HOST"
validate_safe_arg "${AI2_HOST}" "AI2_HOST"
if [[ "${MBP_DIR}" == *".."* || ! "${MBP_DIR}" =~ ^~?[A-Za-z0-9._/-]+$ ]]; then
  echo "ERROR: Invalid MBP_DIR '${MBP_DIR}'" >&2
  exit 2
fi
if [[ "${AI2_DIR}" == *".."* || ! "${AI2_DIR}" =~ ^~?[A-Za-z0-9._/-]+$ ]]; then
  echo "ERROR: Invalid AI2_DIR '${AI2_DIR}'" >&2
  exit 2
fi

mbp_exec() {
  ssh -o ConnectTimeout=10 -o BatchMode=yes "${MBP_HOST}" "${REMOTE_PATH}; $*"
}

ai2_exec() {
  ssh -o ConnectTimeout=10 -o BatchMode=yes "${AI2_HOST}" "${REMOTE_PATH}; $*"
}

check_budget() {
  local extra_est_usd="${1:-0}"
  local bal_json
  bal_json="$(mbp_exec "distil billing balance --output json")"
  python3 - "$bal_json" "$MIN_BALANCE_USD" "$extra_est_usd" <<'PY'
import json, sys
bal = json.loads(sys.argv[1])
min_bal = float(sys.argv[2])
est = float(sys.argv[3])
cur = float(bal.get("balance", {}).get("usd", bal.get("balance_cents", 0) / 100.0))
projected = cur - est
print(f"[budget] current=${cur:.2f} estimated_cost=${est:.2f} projected_remaining=${projected:.2f} floor=${min_bal:.2f}")
if projected < min_bal:
    print(f"[budget] ABORT: projected remaining balance ${projected:.2f} < floor ${min_bal:.2f}", file=sys.stderr)
    sys.exit(2)
PY
}

cmd_sync() {
  echo "[sync] Validating dataset locally..."
  (cd "${BIP_ROOT}" && uv run --no-project --with pyyaml python3 distil/validate_dataset.py)
  echo "[sync] Syncing distil/ and budget watchdog to ${MBP_HOST}:${MBP_DIR}/"
  mbp_exec "mkdir -p ${MBP_DIR}/distil"
  rsync -avz --exclude='__pycache__' "${BIP_ROOT}/distil/" "${MBP_HOST}:${MBP_DIR}/distil/"
  rsync -avz "${BIP_ROOT}/scripts/distil_budget_watchdog.py" "${MBP_HOST}:${MBP_DIR}/"
  echo "[sync] Syncing merge script + schema to ${AI2_HOST}:${AI2_DIR}/"
  ai2_exec "mkdir -p ${AI2_DIR}/core ${AI2_DIR}/distil"
  rsync -avz "${BIP_ROOT}/core/tools_schema.py" "${AI2_HOST}:${AI2_DIR}/core/"
  rsync -avz "${BIP_ROOT}/distil/merge_and_convert_mlx.py" "${AI2_HOST}:${AI2_DIR}/distil/"
}

cmd_balance() {
  check_budget 0
}

cmd_iter0() {
  cmd_sync
  check_budget 5.0

  echo "[iter0] Uploading Bip seed dataset (seeds.jsonl + test.jsonl + job_description.json + config-smoke-128.yaml)..."
  local ds_json ds_id
  ds_json="$(mbp_exec "distil dataset create --output json \
    --train ${MBP_DIR}/distil/seeds.jsonl \
    --test ${MBP_DIR}/distil/test.jsonl \
    --config ${MBP_DIR}/distil/config-smoke-128.yaml \
    --job-description ${MBP_DIR}/distil/job_description.json")"
  ds_id="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' <<<"$ds_json")"
  validate_safe_arg "${ds_id}" "seed_dataset_id"
  local q_ds
  printf -v q_ds '%q' "${ds_id}"
  echo "[iter0] seed_dataset_id=${ds_id}"

  echo "[iter0] Dry-run cost check: teacher-evaluation"
  local te_dry te_est
  te_dry="$(mbp_exec "distil teacher-evaluation create-from-dataset --dry-run --output json ${q_ds}")"
  te_est="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["price"]["usd"])' <<<"$te_dry")"
  check_budget "$te_est"

  echo "[iter0] Launching teacher-evaluation..."
  local te_json te_id
  te_json="$(mbp_exec "distil teacher-evaluation create-from-dataset --output json ${q_ds}")"
  te_id="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' <<<"$te_json")"
  echo "[iter0] teacher_eval_id=${te_id}"

  echo "[iter0] Dry-run cost check: smoke-128 synthetic data generation"
  local sg_dry sg_est
  sg_dry="$(mbp_exec "distil dataset generate-synthetic-data-train --dry-run --output json --config ${MBP_DIR}/distil/config-smoke-128.yaml ${q_ds}")"
  sg_est="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["price"]["usd"])' <<<"$sg_dry")"
  check_budget "$sg_est"

  echo "[iter0] Launching smoke-128 synthetic data generation..."
  local sg_json sg_id
  sg_json="$(mbp_exec "distil dataset generate-synthetic-data-train --output json --config ${MBP_DIR}/distil/config-smoke-128.yaml ${q_ds}")"
  sg_id="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' <<<"$sg_json")"
  echo "[iter0] smoke_synth_dataset_id=${sg_id}"
  echo "[iter0] Next: once ${sg_id} reaches JOB_SUCCESS, train smoke SLM with:"
  echo "  ssh ${MBP_HOST} '${REMOTE_PATH}; distil slm create-from-dataset --output json --config ${MBP_DIR}/distil/config-smoke-128.yaml ${sg_id}'"
}

cmd_iter1() {
  local seed_ds_id="${1:?Usage: iter1 <seed_dataset_id> [iter1_synth_dataset_id]}"
  local synth_ds_id="${2:-}"
  validate_safe_arg "${seed_ds_id}" "seed_dataset_id"
  local q_seed
  printf -v q_seed '%q' "${seed_ds_id}"

  if [[ -z "${synth_ds_id}" ]]; then
    echo "[iter1] Dry-run cost check: 1500-row synthetic data generation"
    local sg_dry sg_est
    sg_dry="$(mbp_exec "distil dataset generate-synthetic-data-train --dry-run --output json --config ${MBP_DIR}/distil/config-qwen35-2b.yaml ${q_seed}")"
    sg_est="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["price"]["usd"])' <<<"$sg_dry")"
    check_budget "$sg_est"

    echo "[iter1] Launching 1500-row synthetic data generation (shared by Qwen3.5-2B & Qwen3-1.7B)..."
    local sg_json
    sg_json="$(mbp_exec "distil dataset generate-synthetic-data-train --output json --config ${MBP_DIR}/distil/config-qwen35-2b.yaml ${q_seed}")"
    synth_ds_id="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' <<<"$sg_json")"
    echo "[iter1] iter1_synth_dataset_id=${synth_ds_id}"
    echo "[iter1] Wait for ${synth_ds_id} to reach JOB_SUCCESS, then re-run: $0 iter1 ${seed_ds_id} ${synth_ds_id}"
    return 0
  fi

  validate_safe_arg "${synth_ds_id}" "iter1_synth_dataset_id"
  local q_synth
  printf -v q_synth '%q' "${synth_ds_id}"

  for cfg in config-qwen35-2b.yaml config-qwen3-1.7b.yaml; do
    echo "[iter1] Dry-run cost check: SLM ${cfg} on ${synth_ds_id}"
    local slm_dry slm_est slm_json slm_id
    slm_dry="$(mbp_exec "distil slm create-from-dataset --dry-run --output json --config ${MBP_DIR}/distil/${cfg} ${q_synth}")"
    slm_est="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["price"]["usd"])' <<<"$slm_dry")"
    check_budget "$slm_est"

    echo "[iter1] Launching SLM training (${cfg})..."
    slm_json="$(mbp_exec "distil slm create-from-dataset --output json --config ${MBP_DIR}/distil/${cfg} ${q_synth}")"
    slm_id="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' <<<"$slm_json")"
    echo "[iter1] launched ${cfg} -> slm_id=${slm_id}"
  done
}

cmd_status() {
  echo "=== Distil Billing Balance ==="
  mbp_exec "distil billing balance --output json"
  echo "=== Teacher Evaluations ==="
  mbp_exec "distil teacher-evaluation list --output json"
  echo "=== Datasets ==="
  mbp_exec "distil dataset list --output json"
  echo "=== SLMs ==="
  mbp_exec "distil slm list --output json"
}

cmd_poll_live() {
  local smoke_slm="${1:-8c029208-aa1b-4c65-af3d-163dc2e1a704}"
  local iter1_synth="${2:-0120a152-cf09-4b15-bbb5-27373f92f146}"
  validate_safe_arg "${smoke_slm}" "smoke_slm"
  validate_safe_arg "${iter1_synth}" "iter1_synth"
  local q_smoke q_iter1
  printf -v q_smoke '%q' "${smoke_slm}"
  printf -v q_iter1 '%q' "${iter1_synth}"
  echo "=== Billing Balance ==="
  check_budget 0
  echo "=== Smoke-128 SLM (${smoke_slm}) ==="
  mbp_exec "distil slm status --output json ${q_smoke}"
  mbp_exec "distil slm metrics --output json ${q_smoke} 2>/dev/null || true"
  echo "=== Iter 1 1500-row Synthgen (${iter1_synth}) ==="
  mbp_exec "distil dataset status --output json ${q_iter1}"
  mbp_exec "distil dataset logs ${q_iter1} 2>&1 | tail -n 8 || true"
}

cmd_download_and_merge() {
  local slm_id="${1:?Usage: download-and-merge <slm_id> <run_name> [base_model_override]}"
  local run_name="${2:?Usage: download-and-merge <slm_id> <run_name> [base_model_override]}"
  local base_override="${3:-}"

  validate_safe_arg "${slm_id}" "slm_id"
  validate_safe_arg "${run_name}" "run_name"
  local q_slm q_run q_base
  printf -v q_slm '%q' "${slm_id}"
  printf -v q_run '%q' "${run_name}"

  echo "[download] Downloading SLM ${slm_id} on ${MBP_HOST}..."
  mbp_exec "mkdir -p ${MBP_DIR}/downloads/${q_run} && distil slm download --destination ${MBP_DIR}/downloads/${q_run} ${q_slm}"

  echo "[transfer] Streaming tarball from ${MBP_HOST} -> ${AI2_HOST}:${AI2_DIR}/adapters/${run_name}/"
  ai2_exec "mkdir -p ${AI2_DIR}/adapters/${q_run}"
  ssh -o ConnectTimeout=10 -o BatchMode=yes "${MBP_HOST}" "cat ${MBP_DIR}/downloads/${q_run}/model.tar" \
    | ssh -o ConnectTimeout=10 -o BatchMode=yes "${AI2_HOST}" "tar -xf - -C ${AI2_DIR}/adapters/${q_run}/"

  echo "[merge] Running AutoModelForImageTextToText/CausalLM PEFT merge + MLX Q4/Q8 convert + verify on ${AI2_HOST}..."
  local extra_args=""
  if [[ -n "${base_override}" ]]; then
    validate_safe_arg "${base_override}" "base_model_override"
    printf -v q_base '%q' "${base_override}"
    extra_args="--base-model ${q_base}"
  fi
  ai2_exec "cd ${AI2_DIR} && .venv/bin/python distil/merge_and_convert_mlx.py \
    --model-dir ${AI2_DIR}/adapters/${q_run} \
    --out-dir ${AI2_DIR}/exports/${q_run} \
    --bits 4 8 --group-size 64 --verify ${extra_args}"
}

case "${1:-help}" in
  sync) shift; cmd_sync "$@" ;;
  balance) shift; cmd_balance "$@" ;;
  iter0) shift; cmd_iter0 "$@" ;;
  iter1) shift; cmd_iter1 "$@" ;;
  status) shift; cmd_status "$@" ;;
  poll-live) shift; cmd_poll_live "$@" ;;
  download-and-merge) shift; cmd_download_and_merge "$@" ;;
  *)
    sed -n '2,18p' "$0"
    ;;
esac
