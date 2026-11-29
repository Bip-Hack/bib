"""Live fixes 29.11: no thinking before chat answers or agent plans; click lookup reads the user's Chrome by pid."""
import asyncio

from core import agent_mode, chat_brain, ui_intents
from core.daemon import NativeUDSClient


def test_thinking_is_off_for_live_answers_and_plans():
    assert chat_brain.THINK_BUDGET == 0
    assert agent_mode.PLAN_THINK_BUDGET == 0


def test_click_resnapshot_reads_enough_elements_for_web_pages():
    assert ui_intents.RESNAPSHOT_MAX_ELEMENTS >= 200


def test_snapshot_passes_pid_to_bipnative():
    client = NativeUDSClient.__new__(NativeUDSClient)
    seen = {}

    async def fake_call(method, params, timeout=None):
        seen.update(method=method, params=params, timeout=timeout)
        return {"ok": True}

    client.call = fake_call  # type: ignore[method-assign]
    asyncio.run(client.snapshot(goal="get notion free", max_elements=200, timeout=1.6, pid=1351))
    assert seen["method"] == "snapshot"
    assert seen["params"] == {"max_elements": 200, "pid": 1351, "goal": "get notion free"}
    asyncio.run(client.snapshot(app="Finder", max_elements=40))
    assert "pid" not in seen["params"] and seen["params"]["app"] == "Finder"
