#!/usr/bin/env bash
# Download, verify and install every runtime file that is not in git: the third-party models (release
# runtime-2026-11-29), the distilled Bip models and the voice pack (release models-iter5) and, with --app, the
# prebuilt Bip.app + BipOverlay. Idempotent: an asset whose installed sha256 stamp matches is skipped. Every
# download is checked against the release's SHA256SUMS asset before anything is extracted.
# Docs: docs/INSTALL.md.
set -euo pipefail

REPO="${BIP_GH_REPO:-B0yko/bip}"
RUNTIME_TAG="${BIP_RUNTIME_TAG:-runtime-2026-11-29}"
MODELS_TAG="${BIP_MODELS_TAG:-models-iter5}"
RUNTIME_SUMS="SHA256SUMS-runtime.txt"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
HF_CACHE_DIR="${HF_HUB_CACHE:-${HF_HOME:-${HOME}/.cache/huggingface}/hub}"
STAMP_DIR="${ROOT}/models/.bip-assets"
DL_ROOT="${ROOT}/models/.downloads"

WANT_APP=0
MINIMAL=0
KEEP=0
SMOKE=0
ADAPTERS=0
FROM_DIR="${BIP_ASSETS_DIR:-}"

usage() {
  cat <<'USAGE'
Usage: scripts/fetch_release_assets.sh [--app] [--minimal] [--from DIR] [--keep-downloads] [--smoke] [--adapters]

  --app             also install the prebuilt app: dist/Bip.app (stamped with this clone's path, re-signed ad hoc)
                    and overlay/.build/release/BipOverlay
  --minimal         only what the shipped path needs: Distil 2B Q8, Whisper + processor, wake word (KWS),
                    voice pack, Phonon TTS; no chat model, no extra quantizations
  --from DIR        offline: take the assets (and their SHA256SUMS files) from DIR instead of GitHub
  --keep-downloads  keep the downloaded archives in models/.downloads/ after extraction
  --adapters        also fetch the LoRA adapters of models-iter5 into models/adapters/ (training artifacts, not
                    loaded at runtime; fuse with distil/merge_and_convert_mlx.py)
  --smoke           after installing, load every installed model with .venv/bin/python (run `make setup` first)

Needs `gh` (authenticated) or GITHUB_TOKEN + curl + python3. Env: BIP_GH_REPO, BIP_RUNTIME_TAG, BIP_MODELS_TAG,
BIP_ASSETS_DIR (same as --from), HF_HUB_CACHE.
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --app) WANT_APP=1; shift ;;
    --minimal) MINIMAL=1; shift ;;
    --keep-downloads) KEEP=1; shift ;;
    --smoke) SMOKE=1; shift ;;
    --adapters) ADAPTERS=1; shift ;;
    --from) FROM_DIR="${2:?--from needs a directory}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

log() { printf '[fetch] %s\n' "$*"; }
warn() { printf '[fetch] WARNING: %s\n' "$*" >&2; }
die() { printf '[fetch] ERROR: %s\n' "$*" >&2; exit 1; }

[[ "$(uname -s)" == "Darwin" && "$(uname -m)" == "arm64" ]] || warn "Bip runs on Apple Silicon macOS only (this is $(uname -s) $(uname -m))"
command -v shasum >/dev/null || die "shasum not found"

TRANSPORT=""
if [[ -n "${FROM_DIR}" ]]; then
  [[ -d "${FROM_DIR}" ]] || die "--from ${FROM_DIR}: not a directory"
  FROM_DIR="$(cd "${FROM_DIR}" && pwd)"
  TRANSPORT="local"
elif command -v gh >/dev/null && gh auth status >/dev/null 2>&1; then
  TRANSPORT="gh"
elif [[ -n "${GITHUB_TOKEN:-}" ]] && command -v curl >/dev/null && command -v python3 >/dev/null; then
  TRANSPORT="curl"
else
  die "need an authenticated gh (gh auth login), or GITHUB_TOKEN with curl and python3, or --from DIR"
fi
log "repo ${REPO}, transport ${TRANSPORT}, root ${ROOT}"

free_gb="$(df -g "${ROOT}" | awk 'NR==2 {print $4}')"
need_gb=$(( MINIMAL == 1 ? 8 : 14 ))
if [[ -n "${free_gb}" && "${free_gb}" -lt "${need_gb}" ]]; then
  warn "only ${free_gb} GB free on the repo volume; a $([[ ${MINIMAL} -eq 1 ]] && echo minimal || echo full) install needs about ${need_gb} GB while archives are unpacked"
fi

mkdir -p "${STAMP_DIR}" "${DL_ROOT}"

# --- transport -------------------------------------------------------------------------------------------------

# list_assets TAG -> asset names, one per line (empty if the release does not exist)
list_assets() {
  local tag="$1"
  case "${TRANSPORT}" in
    local) (cd "${FROM_DIR}" && ls -1) ;;
    gh) gh release view "${tag}" -R "${REPO}" --json assets -q '.assets[].name' 2>/dev/null || true ;;
    curl)
      curl -fsSL -H "Authorization: Bearer ${GITHUB_TOKEN}" -H "Accept: application/vnd.github+json" \
        "https://api.github.com/repos/${REPO}/releases/tags/${tag}" 2>/dev/null \
        | python3 -I -c 'import json,sys; [print(a["name"]) for a in json.load(sys.stdin).get("assets", [])]' \
        2>/dev/null || true ;;
  esac
}

# fetch TAG NAME DIR -> DIR/NAME
fetch() {
  local tag="$1" name="$2" dir="$3"
  mkdir -p "${dir}"
  case "${TRANSPORT}" in
    local) { cp -c "${FROM_DIR}/${name}" "${dir}/${name}.partial" 2>/dev/null || cp "${FROM_DIR}/${name}" "${dir}/${name}.partial"; } && mv "${dir}/${name}.partial" "${dir}/${name}" ;;
    gh) gh release download "${tag}" -R "${REPO}" -p "${name}" -D "${dir}" --clobber ;;
    curl)
      local id
      id="$(curl -fsSL -H "Authorization: Bearer ${GITHUB_TOKEN}" -H "Accept: application/vnd.github+json" \
        "https://api.github.com/repos/${REPO}/releases/tags/${tag}" \
        | python3 -I -c 'import json,sys; n=sys.argv[1]; print(next(a["id"] for a in json.load(sys.stdin)["assets"] if a["name"]==n))' "${name}")"
      curl -fL --retry 3 -o "${dir}/${name}.partial" -H "Authorization: Bearer ${GITHUB_TOKEN}" \
        -H "Accept: application/octet-stream" "https://api.github.com/repos/${REPO}/releases/assets/${id}"
      mv "${dir}/${name}.partial" "${dir}/${name}" ;;
  esac
}

sha_of() { shasum -a 256 "$1" | awk '{print $1}'; }

# expected_sha SUMSFILE NAME -> sha256 or empty
expected_sha() { awk -v n="$2" '{f=$2; sub(/^\*/, "", f); sub(/^.*\//, "", f); if (f == n) {print $1; exit}}' "$1"; }

# get_verified TAG NAME SUMSFILE DIR: download unless DIR/NAME already has the expected sha; die on a mismatch
get_verified() {
  local tag="$1" name="$2" sums="$3" dir="$4" want have
  want="$(expected_sha "${sums}" "${name}")"
  [[ -n "${want}" ]] || die "${name} is not listed in $(basename "${sums}") of ${tag}"
  if [[ -f "${dir}/${name}" ]] && [[ "$(sha_of "${dir}/${name}")" == "${want}" ]]; then
    log "  ${name}: cached download verified"
    return 0
  fi
  log "  downloading ${name}"
  fetch "${tag}" "${name}" "${dir}"
  have="$(sha_of "${dir}/${name}")"
  if [[ "${have}" != "${want}" ]]; then
    rm -f "${dir}/${name}"
    die "sha256 mismatch for ${name}: expected ${want}, got ${have} (download removed; re-run to retry)"
  fi
  log "  ${name}: sha256 ok"
}

# --- install ---------------------------------------------------------------------------------------------------

declare -a TABLE=()
MISSING=0
row() { TABLE+=("$1|$2|$3|$4"); }   # component | path | size | status

rel() { local p="$1"; p="${p#"${ROOT}/"}"; echo "${p/#${HOME}/~}"; }
size_of() { if [[ -e "$1" ]]; then du -sh "$1" 2>/dev/null | awk '{print $1}'; else echo "-"; fi; }

# tar_listing ARCHIVE... -> member names of the (possibly split) tar
tar_listing() { cat "$@" | tar -tf - ; }

# Refuse absolute paths and parent references inside an archive.
check_members() {
  if grep -E -q '(^/|(^|/)\.\.(/|$))' <<<"$1"; then die "unsafe path inside archive: $(grep -E '(^/|(^|/)\.\.(/|$))' <<<"$1" | head -1)"; fi
}

# install_tar TAG BASE SUMSFILE DEST COMPONENT PART... : verify the parts and the rejoined tar (when listed), extract
# into DEST. DEST "auto": repo-relative archives (models/..., assets/...) go to the repo root, bare distil_*,
# voices/ or chat/ dirs under models/. The stamp (sha, dest, top-level paths) makes a re-run skip the asset.
install_tar() {
  local tag="$1" base="$2" sums="$3" dest="$4" comp="$5"; shift 5
  local -a parts=("$@") files=()
  local dir="${DL_ROOT}/${tag}" stamp="${STAMP_DIR}/${base}.sha256" want_all members tops first t ok p sdest
  want_all="$(expected_sha "${sums}" "${base}")"
  [[ -n "${want_all}" ]] || want_all="$(for p in "${parts[@]}"; do expected_sha "${sums}" "${p}"; done | paste -sd+ -)"
  if [[ -f "${stamp}" ]] && [[ "$(sed -n 1p "${stamp}")" == "${want_all}" ]]; then
    sdest="$(sed -n 2p "${stamp}")"
    ok=1
    while IFS= read -r t; do [[ -n "${t}" && -e "${sdest}/${t}" ]] || ok=0; done < <(tail -n +3 "${stamp}")
    if [[ "${ok}" -eq 1 ]]; then
      t="$(tail -n +3 "${stamp}" | grep -v -x -E 'CACHEDIR.TAG|blobs' | head -1)"
      log "${comp}: already installed (${sdest}/${t}), skipping"
      row "${comp}" "$(rel "${sdest}/${t}")" "$(size_of "${sdest}/${t}")" "ok (already installed)"
      return 0
    fi
  fi
  log "${comp}: ${base}"
  for p in "${parts[@]}"; do get_verified "${tag}" "${p}" "${sums}" "${dir}"; files+=("${dir}/${p}"); done
  if [[ "${#files[@]}" -gt 1 ]] && [[ -n "$(expected_sha "${sums}" "${base}")" ]]; then
    [[ "$(cat "${files[@]}" | shasum -a 256 | awk '{print $1}')" == "${want_all}" ]] || die "rejoined ${base} sha256 mismatch"
    log "  rejoined ${base}: sha256 ok"
  fi
  members="$(tar_listing "${files[@]}")"
  check_members "${members}"
  if [[ "${dest}" == "auto" ]]; then
    first="$(grep -v -E '^\.?/?$' <<<"${members}" | head -1)"; first="${first#./}"
    case "${first}" in
      models/*|assets/*) dest="${ROOT}" ;;
      distil_*|voices/*|chat/*) dest="${ROOT}/models" ;;
      *) warn "${base}: unexpected layout (first entry '${first}'); extracting under models/"; dest="${ROOT}/models" ;;
    esac
  fi
  # shellcheck disable=SC2001
  tops="$(sed 's#^\./##' <<<"${members}" | awk -F/ '{ if ($1 == "models" || $1 == "assets") print $1 "/" $2; else print $1 }' | awk 'NF' | sort -u)"
  mkdir -p "${dest}"
  cat "${files[@]}" | tar -xf - -C "${dest}"
  { echo "${want_all}"; echo "${dest}"; echo "${tops}"; } > "${stamp}"
  [[ "${KEEP}" -eq 1 ]] || rm -f "${files[@]}"
  while IFS= read -r t; do
    [[ -n "${t}" && "${t}" != "CACHEDIR.TAG" && "${t}" != "blobs" ]] || continue
    row "${comp}" "$(rel "${dest}/${t}")" "$(size_of "${dest}/${t}")" "installed"
  done <<<"${tops}"
}

# assets_for LISTING BASE -> the asset itself, or its split parts (BASE.part-*), sorted
assets_for() {
  local listing="$1" base="$2"
  if grep -Fxq "${base}" <<<"${listing}"; then echo "${base}"; return; fi
  # shellcheck disable=SC2016  # the sed expression is meant literally
  grep -E "^$(printf '%s' "${base}" | sed 's/[.[\*^$()+?{|]/\\&/g')\.part-?[a-z0-9]+$" <<<"${listing}" | sort || true
}

install_named() {   # TAG LISTING SUMS BASE DEST COMPONENT REQUIRED
  local tag="$1" listing="$2" sums="$3" base="$4" dest="$5" comp="$6" required="$7" parts
  parts="$(assets_for "${listing}" "${base}")"
  if [[ -z "${parts}" ]]; then
    row "${comp}" "-" "-" "MISSING (${base} not in ${tag})"
    [[ "${required}" -eq 1 ]] && MISSING=$((MISSING + 1))
    return 0
  fi
  # shellcheck disable=SC2086
  install_tar "${tag}" "${base}" "${sums}" "${dest}" "${comp}" ${parts}
}

# --- release 1: runtime (third-party models + app) -------------------------------------------------------------

sums_file() {  # TAG SUMSNAME -> local path of the verified-by-name SUMS file, or empty
  local tag="$1" name="$2" dir="${DL_ROOT}/$1"
  mkdir -p "${dir}"
  if fetch "${tag}" "${name}" "${dir}" >/dev/null 2>&1 && [[ -s "${dir}/${name}" ]]; then echo "${dir}/${name}"; fi
}

log "release ${RUNTIME_TAG}"
RT_LIST="$(list_assets "${RUNTIME_TAG}")"
[[ -n "${RT_LIST}" ]] || die "release ${RUNTIME_TAG} not found on ${REPO} (or no access)"
RT_SUMS="$(sums_file "${RUNTIME_TAG}" "${RUNTIME_SUMS}")"
[[ -n "${RT_SUMS}" ]] || die "${RUNTIME_SUMS} missing in ${RUNTIME_TAG}"

install_named "${RUNTIME_TAG}" "${RT_LIST}" "${RT_SUMS}" bip-model-whisper-large-v3-turbo.tar "${ROOT}" "Whisper large-v3-turbo (MLX)" 1
install_named "${RUNTIME_TAG}" "${RT_LIST}" "${RT_SUMS}" bip-model-whisper-large-v3-turbo-processor.tar.gz "${ROOT}" "Whisper processor" 1
install_named "${RUNTIME_TAG}" "${RT_LIST}" "${RT_SUMS}" bip-model-sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20.tar.gz "${ROOT}" "Wake word KWS (sherpa-onnx)" 1
install_named "${RUNTIME_TAG}" "${RT_LIST}" "${RT_SUMS}" bip-model-phonon-hf-cache.tar "${HF_CACHE_DIR}" "Phonon TTS (HF cache)" 1
if [[ "${MINIMAL}" -eq 0 ]]; then
  install_named "${RUNTIME_TAG}" "${RT_LIST}" "${RT_SUMS}" bip-model-chat-qwen3-4b-4bit.tar "${ROOT}" "Chat model Qwen3-4B 4bit" 1
else
  row "Chat model Qwen3-4B 4bit" "-" "-" "skipped (--minimal)"
fi

if [[ "${WANT_APP}" -eq 1 ]]; then
  app_dir="${DL_ROOT}/${RUNTIME_TAG}"
  get_verified "${RUNTIME_TAG}" Bip-macOS-arm64.zip "${RT_SUMS}" "${app_dir}"
  get_verified "${RUNTIME_TAG}" BipOverlay-macOS-arm64.zip "${RT_SUMS}" "${app_dir}"
  rm -rf "${ROOT}/dist/Bip.app"
  mkdir -p "${ROOT}/dist" "${ROOT}/overlay/.build/release"
  ditto -x -k "${app_dir}/Bip-macOS-arm64.zip" "${ROOT}/dist"
  ditto -x -k "${app_dir}/BipOverlay-macOS-arm64.zip" "${ROOT}/overlay/.build/release"
  chmod 0755 "${ROOT}/overlay/.build/release/BipOverlay" "${ROOT}/dist/Bip.app/Contents/MacOS/BipNative"
  xattr -dr com.apple.quarantine "${ROOT}/dist/Bip.app" "${ROOT}/overlay/.build/release/BipOverlay" 2>/dev/null || true
  # The app finds the repo through BipProjectRoot (else BIP_ROOT, else ~/Projects/bip): stamp this clone, re-sign.
  /usr/libexec/PlistBuddy -c "Delete :BipProjectRoot" "${ROOT}/dist/Bip.app/Contents/Info.plist" >/dev/null 2>&1 || true
  /usr/libexec/PlistBuddy -c "Add :BipProjectRoot string ${ROOT}" "${ROOT}/dist/Bip.app/Contents/Info.plist"
  codesign --force --deep --entitlements "${ROOT}/scripts/bip_app.entitlements" --sign - "${ROOT}/dist/Bip.app" 2>/dev/null
  codesign --verify --deep --strict "${ROOT}/dist/Bip.app"
  codesign --force --sign - "${ROOT}/overlay/.build/release/BipOverlay" 2>/dev/null
  [[ "${KEEP}" -eq 1 ]] || rm -f "${app_dir}/Bip-macOS-arm64.zip" "${app_dir}/BipOverlay-macOS-arm64.zip"
  row "Bip.app (ad hoc signed, root stamped)" "dist/Bip.app" "$(size_of "${ROOT}/dist/Bip.app")" "installed"
  row "BipOverlay" "overlay/.build/release/BipOverlay" "$(size_of "${ROOT}/overlay/.build/release/BipOverlay")" "installed"
fi

# --- release 2: models-iter5 (distilled Bip models + voice pack), matched by name pattern ----------------------

log "release ${MODELS_TAG}"
M_LIST="$(list_assets "${MODELS_TAG}")"
M_SUMS=""
if [[ -n "${M_LIST}" ]]; then
  m_sums_name="$(grep -E '^SHA256SUMS[^/]*\.txt$' <<<"${M_LIST}" | grep -v -- '-runtime' | head -1 || true)"
  [[ -n "${m_sums_name}" ]] && M_SUMS="$(sums_file "${MODELS_TAG}" "${m_sums_name}")"
fi
if [[ -z "${M_LIST}" || -z "${M_SUMS}" ]]; then
  warn "release ${MODELS_TAG} (or its SHA256SUMS*.txt) is not available yet: distilled models and voice pack not installed; re-run later"
  row "Distil iter5 2B (MLX)" "-" "-" "MISSING (release ${MODELS_TAG} not ready)"
  row "Voice pack" "-" "-" "MISSING (release ${MODELS_TAG} not ready)"
  MISSING=$((MISSING + 2))
else
  # Archives (tar, tar.gz, tgz), split parts collapsed to their base name.
  bases="$(grep -E '\.(tar|tar\.gz|tgz)(\.part-?[a-z0-9]+)?$' <<<"${M_LIST}" | sed -E 's/\.part-?[a-z0-9]+$//' | sort -u || true)"
  got_voice=0; got_q8=0
  while IFS= read -r b; do
    [[ -n "${b}" ]] || continue
    parts="$(assets_for "${M_LIST}" "${b}")"
    if [[ -z "$(expected_sha "${M_SUMS}" "${b}")" && -z "$(expected_sha "${M_SUMS}" "$(head -1 <<<"${parts}")")" ]]; then
      [[ "${TRANSPORT}" == "local" ]] || warn "${b} is not listed in $(basename "${M_SUMS}"); skipped"
      continue
    fi
    lower="$(tr '[:upper:]' '[:lower:]' <<<"${b}")"
    comp="${b}"
    case "${lower}" in
      *voice*pack*) comp="Voice pack"; got_voice=1 ;;
      *adapter*|*lora*) comp="LoRA adapter (${b})"
        [[ "${ADAPTERS}" -eq 1 ]] || { row "${comp}" "-" "-" "skipped (training artifact; --adapters)"; continue; } ;;
      *q8*) comp="Distil Q8 (${b})"; got_q8=1 ;;
      *q4*|*q6*|*bf16*|*fp16*) comp="Distil extra quantization (${b})"; [[ "${MINIMAL}" -eq 1 ]] && { row "${comp}" "-" "-" "skipped (--minimal)"; continue; } ;;
      *) [[ "${MINIMAL}" -eq 1 ]] && { row "${b}" "-" "-" "skipped (--minimal)"; continue; } ;;
    esac
    dest=auto
    # bip-mlx-iter5-qwen35-2b-q8-g64.tar holds q8-g64/ -> models/distil_iter5_qwen35_2b/mlx/q8-g64 (core/mlx_brain.py)
    if [[ "${b}" =~ ^bip-mlx-iter([0-9]+)-(.+)-(q[0-9]+-g[0-9]+|bf16|fp16)\.(tar|tar\.gz|tgz)$ ]]; then
      dest="${ROOT}/models/distil_iter${BASH_REMATCH[1]}_$(tr '.-' '__' <<<"${BASH_REMATCH[2]}")/mlx"
    elif [[ "${lower}" == *lora* || "${lower}" == *adapter* ]]; then
      dest="${ROOT}/models/adapters"
    fi
    # shellcheck disable=SC2086
    install_tar "${MODELS_TAG}" "${b}" "${M_SUMS}" "${dest}" "${comp}" ${parts}
  done <<<"${bases}"
  [[ "${got_voice}" -eq 1 ]] || { row "Voice pack" "-" "-" "MISSING (no *voice-pack* archive in ${MODELS_TAG})"; MISSING=$((MISSING + 1)); }
  [[ "${got_q8}" -eq 1 ]] || { row "Distil 2B Q8" "-" "-" "MISSING (no *q8* archive in ${MODELS_TAG})"; MISSING=$((MISSING + 1)); }
fi

# --- report ----------------------------------------------------------------------------------------------------

echo
printf '%-44s %-64s %7s  %s\n' "COMPONENT" "PATH" "SIZE" "STATUS"
for r in "${TABLE[@]}"; do
  IFS='|' read -r c p s st <<<"${r}"
  printf '%-44s %-64s %7s  %s\n' "${c}" "${p}" "${s}" "${st}"
done
# --- smoke: load every installed model offline ------------------------------------------------------------------

if [[ "${SMOKE}" -eq 1 ]]; then
  [[ -x "${ROOT}/.venv/bin/python" ]] || die "--smoke needs the venv: run \`make setup\` first"
  log "smoke: loading the installed models offline (HF_HUB_OFFLINE=1)"
  if ! (cd "${ROOT}" && HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_CACHE="${HF_CACHE_DIR}" \
      "${ROOT}/.venv/bin/python" - "${ROOT}" <<'PY'
import json, pathlib, sys, time, traceback
root = pathlib.Path(sys.argv[1]).resolve(); sys.path.insert(0, str(root))
results, failed = [], 0
def step(name, fn):
    global failed
    t0 = time.perf_counter()
    try:
        detail = fn()
        status = "MISSING" if detail is None else "ok"
    except Exception as exc:  # noqa: BLE001 - report every failure, keep going
        detail, status = f"{type(exc).__name__}: {exc}".splitlines()[0][:110], "FAIL"
        failed += 1
        traceback.print_exc(file=sys.stderr)
    results.append((name, status, (time.perf_counter() - t0) * 1000, detail or ""))

def whisper():
    from core.voice import OfflineSTT
    stt = OfflineSTT()
    if not stt.model_id.startswith(str(root)):
        raise RuntimeError(f"local bundle not picked up, model_id={stt.model_id}")
    m = stt.load()
    return f"{pathlib.Path(stt.model_id).name}, processor={type(getattr(m, '_processor', None)).__name__}"

def kws():
    from core.voice import WakeWordEngine
    e = WakeWordEngine.from_local_models()
    return f"KeywordSpotter ready={e.has_spotter}"

def phonon():
    import numpy as np, ptts
    tts = ptts.TTS(lang="en")
    audio = np.asarray(tts.synth("Hi, I am Bip."))
    return f"synth {audio.size} samples @ {tts.sample_rate} Hz"

def voice_pack():
    packs = sorted((root / "assets" / "voice_pack").glob("*/manifest.json"))
    if not packs:
        return None
    mp = packs[0]; data = json.loads(mp.read_text(encoding="utf-8"))
    entries = data.get("entries") or {}
    present = sum(1 for v in entries.values() if isinstance(v, dict) and (mp.parent / str(v.get("file", ""))).is_file())
    if present == 0:
        return None
    emb = root / "models" / "voices" / f"{mp.parent.name}.safetensors"
    return f"{mp.parent.name}: {present}/{len(entries)} wavs, embedding={'yes' if emb.is_file() else 'no'}"

def mlx_load(path):
    from mlx_lm import load
    model, tok = load(str(path))
    return f"{pathlib.Path(path).relative_to(root)} ({len(tok.encode('hello Bip'))} tokens for 'hello Bip')"

def distil():
    from core.mlx_brain import resolve_default_model_path
    p = resolve_default_model_path(root)
    return mlx_load(p) if p else None

def chat():
    from core.chat_brain import resolve_chat_model_path
    p = resolve_chat_model_path(root)
    return mlx_load(p) if p else None

for name, fn in (("Whisper large-v3-turbo", whisper), ("Wake word KWS", kws), ("Phonon TTS", phonon),
                 ("Voice pack", voice_pack), ("Distil (mlx_brain default)", distil), ("Chat model", chat)):
    step(name, fn)
print()
print(f"{'SMOKE':30} {'STATUS':8} {'MS':>8}  DETAIL")
for name, status, ms, detail in results:
    print(f"{name:30} {status:8} {ms:8.0f}  {detail}")
sys.exit(1 if failed else 0)
PY
  ); then
    die "smoke failed (traceback above)"
  fi
fi

echo
if [[ "${MISSING}" -gt 0 ]]; then
  warn "${MISSING} required component(s) missing; see the table above"
  exit 3
fi
log "all required runtime assets installed and verified"
