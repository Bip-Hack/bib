"""Loopback guard (DNS rebinding, cross-site writes and WebSockets) and the 2FA settings guard."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import local_guard
import server
import settings_store as settings_module
from cloud_brain import CloudBrainClient
from vonage_2fa import Vonage2FAGate

LOOPBACK = "http://127.0.0.1:8765"
BUDDY_UI = "http://127.0.0.1:5173"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("VONAGE_API_KEY", raising=False)
    monkeypatch.setattr(local_guard, "ALLOW_NULL_ORIGIN", False)
    monkeypatch.setattr(server, "settings_store", server.EngineSettingsStore())
    monkeypatch.setattr(server, "cloud_brain", CloudBrainClient())
    monkeypatch.setattr(server, "twofa_gate", Vonage2FAGate())
    monkeypatch.setattr(
        server,
        "telemetry_store",
        server.TelemetryStore(db_dir=tmp_path / "guard_db", database="plov_test_guard", force_sqlite=True),
    )
    monkeypatch.setattr(server.voice_daemon, "enabled", False)
    # Real loopback Host, as the Swift app, the Windows shell and buddy-ui send it.
    with TestClient(server.app, base_url=LOOPBACK) as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# Host / Origin rules
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("host", ["127.0.0.1:8765", "localhost:8765", "[::1]:8765", "127.0.0.1", "LOCALHOST:8765"])
def test_loopback_hosts_pass(host: str) -> None:
    assert local_guard.host_allowed(host)


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8765", "127.0.0.1.evil.example", "0.0.0.0:8765", "", None])
def test_rebinding_hosts_fail(host: str | None) -> None:
    assert not local_guard.host_allowed(host)


@pytest.mark.parametrize(
    "origin",
    [None, BUDDY_UI, "http://localhost:5173", "http://127.0.0.1:4173", "http://[::1]:5173", "http://127.0.0.1"],
)
def test_client_origins_pass(origin: str | None) -> None:
    assert local_guard.origin_allowed(origin)


@pytest.mark.parametrize(
    "origin",
    ["https://evil.example", "http://127.0.0.1.evil.example", "http://localhost.evil.example:5173", "file://", ""],
)
def test_foreign_origins_fail(origin: str) -> None:
    assert not local_guard.origin_allowed(origin)


def test_null_origin_follows_platform_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(local_guard, "ALLOW_NULL_ORIGIN", False)
    assert not local_guard.origin_allowed("null")
    monkeypatch.setattr(local_guard, "ALLOW_NULL_ORIGIN", True)
    assert local_guard.origin_allowed("null")


def test_duplicate_host_or_origin_headers_are_rejected() -> None:
    two_hosts = {"type": "http", "method": "GET", "headers": [(b"host", b"127.0.0.1:8765"), (b"host", b"evil.example")]}
    assert local_guard.rejection_reason(two_hosts) == "host_not_loopback"
    two_origins = {
        "type": "http",
        "method": "POST",
        "headers": [(b"host", b"127.0.0.1:8765"), (b"origin", BUDDY_UI.encode()), (b"origin", b"https://evil.example")],
    }
    assert local_guard.rejection_reason(two_origins) == "origin_not_allowed"


# ---------------------------------------------------------------------------
# Middleware on the real app
# ---------------------------------------------------------------------------


def test_dns_rebinding_host_is_refused_even_for_reads(client: TestClient) -> None:
    resp = client.get("/api/settings", headers={"host": "rebind.evil.example:8765"})
    assert resp.status_code == 403
    assert "host_not_loopback" in resp.json()["detail"]


def test_native_and_buddy_ui_writes_pass(client: TestClient) -> None:
    assert client.post("/api/settings", json={"dry_run": True}).status_code == 200
    assert client.post("/api/settings", json={"dry_run": False}, headers={"origin": BUDDY_UI}).status_code == 200


@pytest.mark.parametrize("origin", ["https://evil.example", "null"])
def test_cross_site_writes_are_refused(client: TestClient, origin: str) -> None:
    headers = {"origin": origin}
    settings = client.post("/api/settings", json={"vonage_phone": "+12025550199"}, headers=headers)
    assert settings.status_code == 403
    assert server.settings_store.vonage_phone == ""

    key_swap = client.post("/api/cloud/key", json={"provider": "anthropic", "api_key": "attacker-key"}, headers=headers)
    assert key_swap.status_code == 403
    assert server.cloud_brain.get_status()["has_anthropic_key"] is False

    # A plain cross-site form post needs no CORS preflight, so the guard is what stops it.
    form = client.post("/api/settings", content=b"dry_run=true", headers={**headers, "content-type": "application/x-www-form-urlencoded"})
    assert form.status_code == 403
    assert client.delete("/api/cloud/key?provider=anthropic", headers=headers).status_code == 403


def test_cross_site_websocket_is_refused(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect) as refused:
        with client.websocket_connect("/ws", headers={"origin": "https://evil.example"}):
            pass
    assert refused.value.code == 1008

    with client.websocket_connect("/ws", headers={"origin": BUDDY_UI}) as ws:
        assert ws.receive_json()["type"] == "connected"
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "connected"


def test_cors_no_longer_trusts_null_origin_on_macos(client: TestClient) -> None:
    if local_guard.ALLOW_NULL_ORIGIN or server.ALLOW_NULL_ORIGIN:
        pytest.skip("Windows keeps Origin null for the pywebview panel")
    resp = client.get("/api/settings", headers={"origin": "null"})
    assert resp.status_code == 200
    assert "access-control-allow-origin" not in resp.headers


# ---------------------------------------------------------------------------
# 2FA settings guard
# ---------------------------------------------------------------------------


def test_phone_stays_editable_while_typing_then_locks() -> None:
    store = server.EngineSettingsStore()
    store.update({"vonage_phone": "+1"})  # first sync after engine start
    assert store.changes_needing_2fa({"vonage_phone": "+120"}) == []
    store.update({"vonage_phone": "+12025550101"})
    later = store._phone_changed_at + settings_module.PHONE_EDIT_GRACE_SEC + 1
    assert store.changes_needing_2fa({"vonage_phone": "+12025550199"}, now=later) == ["vonage_phone"]
    assert store.changes_needing_2fa({"vonage_phone": ""}, now=later) == ["vonage_phone"]
    assert store.changes_needing_2fa({"vonage_phone": " +12025550101 "}, now=later) == []


def test_env_fallback_number_counts_as_already_set() -> None:
    store = server.EngineSettingsStore()
    store.update({"vonage_phone": ""})  # first sync: the app has no phone, the env number is in use
    later = store._phone_changed_at + settings_module.PHONE_EDIT_GRACE_SEC + 1
    env_phone = "+12025550150"
    assert store.changes_needing_2fa({"vonage_phone": "+12025550199"}, env_phone=env_phone, now=later) == ["vonage_phone"]
    assert store.changes_needing_2fa({"vonage_phone": ""}, env_phone=env_phone, now=later) == []
    assert store.changes_needing_2fa({"vonage_phone": env_phone}, env_phone=env_phone, now=later) == []

    # Writing the env number itself keeps the target, so it must not reopen the edit window.
    store.update({"vonage_phone": env_phone}, env_phone=env_phone)
    assert store._phone_changed_at + settings_module.PHONE_EDIT_GRACE_SEC + 1 == later
    assert store.changes_needing_2fa({"vonage_phone": "+12025550199"}, env_phone=env_phone, now=later) == ["vonage_phone"]


def test_first_sync_is_trusted_and_strengthening_never_needs_2fa() -> None:
    store = server.EngineSettingsStore()
    assert store.changes_needing_2fa({"approval_policy": "risky_only"}) == []
    store.update({"approval_policy": "risky_only"})
    assert store.changes_needing_2fa({"approval_policy": "always"}) == []
    store.update({"approval_policy": "always"})
    assert store.changes_needing_2fa({"approval_policy": "risky_only"}) == ["approval_policy"]


def test_settings_guard_needs_fresh_verified_2fa(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    phone_a, phone_b = "+12025550101", "+12025550102"
    first = client.post("/api/settings", json={"vonage_phone": phone_a, "approval_policy": "always"}).json()
    assert first["requires_2fa"] == []
    assert server.twofa_gate.target_number == phone_a

    monkeypatch.setattr(settings_module, "PHONE_EDIT_GRACE_SEC", -1.0)

    # A local process re-points the phone and loosens approvals: both ignored, the rest applies.
    blocked = client.post(
        "/api/settings",
        json={"vonage_phone": phone_b, "approval_policy": "risky_only", "dry_run": True},
    ).json()
    assert blocked["requires_2fa"] == ["vonage_phone", "approval_policy"]
    assert blocked["settings"]["dry_run"] is True
    assert blocked["settings"]["approval_policy"] == "always"
    assert server.settings_store.vonage_phone == phone_a
    assert server.twofa_gate.target_number == phone_a

    # The app's routine full-payload push with unchanged values passes untouched.
    assert client.post("/api/settings", json={"vonage_phone": phone_a, "approval_policy": "always"}).json()["requires_2fa"] == []

    # An unverified request id does not unlock anything.
    # A code verified for another purpose (an approval, whose id is broadcast on /ws) does not count.
    approval = client.post("/api/2fa/start", json={"action_id": "act-trash", "reason": "empty trash", "channel": "silent_demo"}).json()
    assert client.post("/api/2fa/verify", json={"request_id": approval["request_id"], "code": approval["sandbox_hint"]}).json()["verified"]
    cross_purpose = client.post("/api/settings", json={"vonage_phone": phone_b, "twofa_request_id": approval["request_id"]}).json()
    assert cross_purpose["requires_2fa"] == ["vonage_phone"]

    start = client.post("/api/2fa/start", json={"action_id": "settings_change", "reason": "change 2FA phone", "channel": "silent_demo"}).json()
    unverified = client.post("/api/settings", json={"vonage_phone": phone_b, "twofa_request_id": start["request_id"]}).json()
    assert unverified["requires_2fa"] == ["vonage_phone"]

    assert client.post("/api/2fa/verify", json={"request_id": start["request_id"], "code": start["sandbox_hint"]}).json()["verified"]
    allowed = client.post(
        "/api/settings",
        json={"vonage_phone": phone_b, "approval_policy": "risky_only", "twofa_request_id": start["request_id"]},
    ).json()
    assert allowed["requires_2fa"] == []
    assert allowed["settings"]["approval_policy"] == "risky_only"
    assert server.twofa_gate.target_number == phone_b

    # The verification is single-use.
    replay = client.post("/api/settings", json={"vonage_phone": phone_a, "twofa_request_id": start["request_id"]}).json()
    assert replay["requires_2fa"] == ["vonage_phone"]
    assert server.settings_store.vonage_phone == phone_b
