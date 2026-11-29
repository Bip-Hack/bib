#!/usr/bin/env bash
# deploy_mbp.sh: put one COMMITTED Bip revision live on the demo MacBook Pro (`mbp`), with no click.
#
# What it does, in order (each step stops the deploy on failure; running processes are touched only in step 6):
#   1. Resolves <ref> (default HEAD) to a commit and exports exactly that tree with `git archive`
#      (uncommitted edits in the working tree are never deployed; their count is printed).
#   2. Takes the deploy lock on mbp (~/Library/Caches/Bip/deploy.lock). If ~/Projects/bip/DEPLOYED already records this
#      sha with the same daemon flags and model, and that daemon is alive as BipNative's child with ui.sock up, it
#      is a no-op (exit 0, nothing restarted: a duplicate deploy would kill a live sweep) unless --force.
#      Otherwise backs up the current core/.
#   3. Rsyncs the runtime dirs (core swift overlay scripts tests docs assets + top files); --delete only in
#      core, swift, overlay (stale sources there would be imported or compiled).
#      Never touched: .venv, models, runs, .build caches, the voice pack, memory, telemetry.
#   4. Rebuilds BipNative + BipOverlay (release) over SSH; a compile error stops here, nothing restarts.
#   5. Re-signs /Applications/Bip.app with BipDevSign through scripts/install_bip_app.sh run by a one-shot
#      LaunchAgent in gui/<uid> (the Aqua session can use the login keychain; plain SSH gets
#      errSecInternalComponent). Same certificate = same designated requirement, so TCC grants persist.
#      The signature carries scripts/bip_app.entitlements (hardened-runtime exceptions: mic, camera, Apple Events,
#      Photos, Calendars); without device.audio-input tccd silently denies the mic, so a mic-on deploy stops here.
#   0. Refuses a commit without a gate PASS (out/supervisor/gates/<sha7>.PASS from tools/gate.sh at the kit root)
#      unless --force-ungated, which is logged on both sides and stamped into DEPLOYED.
#   6. Takes the GUI lock (waits for live sweeps, at most --lock-wait s), stops BipNative (it stops its children)
#      and any stray daemon/overlay, then starts Bip.app in APP MODE via LaunchServices. BipNative then spawns the
#      daemon and the overlay as its own children, so macOS TCC attributes their Accessibility, Automation and
#      event posting to Bip.app. (A daemon started from SSH is attributed to sshd-keygen-wrapper: every
#      AppleScript raises a modal, every CGEvent is dropped.) Model via BIP_MODEL_DIR (--model, default iter5 q8),
#      daemon switches via BIP_DAEMON_FLAGS: SILENT by default ("--no-mic --no-tts": no audio while Andrii sleeps),
#      --stage for the live demo (mic + voice on), --daemon-flags for anything else. Logs:
#      ~/Library/Caches/Bip/daemon.log (qa_daemon.log links to it); its `[tcc] {...}` line (core.tcc_preflight,
#      run by Bip.app as a sibling of the daemon) is the daemon's real TCC state and goes into the stamp; with the
#      mic on (--stage) a mic_status other than "authorized" fails the deploy loudly (G37).
#   7. Verifies: BipNative health (pid, accessibility, screen recording), daemon log shows the model loaded,
#      a harmless text_command round trip on ui.sock; if the daemon does not come up, core/ is rolled back to
#      the backup and the previous daemon command is restarted (exit 1). Then REAL captures (G21: a granted
#      preflight once coexisted with "user declined" captures for a whole BipNative life): BipNative capture_window
#      of an on-screen window of another app (metadata only, no pixels kept) + the daemon-context 1x1 screencapture
#      in the [tcc] line. A failure restarts the stack once; if it persists the stamp says capture=fail.
#   8. Writes ~/Projects/bip/DEPLOYED (sha, time, model, BipNative cdhash, daemon pid, entitlements, TCC incl. mic) +
#      DEPLOYED.json and prints the running commit, PIDs, start times and signature.
#
# Usage: scripts/deploy_mbp.sh [--ref <git-ref>] [--host mbp] [--model <path>] [--stage | --daemon-flags "<flags>"]
#                              [--lock-wait <s>] [--force] [--force-ungated] [--warmup] [--dry-run]
#   --model      path on mbp, absolute or relative to ~/Projects/bip (default models/distil_iter5_qwen35_2b/mlx/q8-g64;
#                if missing there, the model of the running daemon is kept)
#   --lock-wait  seconds to wait for gui.lock held by a live sweep before restarting anyway is refused (default 300)
#   --stage      live-demo config: mic + voice ON (same as --daemon-flags "")
#   --daemon-flags  any of --no-mic --no-tts --offline --online (default "--no-mic --no-tts")
#   --force      redeploy (rebuild, re-sign, restart) even when mbp already runs this sha with the same flags/model
#   --force-ungated deploy without a gate PASS (logged)
#   --warmup     ONLY while Andrii is at the Mac (G42): relaunch with BIP_TCC_WARMUP=1 so core.tcc_warmup sends one
#                harmless Apple Event per app as Bip.app and every "Bip wants access to control X" prompt comes in one
#                batch; waits up to 10 min and prints the per-app result (implies --force)
#   --dry-run    resolve, export and show what would sync; no change on mbp
# Exit codes: 0 deployed and verified, 1 failed (details printed), 2 bad arguments.
set -euo pipefail

HOST="mbp"
REF="HEAD"
MODEL_REL="models/distil_iter5_qwen35_2b/mlx/q8-g64"
LOCK_WAIT=300
DRY_RUN=0
FORCE_UNGATED=0
FORCE=0
WARMUP=0
DFLAGS_SET=0
DFLAGS=""

usage() { awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --ref) REF="${2:?--ref needs a value}"; shift 2 ;;
    --host) HOST="${2:?--host needs a value}"; shift 2 ;;
    --model) MODEL_REL="${2:?--model needs a value}"; shift 2 ;;
    --lock-wait) LOCK_WAIT="${2:?--lock-wait needs a value}"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    --force-ungated) FORCE_UNGATED=1; shift ;;
    --force) FORCE=1; shift ;;
    --warmup) WARMUP=1; FORCE=1; shift ;;
    --stage) DFLAGS=""; DFLAGS_SET=1; shift ;;
    --daemon-flags) DFLAGS="${2-}"; DFLAGS_SET=1; [[ $# -ge 2 ]] || { echo "deploy: --daemon-flags needs a value" >&2; exit 2; }; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "deploy: unknown option $1" >&2; usage >&2; exit 2 ;;
  esac
done

[[ "${HOST}" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$ ]] || { echo "deploy: bad --host" >&2; exit 2; }
[[ "${LOCK_WAIT}" =~ ^[0-9]{1,4}$ ]] || { echo "deploy: --lock-wait must be seconds" >&2; exit 2; }
[[ "${MODEL_REL}" =~ ^[A-Za-z0-9._/~-]+$ && "${MODEL_REL}" != *..* ]] || { echo "deploy: bad --model" >&2; exit 2; }
for f in ${DFLAGS}; do
  case "$f" in --no-mic|--no-tts|--offline|--online) ;; *) echo "deploy: bad --daemon-flags token $f" >&2; exit 2;; esac
done

# BIP_REPO: run a private copy of this script (e.g. `git show main:scripts/deploy_mbp.sh`) against the checkout, so
# an edit of the working-tree script can never change a deploy that is already running.
REPO="${BIP_REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
SHA="$(git -C "${REPO}" rev-parse --verify --quiet "${REF}^{commit}")" || { echo "deploy: unknown ref ${REF}" >&2; exit 2; }
SHORT="${SHA:0:7}"
SUBJECT="$(git -C "${REPO}" log -1 --format=%s "${SHA}")"
DIRTY="$(git -C "${REPO}" status --porcelain | wc -l | tr -d ' ')"
log() { printf '[deploy %s] %s\n' "$(date +%H:%M:%S)" "$*"; }

log "ref ${REF} -> ${SHORT} \"${SUBJECT}\" (working tree: ${DIRTY} uncommitted paths, NOT deployed)"

GATES_DIR="${BIP_GATES_DIR:-$(cd "${REPO}/../.." && pwd)/out/supervisor/gates}"
if [[ -e "${GATES_DIR}/${SHORT}.PASS" ]]; then
  GATED="pass"
elif [[ "${FORCE_UNGATED}" -eq 1 ]]; then
  GATED="forced"; log "WARNING --force-ungated: ${SHORT} has no gate PASS in ${GATES_DIR}"
elif [[ "${DRY_RUN}" -eq 1 ]]; then
  GATED="none"; log "note: ${SHORT} has no gate PASS yet (a real deploy would refuse)"
else
  echo "deploy: ${SHORT} has no gate PASS (${GATES_DIR}/${SHORT}.PASS). Run tools/gate.sh ${SHORT} from the kit root, or pass --force-ungated" >&2
  exit 1
fi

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

# 2. deploy lock, same-sha no-op, backup of core/ (the part a bad revision most likely breaks at start-up)
if [[ "${DFLAGS_SET}" -eq 1 ]]; then WANT_FLAGS="${DFLAGS}"; else WANT_FLAGS="--no-mic --no-tts"; fi
# (output goes to a file: bash 3.2 cannot parse a heredoc body with parentheses inside $(...))
"${SSH[@]}" bash -s -- "${SHORT}" "${SHA}" "${FORCE}" "$(printf '%q' "${WANT_FLAGS}")" \
  "$(printf '%q' "${MODEL_REL}")" > "${EXPORT}/lock_step.out" <<'REMOTE'
set -euo pipefail
C="$HOME/Library/Caches/Bip"; mkdir -p "$C"; chmod 700 "$C"
L="$C/deploy.lock"
if ! mkdir "$L" 2>/dev/null; then
  age=$(( $(date +%s) - $(stat -f %m "$L") ))
  if (( age < 1200 )); then echo "deploy: another deploy holds $L ($(cat "$L/owner" 2>/dev/null), ${age}s)" >&2; exit 1; fi
  rm -rf "$L"; mkdir "$L"
fi
echo "owner=deploy sha=$1 ts=$(date +%s)" > "$L/owner"
D="$HOME/Projects/bip/DEPLOYED"
if [ "$3" != "1" ] && [ -f "$D" ]; then
  field() { tr ' ' '\n' < "$D" | awk -F= -v k="$1" '$1 == k && !f { print substr($0, length(k) + 2); f = 1 }'; }
  d_sha="$(field sha)"; d_pid="$(field daemon_pid)"; d_model="$(field model)"; d_flags="$(field flags | tr -s ',')"
  d_verify="$(field verify)"
  want_flags="$(printf '%s' "${4-}" | tr -s ' ' | sed 's/^ //; s/ $//' | tr ' ' ',')"
  case "${5-}" in /*) want_model="$5";; "~/"*) want_model="$HOME/${5#\~/}";; *) want_model="$HOME/Projects/bip/${5-}";; esac
  [ -f "$want_model/config.json" ] || want_model="$d_model"   # a missing model keeps the running one anyway
  alive=0
  if [ -n "$d_pid" ] && d_cmd="$(ps -o command= -p "$d_pid" 2>/dev/null)"; then
    case "$d_cmd" in *python*core/daemon.py*|*python*"-m core.daemon"*)
      p_cmd="$(ps -o command= -p "$(ps -o ppid= -p "$d_pid" | tr -d ' ')" 2>/dev/null || true)"
      case "$p_cmd" in *Bip.app/Contents/MacOS/BipNative*) [ -S "$C/ui.sock" ] && alive=1;; esac;;
    esac
  fi
  if [ "$d_sha" = "$2" ] && [ "$d_flags" = "$want_flags" ] && [ "$d_model" = "$want_model" ] && [ "$alive" = 1 ] \
     && [ "$d_verify" = ok ]; then
    rm -rf "$L"
    echo "NOOP mbp already runs $1 (daemon $d_pid <- BipNative, flags '${d_flags}', same model): nothing restarted; --force redeploys"
    exit 0
  fi
fi
rm -rf "$C/deploy_backup"; mkdir -p "$C/deploy_backup"
[ -d "$HOME/Projects/bip/core" ] && cp -R "$HOME/Projects/bip/core" "$C/deploy_backup/core"
[ -f "$HOME/Projects/bip/pyproject.toml" ] && shasum "$HOME/Projects/bip/pyproject.toml" | cut -d' ' -f1 > "$C/deploy_backup/pyproject.sha" || true
echo "LOCKED"
exit 0
REMOTE
PRE="$(cat "${EXPORT}/lock_step.out")"
if [[ "${PRE}" == NOOP* ]]; then log "${PRE#NOOP }"; exit 0; fi
[[ "${PRE}" == *LOCKED* ]] || { echo "deploy: lock step on ${HOST} failed" >&2; exit 1; }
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
"${SSH[@]}" bash -s -- "${SHA}" "$(printf '%q' "${MODEL_REL}")" "${LOCK_WAIT}" "$(printf '%q' "${SAFE_SUBJECT}")" \
  "${GATED}" "${DFLAGS_SET}" "$(printf '%q' "${DFLAGS}")" "${WARMUP}" <<'REMOTE'
set -euo pipefail
SHA="$1"; MODEL_REL="$2"; LOCK_WAIT="$3"; SUBJECT="$4"; GATED="$5"; DFLAGS_SET="$6"; DFLAGS="${7-}"; WARMUP="${8:-0}"
SHORT="${SHA:0:7}"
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
# Never inherit flags from the running daemon (a stage run would leave the night loud): silent unless asked.
if [ "$DFLAGS_SET" = "1" ]; then FLAGS_STR="$DFLAGS"; else FLAGS_STR="--no-mic --no-tts"; fi
case "$MODEL_REL" in /*) MODEL="$MODEL_REL";; "~/"*) MODEL="$HOME/${MODEL_REL#\~/}";; *) MODEL="$ROOT/$MODEL_REL";; esac
if [ ! -f "$MODEL/config.json" ]; then
  log "WARN model $MODEL missing; keeping ${OLD_MODEL:-auto-discovery}"; MODEL="$OLD_MODEL"
fi
case " $FLAGS_STR " in *" --no-mic "*) MIC_ON=0;; *) MIC_ON=1;; esac
# hardened-runtime entitlements actually in the installed signature (G37: no audio-input = mic silently denied)
ENTS="$(codesign -d --entitlements - --xml /Applications/Bip.app 2>/dev/null | python3 -c 'import plistlib, sys
raw = sys.stdin.buffer.read()
try:
    d = plistlib.loads(raw) if raw.strip() else {}
except Exception:
    d = {}
print(",".join(sorted(k.replace("com.apple.security.", "") for k, v in d.items() if v is True)))' || true)"
case ",$ENTS," in
  *,device.audio-input,*) ;;
  *) if [ "$MIC_ON" = 1 ]; then
       echo "deploy: Bip.app is signed WITHOUT com.apple.security.device.audio-input (entitlements: '${ENTS:-none}'):" >&2
       echo "        the mic would be denied silently, push-to-talk dead. Nothing restarted." >&2; exit 1
     fi
     log "WARN Bip.app has no mic entitlement (entitlements: '${ENTS:-none}'); fine only while --no-mic";;
esac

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

DLOG="$C/daemon.log"; OLOG="$C/overlay.log"
WLOG="$C/tcc_warmup.log"; touch "$WLOG"; WMARK=$(( $(wc -l < "$WLOG") + 1 ))  # G42: only this run's lines count
NPAT='Bip.app/Contents/MacOS/BipNative'; OPAT='overlay/.build/[a-z]*/BipOverlay'
stop() { # pattern
  local pids; pids="$(pgrep -u "$UIDN" -f "$1" || true)"; [ -z "$pids" ] && return 0
  kill -TERM $pids 2>/dev/null || true
  for _ in $(seq 1 50); do pgrep -u "$UIDN" -f "$1" >/dev/null || return 0; sleep 0.1; done
  kill -KILL $(pgrep -u "$UIDN" -f "$1") 2>/dev/null || true
}
launch_app() { # model flags-string: Bip.app in app mode spawns daemon + overlay as ITS children (TCC = Bip.app)
  local envs=(--env "BIP_DAEMON_FLAGS=$2"); [ -n "$1" ] && envs+=(--env "BIP_MODEL_DIR=$1")
  [ "$WARMUP" = 1 ] && envs+=(--env "BIP_TCC_WARMUP=1")   # G42 only: one batch of Automation prompts
  envs+=(--env "BIP_MASCOT=${BIP_MASCOT_ID:-notch}")        # 29.11: the team's notch with live eyes; BIP_MASCOT_ID=dot|loaf
  echo "=== deploy $SHORT $(date '+%F %T') app-mode flags='$2' ===" >> "$DLOG"
  open -g -n -a /Applications/Bip.app "${envs[@]}" --args --app </dev/null
}
wait_stack() { # daemon.log marker line -> 0 when native.sock + ui.sock + model loaded
  for _ in $(seq 1 240); do
    if [ -S "$NATIVE_SOCK" ] && [ -S "$UI_SOCK" ] && tail -n +"$1" "$DLOG" | grep -q '^\[brain\] Loaded'; then return 0; fi
    if (( _ > 20 )) && ! pgrep -u "$UIDN" -f "$NPAT" >/dev/null; then return 1; fi
    sleep 0.25
  done
  return 1
}
link_log() { # old qa_*.log readers keep working
  if [ -f "$C/$1" ] && [ ! -L "$C/$1" ]; then mv "$C/$1" "$C/$1.pre-app-mode"; fi
  ln -sfn "$2" "$C/$1"
}

log "[6/8] restart in app mode (old daemon pid ${OLD_PID:-none}, flags '${FLAGS_STR}', model $(basename "$(dirname "$(dirname "$MODEL")")")/$(basename "$MODEL"))"
pkill -u "$UIDN" -f 'run_bip_stage.sh' 2>/dev/null && sleep 1 || true
stop "$NPAT"          # BipNative's SIGTERM handler also stops the daemon + overlay it spawned
stop "$DPAT"          # strays started outside Bip.app (SSH nohup, Terminal)
stop "$OPAT"
rm -f "$NATIVE_SOCK" "$UI_SOCK"
touch "$DLOG"; link_log qa_daemon.log daemon.log; link_log qa_overlay.log overlay.log

MARK=$(( $(wc -l < "$DLOG") + 1 ))
launch_app "$MODEL" "$FLAGS_STR"
if ! wait_stack "$MARK"; then
  tail -n +"$MARK" "$DLOG" | tail -20 >&2
  log "ROLLBACK: stack of $SHORT did not come up; restoring previous core/ and model"
  stop "$NPAT"; stop "$DPAT"; stop "$OPAT"; rm -f "$NATIVE_SOCK" "$UI_SOCK"
  rm -rf "$ROOT/core" && cp -R "$C/deploy_backup/core" "$ROOT/core"
  MARK=$(( $(wc -l < "$DLOG") + 1 ))
  launch_app "$OLD_MODEL" "$FLAGS_STR"
  wait_stack "$MARK" || true
  exit 1
fi
sleep 1.5

read_stack() { # sets NPID DPID OPID PARENTAGE TCC_LINE from the launch that wrote daemon.log after line $MARK
  NPID="$(pgrep -u "$UIDN" -f "$NPAT" | head -1 || true)"
  DPID="$(pgrep -u "$UIDN" -f "$DPAT" | head -1 || true)"
  OPID="$(pgrep -u "$UIDN" -f "$OPAT" | head -1 || true)"
  DPPID="$(ps -o ppid= -p "${DPID:-1}" | tr -d ' ')"; OPPID="$(ps -o ppid= -p "${OPID:-1}" | tr -d ' ')"
  if [ -z "$NPID" ] || [ "$DPPID" != "$NPID" ]; then
    echo "deploy: daemon $DPID is not a child of BipNative $NPID (ppid $DPPID): TCC would not be Bip.app's" >&2; exit 1
  fi
  PARENTAGE="daemon<-BipNative"; [ "$OPPID" = "$NPID" ] && PARENTAGE="$PARENTAGE,overlay<-BipNative"
  TCC_LINE="$(tail -n +"$MARK" "$DLOG" | grep -m1 '^\[tcc\] ' | cut -c7- || true)"; [ -n "$TCC_LINE" ] || TCC_LINE='{}'
}
read_stack
case "$TCC_LINE" in *'"ax_trusted": false'*|*'"post_event_trusted": false'*)
  log "WARN daemon-context TCC is not fully granted: $TCC_LINE";; esac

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

# G21: real captures in Bip.app's TCC context (outputs go to files: bash 3.2 vs heredocs inside $(...))
capture_probe() { # -> $C/capture_probe.json {"native": ok|fail|skip|error, "app", "window_id", "detail"}
  .venv/bin/python - "$ROOT" "$NATIVE_SOCK" > "$C/capture_probe.json" 2>/dev/null <<'PY' || echo '{"native": "error"}' > "$C/capture_probe.json"
import asyncio, json, sys
sys.path.insert(0, sys.argv[1])
from core.daemon import NativeUDSClient

async def main() -> None:
    c = NativeUDSClient(sys.argv[2])
    res = {"native": "skip", "detail": "no on-screen window of another app"}
    try:
        for app in (None, "Finder", "Terminal", "Notes", "Safari", "Google Chrome", "TextEdit"):
            try:  # snapshot is read-only (never activates an app)
                snap = await (c.snapshot(app=app, max_elements=1) if app else c.snapshot(max_elements=1))
            except Exception:
                continue
            wid = int(snap.get("window_id") or 0)
            if not wid or snap.get("bundle_id") == "dev.plovhack.bip":
                continue
            cap = await c.capture_window(wid, max_dimension=64, include_base64=False)
            good = bool(cap.get("ok")) and int(cap.get("width") or 0) > 0
            res = {"native": "ok" if good else "fail", "app": snap.get("front_app"), "window_id": wid,
                   "detail": str(cap.get("error") or "")[:160]}
            break
    finally:
        await c.close()
    print(json.dumps(res))

asyncio.run(main())
PY
}
capture_state() { # capture_probe.json + [tcc] screencapture_ok -> ok | fail | partial:...
  printf '%s' "$TCC_LINE" > "$C/capture_tcc.json"
  python3 - "$C/capture_probe.json" "$C/capture_tcc.json" > "$C/capture_state.txt" <<'PY'
import json, sys
def load(p):
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return {}
native = load(sys.argv[1]).get("native", "error")
shot = load(sys.argv[2]).get("screencapture_ok")
if native == "fail" or shot is False:
    print("fail")
elif native == "ok" and shot is True:
    print("ok")
else:
    print("partial:native=" + str(native) + ",screencapture=" + str(shot))
PY
  CAPTURE="$(cat "$C/capture_state.txt")"; CAPJ="$(cat "$C/capture_probe.json")"
}
capture_probe; capture_state
if [ "$CAPTURE" = "fail" ]; then
  log "WARN capture declined ($CAPJ; [tcc] $TCC_LINE): restarting the stack once (G21)"
  stop "$NPAT"; stop "$DPAT"; stop "$OPAT"; rm -f "$NATIVE_SOCK" "$UI_SOCK"
  MARK=$(( $(wc -l < "$DLOG") + 1 ))
  launch_app "$MODEL" "$FLAGS_STR"
  wait_stack "$MARK" || { echo "deploy: stack did not come back after the G21 capture restart" >&2; exit 1; }
  sleep 1.5
  read_stack
  capture_probe; capture_state
  [ "$CAPTURE" = "fail" ] && log "WARN capture=fail persists after one restart: screenshots and vision are dead ($CAPJ)"
fi
log "capture=$CAPTURE $CAPJ"
MIC_STATUS="$(printf '%s' "$TCC_LINE" | python3 -c 'import json, sys
try:
    print(json.load(sys.stdin).get("mic_status") or "unknown")
except ValueError:
    print("unknown")')"

# 17176 08:49: two voice-on deploys stamped DEPLOYED with smoke_total_ms null (daemon blocked in Pa_OpenStream on the
# unanswered mic prompt). The verdict goes INTO the records (verify=fail), so they never read as a success, and the
# same-sha no-op only trusts a verify=ok stamp.
case "$VERIFY" in *'"accessibility": true'*'"smoke_total_ms": '[0-9]*) VERIFY_STATE=ok;; *) VERIFY_STATE=fail;; esac
python3 - "$ROOT/DEPLOYED.json" "$SHA" "$SUBJECT" "$MODEL" "$DPID" "$NPID" "$OPID" "$AUTH" "$VERIFY" "$FLAGS_STR" "$GATED" "$PARENTAGE" "$TCC_LINE" "$ENTS" "$CAPTURE" "$CAPJ" "$VERIFY_STATE" <<'PY'
import json, sys, time
p, sha, subj, model, d, n, o, auth, verify, flags, gated, parentage, tcc, ents, capture, capj, vstate = sys.argv[1:]
try:
    capj_v = json.loads(capj)
except ValueError:
    capj_v = {"raw": capj}
try:
    tcc_v = json.loads(tcc)
except ValueError:
    tcc_v = {"raw": tcc}
try:
    v = json.loads(verify)
except ValueError:
    v = {"raw": verify}
rec = {"sha": sha, "subject": subj, "deployed_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "model": model,
       "daemon_flags": flags.split(), "pids": {"daemon": d, "bipnative": n, "overlay": o},
       "bip_app_authority": auth, "entitlements": [e for e in ents.split(",") if e], "verify": v,
       "capture": {"state": capture, "native": capj_v}, "verify_state": vstate, "gate": gated, "parentage": parentage, "daemon_tcc": tcc_v,
       "responsible_process": "Bip.app (dev.plovhack.bip): daemon is a child of BipNative launched by LaunchServices",
       "launch": "app mode (Bip.app spawns daemon + overlay)", "daemon_log": "~/Library/Caches/Bip/daemon.log"}
open(p, "w").write(json.dumps(rec, indent=2) + "\n")
PY
CDHASH="$(codesign -dvvv /Applications/Bip.app 2>&1 | awk -F= '/^CDHash=/{h=$2} END{print h}')"
TCC_SHORT="$(printf '%s' "$TCC_LINE" | python3 -c 'import json,sys
try: d=json.load(sys.stdin)
except ValueError: d={}
print(",".join(f"{k}={d.get(k)}" for k in ("ax_trusted","post_event_trusted","screen_capture_trusted","screencapture_ok","mic_status")))')"
printf 'sha=%s at=%s model=%s bipnative_cdhash=%s daemon_pid=%s gate=%s launch=app-mode responsible=Bip.app flags=%s ents=%s capture=%s verify=%s tcc=%s subject=%s\n' \
  "$SHA" "$(date '+%FT%T%z')" "$MODEL" "$CDHASH" "$DPID" "$GATED" "${FLAGS_STR// /,}" "${ENTS:-none}" "$CAPTURE" "$VERIFY_STATE" "$TCC_SHORT" "$SUBJECT" > "$ROOT/DEPLOYED"
echo "$(date '+%F %T') $SHORT gate=$GATED $PARENTAGE capture=$CAPTURE verify=$VERIFY_STATE model=$MODEL daemon=$DPID native=$NPID overlay=$OPID verify=$VERIFY" >> "$C/deploy.log"

log "[8/8] RUNNING ON MBP: $SHORT \"$SUBJECT\""
ps -o pid=,lstart=,command= -p "${DPID:-1}","${NPID:-1}","${OPID:-1}" | cut -c1-200 | sed 's/^/  /'
if [ "$WARMUP" = 1 ]; then  # G42: show the per-app results as Andrii answers the prompts (at most 10 min)
  log "WARMUP: answer every \"Bip wants access to control ...\" prompt on mbp now"
  for _ in $(seq 1 600); do tail -n +"$WMARK" "$WLOG" | grep -q '\[tcc-warmup\] summary' && break; sleep 1; done
  tail -n +"$WMARK" "$WLOG" | grep '\[tcc-warmup\]' | tail -n 12 | sed 's/^/  /' || true
fi
FAIL=0
if [ "$VERIFY_STATE" = fail ]; then
  echo "################################################################################" >&2
  echo "deploy: SMOKE FAILED (daemon not answering)" >&2
  echo "        the text-command smoke got no reply: $VERIFY" >&2
  echo "        DEPLOYED, DEPLOYED.json and deploy.log say verify=fail: this build is NOT verified." >&2
  FAIL=1
fi
if [ "$MIC_ON" = 1 ] && [ "$MIC_STATUS" != "authorized" ]; then
  [ "$FAIL" = 1 ] || echo "################################################################################" >&2
  echo "deploy: MIC NOT AUTHORIZED for Bip.app (mic_status=$MIC_STATUS)." >&2
  case "$MIC_STATUS" in
    not_determined)
      echo "        The daemon is waiting on the 'Bip would like to access the microphone' prompt on mbp (it opens the" >&2
      echo "        mic at start and blocks until the prompt is answered). Click Allow: it then continues by itself." >&2
      echo "        Do NOT redeploy or relaunch Bip.app before that: a relaunch hits the same wait." >&2;;
    *) echo "        System Settings > Privacy & Security > Microphone: turn Bip ON, then rerun with --stage --force." >&2;;
  esac
  FAIL=1
fi
[ "$FAIL" = 1 ] && echo "################################################################################" >&2
[ "$FAIL" = 0 ] && exit 0
exit 1
REMOTE
log "done: ${HOST} runs ${SHORT} (record: ${RROOT}/DEPLOYED.json)"
