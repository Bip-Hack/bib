"""core.quick_ops: Notes typing into the BODY, new notes via the UI, folders, "try again" (Worker F, v1.0.4)."""

from __future__ import annotations

import pathlib
from typing import Any

import pytest

from core import quick_ops as qo

# ---------------------------------------------------------------- fakes


class FakeNotesNative:
    """A tiny model of Notes as BipNative sees it: a notes list (empty-title AXCells) and an editor body."""

    def __init__(self, *, front: str = "Notes", body: str | None = "", list_focus: bool = True,
                 body_in_snapshot: bool = True) -> None:
        self.front = front
        self.notes: list[str] = [] if body is None else [body]
        self.current: int | None = None if body is None else 0
        self.list_focus = list_focus
        self.body_in_snapshot = body_in_snapshot
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.snapshots = 0

    def _elements(self) -> list[dict[str, Any]]:
        els: list[dict[str, Any]] = [
            {"ref": "e1", "role": "AXTable", "label": "My Notes as List", "focused": self.list_focus},
        ]
        for i, _ in enumerate(self.notes):
            els.append({"ref": f"e{2 + i}", "role": "AXCell", "label": "", "focused": self.list_focus})
        els.append({"ref": "e90", "role": "AXSearchField", "label": "Search", "focused": False})
        if self.current is not None and self.body_in_snapshot:
            els.append({"ref": "e99", "role": "AXTextArea", "label": "", "value": self.notes[self.current],
                        "focused": not self.list_focus, "target_rect": {"x": 400, "y": 100, "w": 600, "h": 700}})
        return els

    async def snapshot(self, app: str | None = None, goal: str | None = None, max_elements: int = 40,
                       *, timeout: float | None = None) -> dict[str, Any]:
        self.snapshots += 1
        return {"ok": True, "snapshot_id": f"snap_{self.snapshots}", "front_app": self.front,
                "elements": self._elements()}

    async def execute_tool(self, tool: str, args: dict[str, Any], snapshot_id: str | None = None) -> dict[str, Any]:
        self.calls.append((tool, dict(args)))
        if tool == "open_app":
            self.front = args["app"]
            return {"ok": True}
        if tool == "press_keys" and args["keys"] == "cmd+n" and self.front == "Notes":
            self.notes.append("")
            self.current = len(self.notes) - 1
            self.list_focus = False
            return {"ok": True}
        if tool == "type_text":
            if args["ref"] != "e99":
                return {"ok": True, "detail": "typed into a list cell"}  # the bug: lands nowhere useful
            self.notes[self.current] += args["text"]  # type: ignore[index]
            self.list_focus = False
            return {"ok": True, "data": {"verified": True}}
        if tool == "type_raw":
            if self.current is not None and not self.list_focus:
                self.notes[self.current] += args["text"]
            return {"ok": True}
        return {"ok": True}

    def tools(self) -> list[str]:
        return [c[0] for c in self.calls]


class FakeTrace:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def record(self, event_type: str, payload: dict[str, Any]) -> None:
        self.events.append((event_type, dict(payload)))


class FakeIPC:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def broadcast(self, event: dict[str, Any]) -> None:
        self.events.append(dict(event))


class FakeEpisodic:
    def __init__(self) -> None:
        self.created: list[tuple[str, str]] = []
        self.actions: list[tuple[str, str, dict[str, Any]]] = []
        self.recent_actions: list[dict[str, Any]] = []

    def record_created_file(self, path: Any, kind: str = "file") -> None:
        self.created.append((str(path), kind))

    def record_action(self, kind: str, summary: str, data: dict[str, Any]) -> None:
        self.actions.append((kind, summary, data))


class FakeDaemon:
    def __init__(self, native: FakeNotesNative | None = None) -> None:
        self.native_client = native or FakeNotesNative()
        self.spoken: list[str] = []
        self.trace = FakeTrace()
        self.ipc = FakeIPC()
        self.episodic = FakeEpisodic()

    async def _speak_line(self, text: str, *, emit_speaking: bool = True) -> float:
        self.spoken.append(text)
        return 1.0


@pytest.fixture(autouse=True)
def _fast(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> pathlib.Path:
    async def _no_sleep(sec: float) -> None:
        return None

    monkeypatch.setattr(qo, "_sleep", _no_sleep)
    home = tmp_path / "home"
    for d in ("Desktop", "Downloads", "Documents", "Projects"):
        (home / d).mkdir(parents=True)
    monkeypatch.setattr(qo, "HOME", home)
    monkeypatch.setattr(qo, "FINDER_RESOLVER", lambda: None)
    monkeypatch.setattr(qo, "REVEALER", lambda p: True)
    return home


async def run(d: FakeDaemon, utt: str, front: str = "Notes", title: str = "") -> dict | None:
    return await qo.try_quick_op(utt, {"front_app": front, "window_title": title}, d)


# ---------------------------------------------------------------- Notes typing


async def test_type_in_notes_with_list_selected_opens_new_note_and_types_into_body() -> None:
    native = FakeNotesNative(body="Old note", list_focus=True)
    d = FakeDaemon(native)
    out = await run(d, "Yeah, type hello from the hackathon")
    assert out is not None and out["status"] == "ok" and out["verified"] is True
    assert native.tools() == ["press_keys", "type_text"]
    assert native.calls[0][1] == {"keys": "cmd+n"}
    assert native.calls[1][1]["ref"] == "e99"  # the body, never the empty AXCell e2
    assert native.notes == ["Old note", "hello from the hackathon"]
    assert d.spoken == []  # silent on success
    assert out["model_calls"] == 0 and out["action"] == "quick_op"
    assert any(e.get("type") == "latency" for e in d.ipc.events)
    assert d.trace.events and d.trace.events[-1][0] == "turn"


async def test_type_into_focused_body_types_at_once() -> None:
    native = FakeNotesNative(body="Groceries\n", list_focus=False)
    d = FakeDaemon(native)
    out = await run(d, "write down milk")
    assert out is not None and out["status"] == "ok"
    assert native.tools() == ["type_text"]
    assert native.notes == ["Groceries\nmilk"]


async def test_empty_open_note_is_reused_not_a_new_junk_note() -> None:
    native = FakeNotesNative(body="", list_focus=True)
    d = FakeDaemon(native)
    out = await run(d, "type hello")
    assert out is not None and out["status"] == "ok"
    assert native.tools() == ["type_text"]
    assert native.notes == ["hello"]


async def test_no_note_open_presses_cmd_n() -> None:
    native = FakeNotesNative(body=None)
    d = FakeDaemon(native)
    out = await run(d, "put buy milk in the note")
    assert out is not None and out["status"] == "ok"
    assert native.tools() == ["press_keys", "type_text"]
    assert native.notes == ["buy milk"]


async def test_type_something_asks_then_next_utterance_is_the_text() -> None:
    native = FakeNotesNative(body="x", list_focus=True)
    d = FakeDaemon(native)
    out = await run(d, "can you type something in")
    assert out is not None and out["status"] == "awaiting_input"
    assert d.spoken == ["What should I write?"]
    assert native.calls == []
    out2 = await run(d, "Hello from the hackathon.")
    assert out2 is not None and out2["status"] == "ok"
    assert native.notes[-1] == "Hello from the hackathon"


async def test_pending_answer_that_is_a_command_falls_through() -> None:
    d = FakeDaemon()
    assert (await run(d, "type something in notes"))["status"] == "awaiting_input"  # type: ignore[index]
    assert await run(d, "open a window") is None
    assert await run(d, "hello") is None  # pending was cleared by the command


async def test_pending_cancel_is_silent() -> None:
    d = FakeDaemon()
    await run(d, "type something")
    out = await run(d, "never mind")
    assert out is not None and out["status"] == "cancelled"
    assert d.spoken == ["What should I write?"]


async def test_try_again_type_something_in_notes_asks_never_redo() -> None:
    d = FakeDaemon()
    out = await run(d, "Try again, type something in Notes")
    assert out is not None and out["status"] == "awaiting_input"
    assert all(c[1].get("keys") != "cmd+shift+z" for c in d.native_client.calls)


async def test_type_in_notes_when_another_app_is_front_activates_notes() -> None:
    native = FakeNotesNative(front="Google Chrome", body="", list_focus=False)
    d = FakeDaemon(native)
    out = await run(d, "type hello world in notes", front="Google Chrome")
    assert out is not None and out["status"] == "ok"
    assert native.tools()[0] == "open_app" and native.calls[0][1] == {"app": "Notes"}
    assert native.notes[-1] == "hello world"


async def test_unverified_body_says_so() -> None:
    native = FakeNotesNative(body="x", list_focus=False, body_in_snapshot=False)
    d = FakeDaemon(native)
    out = await run(d, "type hello")
    # no body visible -> cmd+n, then type_raw into the focused new note; no readback possible
    assert out is not None
    assert native.tools() == ["press_keys", "type_raw"]
    assert out["status"] == "unverified" and d.spoken


# ---------------------------------------------------------------- new note


async def test_create_note_called_saying_goes_through_the_ui() -> None:
    native = FakeNotesNative(front="Google Chrome", body="old", list_focus=True)
    d = FakeDaemon(native)
    out = await run(d, "create a new note called Shopping saying milk and eggs", front="Google Chrome")
    assert out is not None and out["status"] == "ok" and out["verified"]
    assert native.tools() == ["open_app", "press_keys", "type_text"]
    assert native.notes[-1] == "Shopping\nmilk and eggs"
    assert "create_note" not in native.tools()


async def test_make_a_note_bare() -> None:
    native = FakeNotesNative(body="old", list_focus=True)
    d = FakeDaemon(native)
    out = await run(d, "make a new note")
    assert out is not None and out["status"] == "ok"
    assert native.tools() == ["press_keys"]
    assert native.notes == ["old", ""]


def test_parse_new_note_variants() -> None:
    assert qo.parse_new_note("make a note called Ideas") == qo.NoteIntent("Ideas", "")
    assert qo.parse_new_note("take a note saying call mom") == qo.NoteIntent("", "call mom")
    assert qo.parse_new_note("create a reminder to call mom") is None
    assert qo.parse_new_note("open a note") is None


# ---------------------------------------------------------------- folders


async def test_create_folder_on_desktop_while_chrome_is_front(_fast: pathlib.Path) -> None:
    d = FakeDaemon()
    out = await run(d, "can you create a new folder on the desktop", front="Google Chrome")
    assert out is not None and out["status"] == "ok" and out["verified"]
    assert (_fast / "Desktop" / "untitled folder").is_dir()
    assert d.native_client.calls == []  # no invoke_menu in Chrome, no window
    assert d.spoken == []
    out2 = await run(d, "make another folder on the desktop", front="Google Chrome")
    assert out2 is not None and pathlib.Path(out2["path"]).name == "untitled folder 2"
    assert ("create_folder" in [a[0] for a in d.episodic.actions])


async def test_create_named_folder_in_downloads_and_documents(_fast: pathlib.Path) -> None:
    d = FakeDaemon()
    out = await run(d, "create a folder called Hack Notes in downloads", front="Notes")
    assert out is not None and (_fast / "Downloads" / "Hack Notes").is_dir()
    out = await run(d, "make a new folder in documents named 'Berlin'")
    assert out is not None and (_fast / "Documents" / "Berlin").is_dir()


async def test_folder_name_is_sanitised_and_never_overwrites(_fast: pathlib.Path) -> None:
    existing = _fast / "Desktop" / "a b"
    existing.mkdir()
    (existing / "keep.txt").write_text("keep")
    d = FakeDaemon()
    out = await run(d, "create a folder called ../a/b on the desktop", front="Finder")
    assert out is not None and out["status"] == "ok"
    made = pathlib.Path(out["path"])
    assert made.parent == _fast / "Desktop" and made.name == "a b 2"
    assert (existing / "keep.txt").read_text() == "keep"
    assert qo.sanitize_name("  ..hidden ") == "hidden"
    assert qo.sanitize_name("x:y\x00z") == "x y z"
    assert qo.sanitize_name("") == "untitled folder"


async def test_create_folder_here_uses_finder_front_window(_fast: pathlib.Path) -> None:
    d = FakeDaemon()
    out = await run(d, "make a new folder here", front="Finder", title="Projects")
    assert out is not None and (_fast / "Projects" / "untitled folder").is_dir()
    out = await run(d, "create a folder", front="Finder", title="Downloads")
    assert out is not None and (_fast / "Downloads" / "untitled folder").is_dir()


async def test_create_folder_here_unknown_finder_folder_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    d = FakeDaemon()
    out = await run(d, "create a folder here", front="Finder", title="Some Volume Thing")
    assert out is not None and out["status"] == "error"
    assert d.spoken == ["I can't tell which folder this is."]


async def test_create_folder_here_via_finder_resolver(monkeypatch: pytest.MonkeyPatch, _fast: pathlib.Path) -> None:
    target = _fast / "Projects" / "Elsewhere"
    target.mkdir(parents=True)
    monkeypatch.setattr(qo, "FINDER_RESOLVER", lambda: target)
    d = FakeDaemon()
    out = await run(d, "create a folder here", front="Finder", title="Elsewhere?")
    assert out is not None and (target / "untitled folder").is_dir()


async def test_folder_ops_reject_outside_allowed_roots_and_dot_dirs(
    monkeypatch: pytest.MonkeyPatch, _fast: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    from core.security import SecurityFirewall

    outside = tmp_path / "outside"
    outside.mkdir()
    dot_ssh = _fast / ".ssh"
    dot_ssh.mkdir()
    library = _fast / "Library"
    library.mkdir()

    d = FakeDaemon()
    d.firewall = SecurityFirewall(allowed_roots=(_fast / "Desktop", _fast / "Projects"))  # type: ignore[attr-defined]
    for bad in (outside, dot_ssh, library, _fast / "Projects" / ".secret"):
        bad.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(qo, "FINDER_RESOLVER", lambda b=bad: b)
        out = await run(d, "create a folder here", front="Finder", title="Unknown?")
        assert out is not None and out["status"] == "error", bad
        assert not (bad / "untitled folder").exists(), bad

    # Rename also refuses if last_folder was tampered to point outside allowed_roots
    state = qo.get_state(d)
    state.last_folder = outside
    state.last_folder_ts = qo._clock()
    state.stale = False
    out = await run(d, "rename that folder to Pwned")
    assert out is not None and out["status"] == "error"
    assert outside.exists() and not (tmp_path / "Pwned").exists()


async def test_turn_tool_enforces_security_firewall() -> None:
    from core.security import PolicyDecision, SafetyTier, ValidationResult

    native = FakeNotesNative(body="Old note", list_focus=True)
    d = FakeDaemon(native)

    class BlockingFirewall:
        allowed_roots = ()

        def check_tool_call(self, tool: str, args: dict[str, Any], **kwargs: Any) -> tuple[ValidationResult, PolicyDecision]:
            return (
                ValidationResult(ok=True),
                PolicyDecision(tier=SafetyTier.CONFIRM_REQUIRED, reason="requires human confirmation"),
            )

    d.firewall = BlockingFirewall()  # type: ignore[attr-defined]
    out = await run(d, "type hello from the hackathon")
    assert out is not None and out["status"] == "error"
    assert native.calls == []  # aborted before native.execute_tool!


async def test_open_it_and_rename_it(monkeypatch: pytest.MonkeyPatch, _fast: pathlib.Path) -> None:
    opened: list[pathlib.Path] = []
    monkeypatch.setattr(qo, "OPENER", lambda p: opened.append(p) or True)
    d = FakeDaemon()
    await run(d, "create a new folder on the desktop", front="Google Chrome")
    out = await run(d, "rename it to Demo", front="Google Chrome")
    assert out is not None and out["status"] == "ok"
    assert (_fast / "Desktop" / "Demo").is_dir() and not (_fast / "Desktop" / "untitled folder").exists()
    out = await run(d, "open it")
    assert out is not None and out["status"] == "ok" and opened == [_fast / "Desktop" / "Demo"]


async def test_rename_never_clobbers(_fast: pathlib.Path) -> None:
    (_fast / "Desktop" / "Taken").mkdir()
    d = FakeDaemon()
    await run(d, "create a folder on the desktop")
    out = await run(d, "rename it to Taken")
    assert out is not None and out["status"] == "error"
    assert (_fast / "Desktop" / "untitled folder").is_dir()
    assert d.spoken == ["There's already a Taken there."]


async def test_open_it_without_our_folder_is_not_ours() -> None:
    d = FakeDaemon()
    assert await run(d, "open it") is None
    assert await run(d, "rename it to X") is None


async def test_open_it_after_another_turn_is_not_ours(_fast: pathlib.Path) -> None:
    d = FakeDaemon()
    await run(d, "create a folder on the desktop")
    assert await run(d, "open a window", front="Finder") is None
    assert await run(d, "open it") is None  # "it" may be something else now
    out = await run(d, "open the folder")  # explicit: still ours
    assert out is not None


# ---------------------------------------------------------------- try again


async def test_try_again_reruns_last_failed_folder_op(monkeypatch: pytest.MonkeyPatch, _fast: pathlib.Path) -> None:
    d = FakeDaemon()
    calls = {"n": 0}
    real = qo.make_unique_dir

    def flaky(parent: pathlib.Path, name: str) -> pathlib.Path:
        calls["n"] += 1
        if calls["n"] == 1:
            raise PermissionError("denied")
        return real(parent, name)

    monkeypatch.setattr(qo, "make_unique_dir", flaky)
    out = await run(d, "create a folder called Retry Me on the desktop")
    assert out is not None and out["status"] == "error"
    out = await run(d, "try again")
    assert out is not None and out["status"] == "ok"
    assert (_fast / "Desktop" / "Retry Me").is_dir()


async def test_do_it_again_reruns_typing() -> None:
    native = FakeNotesNative(body="", list_focus=False)
    d = FakeDaemon(native)
    await run(d, "type hi")
    out = await run(d, "do it again")
    assert out is not None and out["status"] == "ok"
    assert native.notes == ["hihi"]


async def test_try_again_not_ours() -> None:
    d = FakeDaemon()
    assert await run(d, "try again") is None
    await run(d, "type hi")
    assert await run(d, "open a window") is None
    assert await run(d, "try again") is None  # the latest turn was another route's


async def test_try_again_after_ask_asks_again() -> None:
    d = FakeDaemon()
    await run(d, "type something")
    out = await run(d, "try again")
    assert out is not None and out["status"] == "awaiting_input"


# ---------------------------------------------------------------- negatives


@pytest.mark.parametrize(
    ("utt", "front"),
    [
        ("open a window", "Notes"),
        ("type in slack", "Notes"),
        ("type in slack", "Slack"),
        ("type hello in slack", "Notes"),
        ("create a reminder", "Notes"),
        ("create a reminder to buy milk", "Google Chrome"),
        ("type hello", "Google Chrome"),
        ("write down hello", "Slack"),
        ("add a checklist", "Notes"),
        ("make a folder of photos", "Finder"),
        ("search for folders", "Finder"),
        ("what did I type", "Notes"),
        ("", "Notes"),
    ],
)
async def test_not_ours(utt: str, front: str) -> None:
    d = FakeDaemon()
    assert await run(d, utt, front=front) is None
    assert d.native_client.calls == [] and d.spoken == []


def test_parse_type_variants() -> None:
    assert qo.parse_type("type hello from the hackathon") == qo.TypeIntent("hello from the hackathon", False)
    assert qo.parse_type("can you type something in") == qo.TypeIntent("", False)
    assert qo.parse_type("write down hello") == qo.TypeIntent("hello", False)
    assert qo.parse_type("type something in Notes") == qo.TypeIntent("", True)
    assert qo.parse_type("add eggs to the note") == qo.TypeIntent("eggs", True)
    assert qo.parse_type("type 'see you at 5' in the note") == qo.TypeIntent("see you at 5", True)
    assert qo.parse_type("type in slack") is None
    assert qo.parse_type("open notes") is None


def test_find_note_body_prefers_text_area_over_cells() -> None:
    els = [
        {"ref": "e2", "role": "AXCell", "label": "", "focused": True},
        {"ref": "e5", "role": "AXSearchField", "label": "Search", "focused": False},
        {"ref": "e7", "role": "AXTextArea", "label": "", "value": "x", "target_rect": {"w": 10, "h": 10}},
        {"ref": "e8", "role": "AXTextArea", "label": "", "value": "", "target_rect": {"w": 600, "h": 700}},
    ]
    assert qo.find_note_body(els)["ref"] == "e8"
    assert qo.find_note_body([{"ref": "e1", "role": "AXWebArea", "label": "note"}])["ref"] == "e1"
    assert qo.find_note_body(els[:2]) is None


def test_make_unique_dir_counts_like_finder(tmp_path: pathlib.Path) -> None:
    a = qo.make_unique_dir(tmp_path, "untitled folder")
    b = qo.make_unique_dir(tmp_path, "untitled folder")
    c = qo.make_unique_dir(tmp_path, "untitled folder")
    assert [p.name for p in (a, b, c)] == ["untitled folder", "untitled folder 2", "untitled folder 3"]


async def test_swapped_module_in_sys_modules_is_honoured(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    import types

    fake = types.ModuleType("core.quick_ops")

    async def fake_try(utterance: str, context: Any, daemon: Any) -> dict[str, Any]:
        return {"status": "fake"}

    fake.try_quick_op = fake_try  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "core.quick_ops", fake)
    assert await qo.try_quick_op("type hi", {"front_app": "Notes"}, FakeDaemon()) == {"status": "fake"}
    monkeypatch.setitem(sys.modules, "core.quick_ops", None)
    assert await qo.try_quick_op("type hi", {"front_app": "Notes"}, FakeDaemon()) is None
