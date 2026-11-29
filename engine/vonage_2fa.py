"""Vonage Verify v2 2FA Safety Gate for high-risk destructive desktop actions.

- Live mode: calls Vonage Verify v2 REST API (`https://api.nexmo.com/v2/verify`)
  with Basic auth (`VONAGE_API_KEY`, `VONAGE_API_SECRET`) and target number
  (`VONAGE_TEST_NUMBER`, falling back to `VONAGE_DEMO_PHONE`).
- Offline / Sandbox fallback: generates a one-time 6-digit demo verification code,
  logs it to the engine console, and includes `sandbox_hint` ONLY when
  `VONAGE_API_KEY` is unset so the full 2FA flow remains testable in Airplane Mode.
"""

from __future__ import annotations

import hmac
import os
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Any, Literal

import httpx

VONAGE_VERIFY_URL = "https://api.nexmo.com/v2/verify"
DEFAULT_CHALLENGE_TTL_SEC = 300
MAX_VERIFY_ATTEMPTS = 5
# action_id a /api/2fa/start call must use for its code to authorize a guarded settings change.
SETTINGS_CHANGE_ACTION_ID = "settings_change"

TwoFAChannel = Literal["sms", "silent_demo"]


@dataclass
class PendingVerification:
    request_id: str
    action_id: str
    reason: str
    channel: str
    provider: str
    sandbox_mode: bool
    demo_code: str | None
    created_at: float
    expires_at: float
    prompt: str = ""
    action: str = ""
    attempts: int = 0
    verified: bool = False


class Vonage2FAGate:
    """Vonage Verify v2 client with automatic offline sandbox fallback."""

    def __init__(self, *, ttl_sec: int = DEFAULT_CHALLENGE_TTL_SEC) -> None:
        self._ttl_sec = ttl_sec
        self._pending: dict[str, PendingVerification] = {}
        self._verified_requests: dict[str, float] = {}
        self._verified_action_ids: dict[str, str] = {}
        self._runtime_phone: str = ""

    def set_target_number(self, phone: str) -> None:
        """Set optional runtime 2FA phone number from Settings (kept in memory only)."""
        self._runtime_phone = (phone or "").strip()

    @property
    def api_key(self) -> str:
        return os.environ.get("VONAGE_API_KEY", "").strip()

    @property
    def api_secret(self) -> str:
        return os.environ.get("VONAGE_API_SECRET", "").strip()

    @property
    def env_target_number(self) -> str:
        """Number from the environment, used whenever Settings has no phone."""
        return os.environ.get("VONAGE_TEST_NUMBER", "").strip() or os.environ.get("VONAGE_DEMO_PHONE", "").strip()

    @property
    def target_number(self) -> str:
        return self._runtime_phone or self.env_target_number

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_secret and self.target_number)

    def get_status(self) -> dict[str, Any]:
        return {
            "provider": "vonage_verify_v2" if self.is_configured else "vonage_sandbox",
            "configured": self.is_configured,
            "sandbox_mode": not self.is_configured,
            "pending_challenges": len(self._pending),
        }

    def is_request_verified(self, request_id: str | None) -> bool:
        if not request_id:
            return False
        ts = self._verified_requests.get(request_id)
        if ts is None:
            return False
        if time.time() - ts > self._ttl_sec:
            self._verified_requests.pop(request_id, None)
            return False
        return True

    def consume_verified_request(self, request_id: str | None, *, action_id: str) -> bool:
        """Use up a fresh request verified for `action_id`, once.

        Binding the purpose matters: request ids of action approvals are broadcast on /ws.
        """
        if not self.is_request_verified(request_id) or self._verified_action_ids.get(str(request_id)) != action_id:
            return False
        self._verified_requests.pop(str(request_id), None)
        self._verified_action_ids.pop(str(request_id), None)
        return True

    def _prune_expired(self) -> None:
        now = time.time()
        expired = [rid for rid, item in self._pending.items() if item.expires_at < now]
        for rid in expired:
            self._pending.pop(rid, None)

    async def start_verification(
        self,
        *,
        action_id: str,
        reason: str,
        channel: TwoFAChannel = "sms",
        prompt: str = "",
        action: str = "",
        client: httpx.AsyncClient | None = None,
    ) -> dict[str, Any]:
        self._prune_expired()
        now = time.time()
        api_key = self.api_key
        api_secret = self.api_secret
        phone = self.target_number

        fallback_reason: str | None = None
        if channel == "sms" and api_key and api_secret and phone:
            owns_client = client is None
            http = client or httpx.AsyncClient(timeout=10.0)
            try:
                resp = await http.post(
                    VONAGE_VERIFY_URL,
                    auth=(api_key, api_secret),
                    json={
                        "brand": "Bib",
                        "workflow": [{"channel": "sms", "to": phone}],
                    },
                    headers={"Accept": "application/json"},
                    timeout=10.0,
                )
                if resp.status_code in (200, 202):
                    body = resp.json()
                    request_id = str(body.get("request_id") or "")
                    if request_id:
                        self._pending[request_id] = PendingVerification(
                            request_id=request_id,
                            action_id=action_id,
                            reason=reason,
                            channel="sms",
                            provider="vonage_verify_v2",
                            sandbox_mode=False,
                            demo_code=None,
                            created_at=now,
                            expires_at=now + self._ttl_sec,
                            prompt=prompt,
                            action=action,
                        )
                        return {
                            "ok": True,
                            "request_id": request_id,
                            "action_id": action_id,
                            "provider": "vonage_verify_v2",
                            "sandbox_mode": False,
                            "channel": "sms",
                            "expires_in_sec": self._ttl_sec,
                        }
                fallback_reason = f"vonage_http_{resp.status_code}"
            except Exception as exc:
                fallback_reason = f"vonage_offline_fallback: {exc}"
            finally:
                if owns_client:
                    await http.aclose()

        # Sandbox / Airplane Mode fallback
        request_id = f"sandbox-{uuid.uuid4().hex[:12]}"
        demo_code = f"{secrets.randbelow(900000) + 100000}"
        provider = "vonage_sandbox_fallback" if fallback_reason else "vonage_sandbox"

        self._pending[request_id] = PendingVerification(
            request_id=request_id,
            action_id=action_id,
            reason=reason,
            channel=channel,
            provider=provider,
            sandbox_mode=True,
            demo_code=demo_code,
            created_at=now,
            expires_at=now + self._ttl_sec,
            prompt=prompt,
            action=action,
        )
        print(
            f"[plov-2fa] SANDBOX 2FA CODE for action={action_id} "
            f"request_id={request_id}: {demo_code} (reason: {reason})"
        )

        result: dict[str, Any] = {
            "ok": True,
            "request_id": request_id,
            "action_id": action_id,
            "provider": provider,
            "sandbox_mode": True,
            "channel": channel,
            "expires_in_sec": self._ttl_sec,
        }
        # Only expose sandbox_hint when VONAGE_API_KEY is unset (strict demo-mode gate).
        if not api_key:
            result["sandbox_hint"] = demo_code
        if fallback_reason:
            result["fallback_reason"] = fallback_reason
        return result

    async def verify_code(
        self,
        *,
        request_id: str,
        code: str,
        client: httpx.AsyncClient | None = None,
    ) -> dict[str, Any]:
        self._prune_expired()
        pending = self._pending.get(request_id)
        if pending is None:
            return {
                "ok": True,
                "verified": False,
                "request_id": request_id,
                "action_id": "",
                "provider": "vonage_verify_v2" if self.is_configured else "vonage_sandbox",
                "sandbox_mode": not self.is_configured,
                "reason": "unknown_or_expired_request",
                "prompt": "",
                "action": "",
                "message": "Verification request not found or expired.",
            }

        if pending.attempts >= MAX_VERIFY_ATTEMPTS:
            self._pending.pop(request_id, None)
            return {
                "ok": True,
                "verified": False,
                "request_id": request_id,
                "action_id": pending.action_id,
                "provider": pending.provider,
                "sandbox_mode": pending.sandbox_mode,
                "reason": pending.reason,
                "prompt": pending.prompt,
                "action": pending.action,
                "message": "Maximum verification attempts exceeded.",
            }

        pending.attempts += 1
        submitted = code.strip()
        verified = False
        message = "Invalid verification code."

        if pending.sandbox_mode:
            expected = pending.demo_code or ""
            verified = bool(expected) and hmac.compare_digest(submitted, expected)
            message = "2FA approved (sandbox)." if verified else "Invalid sandbox 2FA code."
        else:
            owns_client = client is None
            http = client or httpx.AsyncClient(timeout=10.0)
            try:
                resp = await http.post(
                    f"{VONAGE_VERIFY_URL}/{request_id}",
                    auth=(self.api_key, self.api_secret),
                    json={"code": submitted},
                    headers={"Accept": "application/json"},
                    timeout=10.0,
                )
                if resp.status_code == 200:
                    verified = True
                    message = "2FA approved via Vonage Verify v2."
                else:
                    message = f"Vonage Verify v2 rejected code (HTTP {resp.status_code})."
            except Exception as exc:
                message = f"Vonage Verify v2 check unreachable: {exc}"
            finally:
                if owns_client:
                    await http.aclose()

        if verified:
            pending.verified = True
            self._verified_requests[request_id] = time.time()
            self._verified_action_ids[request_id] = pending.action_id
            self._pending.pop(request_id, None)

        return {
            "ok": True,
            "verified": verified,
            "request_id": request_id,
            "action_id": pending.action_id,
            "provider": pending.provider,
            "sandbox_mode": pending.sandbox_mode,
            "reason": pending.reason,
            "prompt": pending.prompt,
            "action": pending.action,
            "message": message,
        }
