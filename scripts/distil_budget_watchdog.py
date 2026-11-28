#!/usr/bin/env python3
"""Multi-account Distil Labs budget & job watchdog.

Checks all configured Distil Labs accounts (SSH host profiles, local XDG config dirs,
or REST API keys loaded from Keychain via `kc`), computes spend deltas against the
starting cap, lists active jobs, writes `runs/distil_budget.json`, and prints
status lines only on change or warning thresholds (ideal for `monitor` every 5 min).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import subprocess
import sys
import time
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "runs" / "distil_budget.json"
DEFAULT_ACCOUNTS_FILE = ROOT / "runs" / "distil_accounts.json"


def _run_distil_cmd(cmd: list[str], env: dict[str, str] | None = None, timeout: int = 20) -> dict[str, Any]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            env=env,
            timeout=timeout,
            shell=False,
            check=False,
        )
    except Exception as exc:
        return {"_error": str(exc)}
    if proc.returncode != 0:
        return {"_error": (proc.stderr or proc.stdout).strip()[:200]}
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"_raw": proc.stdout.strip()[:200]}


def poll_account(acct: dict[str, Any]) -> dict[str, Any]:
    name = acct["name"]
    mode = acct.get("mode", "local")
    if mode == "ssh":
        host = acct["host"]
        remote_prefix = 'export PATH="/opt/homebrew/bin:$HOME/.local/bin:$PATH"; '
        bal = _run_distil_cmd(["ssh", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes", host, remote_prefix + "distil billing balance --output json"])
        slms = _run_distil_cmd(["ssh", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes", host, remote_prefix + "distil slm list --output json"])
        ds = _run_distil_cmd(["ssh", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes", host, remote_prefix + "distil dataset list --output json"])
    elif mode == "xdg":
        env = dict(os.environ)
        env["XDG_CONFIG_HOME"] = acct["xdg_config_home"]
        bal = _run_distil_cmd(["distil", "billing", "balance", "--output", "json"], env=env)
        slms = _run_distil_cmd(["distil", "slm", "list", "--output", "json"], env=env)
        ds = _run_distil_cmd(["distil", "dataset", "list", "--output", "json"], env=env)
    else:
        bal = _run_distil_cmd(["distil", "billing", "balance", "--output", "json"])
        slms = _run_distil_cmd(["distil", "slm", "list", "--output", "json"])
        ds = _run_distil_cmd(["distil", "dataset", "list", "--output", "json"])

    balance_usd = None
    if isinstance(bal, dict) and "balance" in bal and isinstance(bal["balance"], dict):
        balance_usd = float(bal["balance"].get("usd", 0.0))
    elif isinstance(bal, dict) and "balance_cents" in bal:
        balance_usd = float(bal["balance_cents"]) / 100.0

    active_jobs: list[str] = []
    for kind, payload in (("slm", slms), ("dataset", ds)):
        items = payload if isinstance(payload, list) else payload.get("items", []) if isinstance(payload, dict) else []
        for item in items:
            if isinstance(item, dict):
                st = str(item.get("status", "")).upper()
                if st and st not in {"JOB_SUCCESS", "JOB_FAILED", "JOB_CANCELLED", "READY", "COMPLETED", "FAILED", "CANCELLED"}:
                    active_jobs.append(f"{kind}:{item.get('id', '?')}={st}")

    return {
        "name": name,
        "starting_usd": float(acct.get("starting_usd", 200.0)),
        "balance_usd": balance_usd,
        "spent_usd": round(float(acct.get("starting_usd", 200.0)) - balance_usd, 2) if balance_usd is not None else None,
        "active_jobs": active_jobs,
        "error": bal.get("_error") if isinstance(bal, dict) else None,
    }


def load_accounts(path: pathlib.Path) -> list[dict[str, Any]]:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    # Default: poll the authenticated demo MacBook Pro (`mbp`)
    return [{"name": "acct1-mbp", "mode": "ssh", "host": "mbp", "starting_usd": 200.0}]


def snapshot(accounts: list[dict[str, Any]], warn_spend_usd: float, hard_cap_usd: float) -> dict[str, Any]:
    rows = [poll_account(a) for a in accounts]
    total_bal = round(sum(r["balance_usd"] for r in rows if r["balance_usd"] is not None), 2)
    total_spent = round(sum(r["spent_usd"] for r in rows if r["spent_usd"] is not None), 2)
    total_active = sum(len(r["active_jobs"]) for r in rows)
    alert = None
    if total_spent >= hard_cap_usd:
        alert = f"HARD_CAP_REACHED (${total_spent:.2f} >= ${hard_cap_usd:.2f})"
    elif total_spent >= warn_spend_usd:
        alert = f"WARN_SPEND (${total_spent:.2f} >= ${warn_spend_usd:.2f})"
    return {
        "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "total_balance_usd": total_bal,
        "total_spent_usd": total_spent,
        "total_active_jobs": total_active,
        "alert": alert,
        "accounts": rows,
    }


def format_line(snap: dict[str, Any]) -> str:
    parts = [f"{a['name']}=${a['balance_usd']:.2f}({len(a['active_jobs'])} active)" if a["balance_usd"] is not None else f"{a['name']}=ERR" for a in snap["accounts"]]
    prefix = f"[ALERT:{snap['alert']}] " if snap["alert"] else ""
    return f"{prefix}distil_budget {snap['checked_at']} | spent=${snap['total_spent_usd']:.2f} rem=${snap['total_balance_usd']:.2f} active={snap['total_active_jobs']} | " + " ".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--accounts", type=pathlib.Path, default=DEFAULT_ACCOUNTS_FILE)
    parser.add_argument("--interval", type=int, default=300, help="Polling interval in seconds (default 300 = 5 min)")
    parser.add_argument("--warn-usd", type=float, default=150.0)
    parser.add_argument("--cap-usd", type=float, default=350.0)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()

    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    last_sig = ""
    while True:
        accounts = load_accounts(args.accounts)
        snap = snapshot(accounts, args.warn_usd, args.cap_usd)
        STATE_FILE.write_text(json.dumps(snap, indent=2) + "\n", encoding="utf-8")
        sig = json.dumps({"bal": snap["total_balance_usd"], "act": snap["total_active_jobs"], "alert": snap["alert"]}, sort_keys=True)
        if args.once or sig != last_sig or snap["alert"]:
            print(format_line(snap), flush=True)
            last_sig = sig
        if args.once:
            return 0
        time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())
