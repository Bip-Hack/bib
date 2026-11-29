#!/usr/bin/env bash
# deploy_mbp.sh: put one COMMITTED Bip revision live on the demo MacBook Pro (`mbp`), with no click.
#
# What it does, in order (each step stops the deploy on failure; running processes are touched only in step 6):
#   1. Resolves <ref> (default HEAD) to a commit and exports exactly that tree with `git archive`
#      (uncommitted edits in the working tree are never deployed; their count is printed).
#   2. Takes the deploy lock on mbp (~/Library/Caches/Bip/deploy.lock), backs up the current core/.
#   3. Rsyncs the runtime dirs (core swift overlay scripts tests docs assets + top files); --delete only in
#      core, swift, overlay (stale sources there would be imported or compiled).
#      Never touched: .venv, models, runs, .build caches, the voice pack, memory, telemetry.
#   4. Rebuilds BipNative + BipOverlay (release) over SSH; a compile error stops here, nothing restarts.
#   5. Re-signs /Applications/Bip.app with BipDevSign through scripts/install_bip_app.sh run by a one-shot
#      LaunchAgent in gui/<uid> (the Aqua session can use the login keychain; plain SSH gets
#      errSecInternalComponent). Same certificate = same designated requirement, so TCC grants persist.
#   6. Takes the GUI lock (waits for live sweeps, at most --lock-wait s), stops daemon, overlay and BipNative,
#      starts BipNative via LaunchServices, the daemon (model --model, default iter5 q8; mic/tts/offline flags
#      kept from the daemon it replaces) and the overlay; logs go to the usual qa_daemon.log / qa_overlay.log.
#   7. Verifies: BipNative health (pid, accessibility, screen recording), daemon log shows the model loaded,
#      a harmless text_command round trip on ui.sock; if the daemon does not come up, core/ is rolled back to
#      the backup and the previous daemon command is restarted (exit 1).
#   8. Writes ~/Projects/bip/DEPLOYED (sha, time, model, BipNative cdhash, daemon pid) + DEPLOYED.json and prints the running commit, PIDs, start times and signature.
#
# Usage: scripts/deploy_mbp.sh [--ref <git-ref>] [--host mbp] [--model <path>] [--lock-wait <s>] [--dry-run]
#   --model      path on mbp, absolute or relative to ~/Projects/bip (default models/distil_iter5_qwen35_2b/mlx/q8-g64;
#                if missing there, the model of the running daemon is kept)
#   --lock-wait  seconds to wait for gui.lock held by a live sweep before restarting anyway is refused (default 300)
#   --dry-run    resolve, export and show what would sync; no change on mbp
# Exit codes: 0 deployed and verified, 1 failed (details printed), 2 bad arguments.
set -euo pipefail

HOST="mbp"
REF="HEAD"
MODEL_REL="models/distil_iter5_qwen35_2b/mlx/q8-g64"
LOCK_WAIT=300
DRY_RUN=0

usage() { sed -n '2,26p' "$0" | sed 's/^# \{0,1\}//'; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --ref) REF="${2:?--ref needs a value}"; shift 2 ;;
    --host) HOST="${2:?--host needs a value}"; shift 2 ;;
    --model) MODEL_REL="${2:?--model needs a value}"; shift 2 ;;
    --lock-wait) LOCK_WAIT="${2:?--lock-wait needs a value}"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "deploy: unknown option $1" >&2; usage >&2; exit 2 ;;
  esac
done

[[ "${HOST}" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$ ]] || { echo "deploy: bad --host" >&2; exit 2; }
[[ "${LOCK_WAIT}" =~ ^[0-9]{1,4}$ ]] || { echo "deploy: --lock-wait must be seconds" >&2; exit 2; }
[[ "${MODEL_REL}" =~ ^[A-Za-z0-9._/~-]+$ && "${MODEL_REL}" != *..* ]] || { echo "deploy: bad --model" >&2; exit 2; }

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SHA="$(git -C "${REPO}" rev-parse --verify --quiet "${REF}^{commit}")" || { echo "deploy: unknown ref ${REF}" >&2; exit 2; }
SHORT="${SHA:0:7}"
SUBJECT="$(git -C "${REPO}" log -1 --format=%s "${SHA}")"
DIRTY="$(git -C "${REPO}" status --porcelain | wc -l | tr -d ' ')"
log() { printf '[deploy %s] %s\n' "$(date +%H:%M:%S)" "$*"; }

log "ref ${REF} -> ${SHORT} \"${SUBJECT}\" (working tree: ${DIRTY} uncommitted paths, NOT deployed)"

EXPORT="$(mktemp -d "${TMPDIR:-/tmp}/bip_deploy.XXXXXX")"
trap 'rm -rf "${EXPORT}"' EXIT
DIRS=(core swift overlay scripts tests docs assets)
FILES=(pyproject.toml Makefile README.md)
present=()
for p in "${DIRS[@]}" "${FILES[@]}"; do
  if git -C "${REPO}" cat-file -e "${SHA}:${p}" 2>/dev/null; then present+=("${p}"); fi
done
git -C "${REPO}" archive --format=tar "${SHA}" "${present[@]}" | tar -x -C "${EXPORT}"
log "exported ${#present[@]} paths of ${SHORT} to ${EXPORT}"

SSH=(ssh -o ConnectTimeout=5 -o BatchMode=yes "${HOST}")
if ! "${SSH[@]}" true 2>/dev/null; then echo "deploy: ${HOST} unreachable" >&2; exit 1; fi
RHOME="$("${SSH[@]}" 'printf %s "$HOME"')"
RROOT="${RHOME}/Projects/bip"

RSYNC=(rsync -a --exclude=.build --exclude=__pycache__ --exclude=.pytest_cache --exclude=.ruff_cache
       --exclude=.DS_Store --exclude='*.pyc' --exclude=voice_pack -e "ssh -o ConnectTimeout=5 -o BatchMode=yes")

if [[ "${DRY_RUN}" -eq 1 ]]; then
  for p in "${present[@]}"; do
    if [[ -d "${EXPORT}/${p}" ]]; then
      del=(); case "${p}" in core|swift|overlay) del=(--delete);; esac
      "${RSYNC[@]}" -n -i ${del[@]+"${del[@]}"} "${EXPORT}/${p}/" "${HOST}:${RROOT}/${p}/" | grep -vE '^[.<][fd]\.\.t\.* ' | sed "s|^|  ${p}: |" | head -60 || true
    else
      "${RSYNC[@]}" -n -i "${EXPORT}/${p}" "${HOST}:${RROOT}/${p}" | sed "s|^|  |" || true
    fi
  done
  log "dry run: nothing changed on ${HOST}"
  exit 0
fi

# 2. deploy lock + backup of core/ (the part a bad revision most likely breaks at start-up)
"${SSH[@]}" bash -s -- "${SHORT}" <<'REMOTE'
set -euo pipefail
C="$HOME/Library/Caches/Bip"; mkdir -p "$C"; chmod 700 "$C"
L="$C/deploy.lock"
if ! mkdir "$L" 2>/dev/null; then
  age=$(( $(date +%s) - $(stat -f %m "$L") ))
  if (( age < 1200 )); then echo "deploy: another deploy holds $L ($(cat "$L/owner" 2>/dev/null), ${age}s)" >&2; exit 1; fi
  rm -rf "$L"; mkdir "$L"
fi
echo "owner=deploy sha=$1 ts=$(date +%s)" > "$L/owner"
rm -rf "$C/deploy_backup"; mkdir -p "$C/deploy_backup"
[ -d "$HOME/Projects/bip/core" ] && cp -R "$HOME/Projects/bip/core" "$C/deploy_backup/core"
[ -f "$HOME/Projects/bip/pyproject.toml" ] && shasum "$HOME/Projects/bip/pyproject.toml" | cut -d' ' -f1 > "$C/deploy_backup/pyproject.sha" || true
exit 0
REMOTE
release_lock() { "${SSH[@]}" 'rm -rf "$HOME/Library/Caches/Bip/deploy.lock"' 2>/dev/null || true; }
trap 'release_lock; rm -rf "${EXPORT}"' EXIT

# 3. sync
log "[3/8] rsync ${present[*]} -> ${HOST}:${RROOT}"
for p in "${present[@]}"; do
  if [[ -d "${EXPORT}/${p}" ]]; then
    del=(); case "${p}" in core|swift|overlay) del=(--delete);; esac  # stale sources there would be built/imported
    "${RSYNC[@]}" ${del[@]+"${del[@]}"} "${EXPORT}/${p}/" "${HOST}:${RROOT}/${p}/"
  else
    "${RSYNC[@]}" "${EXPORT}/${p}" "${HOST}:${RROOT}/${p}"
  fi
done

# 4-8 on mbp
SAFE_SUBJECT="${SUBJECT//[^A-Za-z0-9 _:+-]/}"
# ssh joins argv into one remote command line: quote each argument for the remote shell
"${SSH[@]}" bash -s -- "${SHA}" "$(printf '%q' "${MODEL_REL}")" "${LOCK_WAIT}" "$(printf '%q' "${SAFE_SUBJECT}")" <<'REMOTE'
set -euo pipefail
SHA="$1"; MODEL_REL="$2"; LOCK_WAIT="$3"; SUBJECT="$4"; SHORT="${SHA:0:7}"
export PATH="/opt/homebrew/bin:$HOME/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
ROOT="$HOME/Projects/bip"; C="$HOME/Library/Caches/Bip"; UIDN="$(id -u)"
NATIVE_SOCK="$C/native.sock"; UI_SOCK="$C/ui.sock"
DPAT='python[0-9.]* .*(core/daemon\.py|-m core\.daemon)'  # the daemon only, never a grep or ssh mentioning it
log() { printf '[deploy %s mbp] %s\n' "$(date +%H:%M:%S)" "$*"; }
cd "$ROOT"

# python deps only when pyproject.toml changed
new_py="$(shasum pyproject.toml | cut -d' ' -f1)"
if [ "$new_py" != "$(cat "$C/deploy_backup/pyproject.sha" 2>/dev/null)" ]; then
  log "[4/8] pyproject.toml changed: uv pip install -e ."
  uv pip install --quiet --python .venv/bin/python -e . || log "WARN uv pip install failed; continuing with the current venv"
fi

log "[4/8] swift build BipNative + BipOverlay (release)"
( cd swift && swift build -c release --product BipNative 2>&1 | tail -3 )
( cd overlay && swift build -c release --product BipOverlay 2>&1 | tail -3 )
[ -x overlay/.build/release/BipOverlay ] || { echo "deploy: BipOverlay build missing" >&2; exit 1; }

log "[5/8] re-sign /Applications/Bip.app with BipDevSign in gui/$UIDN"
J="$C/deploy_sign"; rm -rf "$J"; mkdir -p "$J"
LABEL="pro.bip.deploy.sign"
cat > "$J/job.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$LABEL</string>
<key>ProgramArguments</key><array><string>/bin/bash</string><string>-c</string>
<string>cd "$ROOT" &amp;&amp; ./scripts/install_bip_app.sh --skip-overlay &gt; "$J/out.log" 2&gt;&amp;1; echo \$? &gt; "$J/rc"</string></array>
<key>RunAtLoad</key><true/><key>LimitLoadToSessionType</key><string>Aqua</string>
</dict></plist>
PLIST
launchctl bootout "gui/$UIDN/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$UIDN" "$J/job.plist"
for _ in $(seq 1 1200); do [ -f "$J/rc" ] && break; sleep 0.5; done
launchctl bootout "gui/$UIDN/$LABEL" 2>/dev/null || true
rc="$(cat "$J/rc" 2>/dev/null || echo timeout)"
if [ "$rc" != "0" ]; then tail -15 "$J/out.log" >&2; echo "deploy: signing failed (rc=$rc); nothing restarted" >&2; exit 1; fi
AUTH="$(codesign -dvv /Applications/Bip.app 2>&1 | awk -F= '!f && /^Authority=/{print $2; f=1}')"  # no early exit: SIGPIPE + pipefail
[ "$AUTH" = "BipDevSign" ] || { echo "deploy: Bip.app authority is '$AUTH'" >&2; exit 1; }
uuid_of() { xcrun dwarfdump --uuid "$1" 2>/dev/null | awk '!f {print $2; f=1}'; }
# codesign rewrites the file, so compare the Mach-O UUID (unchanged by signing), not bytes
U_APP="$(uuid_of /Applications/Bip.app/Contents/MacOS/BipNative)"
U_BUILD="$(uuid_of "$(cd swift && swift build -c release --show-bin-path)/BipNative")"
[ -n "$U_APP" ] && [ "$U_APP" = "$U_BUILD" ] \
  || { echo "deploy: installed BipNative ($U_APP) is not the fresh build ($U_BUILD)" >&2; exit 1; }

# model + flags of the daemon being replaced
OLD_PID="$(pgrep -u "$UIDN" -f "$DPAT" | head -1 || true)"
OLD_CMD=""; [ -n "$OLD_PID" ] && OLD_CMD="$(ps -o command= -p "$OLD_PID" || true)"
OLD_MODEL="$(printf '%s\n' "$OLD_CMD" | sed -n 's/.*--model \([^ ]*\).*/\1/p')"
FLAGS=()
if [ -n "$OLD_CMD" ]; then
  for f in --no-mic --no-tts --offline --online; do case " $OLD_CMD " in *" $f "*) FLAGS+=("$f");; esac; done
else
  FLAGS=(--no-mic --no-tts)
fi
case "$MODEL_REL" in /*) MODEL="$MODEL_REL";; "~/"*) MODEL="$HOME/${MODEL_REL#\~/}";; *) MODEL="$ROOT/$MODEL_REL";; esac
if [ ! -f "$MODEL/config.json" ]; then
  log "WARN model $MODEL missing; keeping ${OLD_MODEL:-auto-discovery}"; MODEL="$OLD_MODEL"
fi

# 6. GUI lock: never restart under a live sweep
G="$C/gui.lock"; waited=0
while ! mkdir "$G" 2>/dev/null; do
  age=$(( $(date +%s) - $(stat -f %m "$G" 2>/dev/null || date +%s) ))
  if (( age > 900 )); then rm -rf "$G"; continue; fi
  if (( waited >= LOCK_WAIT )); then echo "deploy: gui.lock busy ($(cat "$G/owner" 2>/dev/null)); built+signed, not restarted; rerun" >&2; exit 1; fi
  sleep 5; waited=$((waited + 5))
done
echo "owner=deploy ts=$(date +%s)" > "$G/owner"
trap 'rm -rf "$G"' EXIT

stop() { # pattern
  local pids; pids="$(pgrep -u "$UIDN" -f "$1" || true)"; [ -z "$pids" ] && return 0
  kill -TERM $pids 2>/dev/null || true
  for _ in $(seq 1 50); do pgrep -u "$UIDN" -f "$1" >/dev/null || return 0; sleep 0.1; done
  kill -KILL $(pgrep -u "$UIDN" -f "$1") 2>/dev/null || true
}
start_daemon() { # model flags...
  local m="$1"; shift
  local margs=(); [ -n "$m" ] && margs=(--model "$m")
  # exec + subshell-level redirects: no bash stays behind holding the ssh channel open
  ( cd "$ROOT" || exit 1
    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONUNBUFFERED=1 \
      exec nohup .venv/bin/python -u core/daemon.py ${margs[@]+"${margs[@]}"} --socket "$UI_SOCK" --native-socket "$NATIVE_SOCK" "$@"
  ) </dev/null >>"$C/qa_daemon.log" 2>&1 &
}
wait_daemon() { # marker-line
  for _ in $(seq 1 240); do
    if [ -S "$UI_SOCK" ] && tail -n +"$1" "$C/qa_daemon.log" | grep -q '^\[ipc\] Bip core daemon listening'; then
      tail -n +"$1" "$C/qa_daemon.log" | grep -q '^\[brain\] Loaded' && return 0
    fi
    pgrep -u "$UIDN" -f "$DPAT" >/dev/null || return 1
    sleep 0.25
  done
  return 1
}

log "[6/8] restart (old daemon pid ${OLD_PID:-none}, flags ${FLAGS[*]:-none}, model $(basename "$(dirname "$(dirname "$MODEL")")")/$(basename "$MODEL"))"
pkill -u "$UIDN" -f 'run_bip_stage.sh' 2>/dev/null && sleep 1 || true
stop "$DPAT"
stop 'overlay/.build/[a-z]*/BipOverlay'
stop 'Bip.app/Contents/MacOS/BipNative'
rm -f "$NATIVE_SOCK" "$UI_SOCK"

open -g -n -a /Applications/Bip.app --args --socket "$NATIVE_SOCK" </dev/null
for _ in $(seq 1 200); do [ -S "$NATIVE_SOCK" ] && break; sleep 0.05; done
[ -S "$NATIVE_SOCK" ] || { echo "deploy: native.sock did not appear" >&2; exit 1; }

MARK=$(( $(wc -l < "$C/qa_daemon.log" 2>/dev/null || echo 0) + 1 ))
echo "=== deploy $SHORT $(date '+%F %T') ===" >> "$C/qa_daemon.log"
start_daemon "$MODEL" ${FLAGS[@]+"${FLAGS[@]}"}
if ! wait_daemon "$MARK"; then
  tail -n +"$MARK" "$C/qa_daemon.log" | tail -20 >&2
  log "ROLLBACK: daemon of $SHORT did not come up; restoring previous core/ and command"
  stop "$DPAT"
  rm -rf "$ROOT/core" && cp -R "$C/deploy_backup/core" "$ROOT/core"
  MARK=$(( $(wc -l < "$C/qa_daemon.log") + 1 ))
  echo "=== rollback after failed $SHORT ===" >> "$C/qa_daemon.log"
  start_daemon "$OLD_MODEL" ${FLAGS[@]+"${FLAGS[@]}"}
  wait_daemon "$MARK" || true
  nohup "$ROOT/overlay/.build/release/BipOverlay" --socket "$UI_SOCK" --no-launch-core </dev/null >>"$C/qa_overlay.log" 2>&1 &
  exit 1
fi
nohup "$ROOT/overlay/.build/release/BipOverlay" --socket "$UI_SOCK" --no-launch-core </dev/null >>"$C/qa_overlay.log" 2>&1 &
sleep 1.5

log "[7/8] verify"
VERIFY="$(.venv/bin/python - "$ROOT" "$NATIVE_SOCK" "$UI_SOCK" <<'PY'
import asyncio, json, sys
sys.path.insert(0, sys.argv[1])
from core.daemon import NativeUDSClient

async def main() -> None:
    c = NativeUDSClient(sys.argv[2])
    try:
        h = await c.health()
    finally:
        await c.close()
    r, w = await asyncio.open_unix_connection(sys.argv[3])
    w.write((json.dumps({"type": "text_command", "text": "what's the date today"}) + "\n").encode())
    await w.drain()
    lat = None
    try:
        async with asyncio.timeout(25):
            while lat is None:
                line = await r.readline()
                if not line:
                    break
                ev = json.loads(line)
                if ev.get("type") == "latency":
                    lat = ev
    except TimeoutError:
        pass
    w.close()
    print(json.dumps({
        "native_pid": h.get("pid"), "accessibility": h.get("accessibility_trusted"),
        "screen_recording": h.get("screen_recording_trusted"),
        "smoke_total_ms": None if lat is None else lat.get("total_post_release_ms"),
        "smoke_model": None if lat is None else lat.get("model"),
    }))

asyncio.run(main())
PY
)" || VERIFY='{"error":"verify script failed"}'
echo "  $VERIFY"

DPID="$(pgrep -u "$UIDN" -f "$DPAT" | head -1 || true)"
NPID="$(pgrep -u "$UIDN" -f 'Bip.app/Contents/MacOS/BipNative' | head -1 || true)"
OPID="$(pgrep -u "$UIDN" -f 'overlay/.build/release/BipOverlay' | head -1 || true)"
python3 - "$ROOT/DEPLOYED.json" "$SHA" "$SUBJECT" "$MODEL" "$DPID" "$NPID" "$OPID" "$AUTH" "$VERIFY" "${FLAGS[*]:-}" <<'PY'
import json, sys, time
p, sha, subj, model, d, n, o, auth, verify, flags = sys.argv[1:]
try:
    v = json.loads(verify)
except ValueError:
    v = {"raw": verify}
rec = {"sha": sha, "subject": subj, "deployed_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "model": model,
       "daemon_flags": flags.split(), "pids": {"daemon": d, "bipnative": n, "overlay": o},
       "bip_app_authority": auth, "verify": v}
open(p, "w").write(json.dumps(rec, indent=2) + "\n")
PY
CDHASH="$(codesign -dvvv /Applications/Bip.app 2>&1 | awk -F= '/^CDHash=/{h=$2} END{print h}')"
printf 'sha=%s at=%s model=%s bipnative_cdhash=%s daemon_pid=%s subject=%s\n' \
  "$SHA" "$(date '+%FT%T%z')" "$MODEL" "$CDHASH" "$DPID" "$SUBJECT" > "$ROOT/DEPLOYED"
echo "$(date '+%F %T') $SHORT model=$MODEL daemon=$DPID native=$NPID overlay=$OPID verify=$VERIFY" >> "$C/deploy.log"

log "[8/8] RUNNING ON MBP: $SHORT \"$SUBJECT\""
ps -o pid=,lstart=,command= -p "${DPID:-1}","${NPID:-1}","${OPID:-1}" | cut -c1-200 | sed 's/^/  /'
case "$VERIFY" in *'"accessibility": true'*'"smoke_total_ms": '[0-9]*) exit 0;; esac
echo "deploy: verify incomplete (see JSON above)" >&2; exit 1
REMOTE
log "done: ${HOST} runs ${SHORT} (record: ${RROOT}/DEPLOYED.json)"
