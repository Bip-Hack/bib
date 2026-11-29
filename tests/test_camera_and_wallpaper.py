"""Unit tests for core/camera_and_wallpaper.py."""

from __future__ import annotations

import ast
import json
import os
import pathlib
import stat
import subprocess
import tempfile
import time
from typing import Any

import pytest

from core.camera_and_wallpaper import (
    ACK_OPEN_CAMERA,
    ACK_OPEN_PHOTO,
    ACK_RESTORE_WALLPAPER,
    ACK_SET_WALLPAPER,
    ACK_TAKE_PHOTO,
    ALLOWED_IMAGE_EXTENSIONS,
    _GET_WALLPAPERS_AS,
    _SET_DESKTOP_WALLPAPER_AS,
    _SET_WALLPAPER_AS,
    CameraWallpaperIntent,
    WallpaperManager,
    detect_camera_wallpaper_intent,
    execute_camera_wallpaper_intent,
    find_shutter_button_ref,
    validate_image_path,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _noop_sleep(_seconds: float) -> None:
    return None


def _make_image(path: pathlib.Path, content: bytes = b"fake-jpeg-bytes") -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


# ---------------------------------------------------------------------------
# 1. Intent Detection Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "utterance",
    [
        "open camera",
        "Hey Bip, open camera!",
        "bip open photo booth",
        "launch camera",
        "start the camera",
        "turn on the camera",
        "Please turn the camera on",
        "OPEN PHOTO BOOTH",
    ],
)
def test_detect_open_camera_intents(utterance: str) -> None:
    intent = detect_camera_wallpaper_intent(utterance)
    assert intent is not None
    assert intent.action == "open_camera"
    assert intent.target_app == "Photo Booth"
    assert intent.spoken_ack == ACK_OPEN_CAMERA


@pytest.mark.parametrize(
    "utterance",
    [
        "take a picture",
        "Hey Bip, take a photo",
        "bip make a picture",
        "make a photo",
        "snap a picture",
        "snap a photo",
        "say cheese",
        "Hey Bip say cheese!",
        "capture a photo",
        "take a selfie",
        "can you take a picture please",
    ],
)
def test_detect_take_photo_intents(utterance: str) -> None:
    intent = detect_camera_wallpaper_intent(utterance)
    assert intent is not None
    assert intent.action == "take_photo"
    assert intent.target_app == "Photo Booth"
    assert intent.spoken_ack == ACK_TAKE_PHOTO


def test_detect_bare_cheese_only_in_photo_booth() -> None:
    assert detect_camera_wallpaper_intent("cheese") is None
    intent = detect_camera_wallpaper_intent("cheese", front_app="Photo Booth")
    assert intent is not None
    assert intent.action == "take_photo"


@pytest.mark.parametrize(
    "utterance",
    [
        "open this picture",
        "open the picture",
        "open that picture",
        "Hey Bip, open this photo",
        "bip open the photo",
        "open the last photo",
        "show me that photo",
        "show that picture",
        "open it in preview",
    ],
)
def test_detect_open_photo_intents(utterance: str) -> None:
    intent = detect_camera_wallpaper_intent(utterance)
    assert intent is not None
    assert intent.action == "open_photo"
    assert intent.target_app == "Preview"
    assert intent.spoken_ack == ACK_OPEN_PHOTO


def test_open_photos_app_is_not_hijacked_as_open_photo() -> None:
    assert detect_camera_wallpaper_intent("open photos") is None
    assert detect_camera_wallpaper_intent("Hey Bip open Apple Photos") is None


@pytest.mark.parametrize(
    ("utterance", "front_app", "last_photo", "sub_action", "keys", "ack"),
    [
        ("make it bigger", "Preview", "", "zoom_in", ("cmd+=", "cmd+="), "Zooming right in!"),
        ("bigger", "Preview", "", "zoom_in", ("cmd+=", "cmd+="), "Zooming right in!"),
        (
            "make it bigger",
            "",
            "/Users/test/pic.jpg",
            "zoom_in",
            ("cmd+=", "cmd+="),
            "Zooming right in!",
        ),
        ("zoom in", "", "", "zoom_in", ("cmd+=", "cmd+="), "Zooming right in!"),
        ("Hey Bip, zoom in!", "Preview", "", "zoom_in", ("cmd+=", "cmd+="), "Zooming right in!"),
        ("make the photo bigger", "", "", "zoom_in", ("cmd+=", "cmd+="), "Zooming right in!"),
        ("make it smaller", "Preview", "", "zoom_out", ("cmd+-", "cmd+-"), "Zooming out!"),
        ("smaller", "", "/Users/test/pic.jpg", "zoom_out", ("cmd+-", "cmd+-"), "Zooming out!"),
        ("zoom out", "", "", "zoom_out", ("cmd+-", "cmd+-"), "Zooming out!"),
        ("rotate it", "Preview", "", "rotate_right", ("cmd+r",), "Rotated it for you!"),
        ("rotate right", "", "", "rotate_right", ("cmd+r",), "Rotated it for you!"),
        ("turn it right", "Preview", "", "rotate_right", ("cmd+r",), "Rotated it for you!"),
        ("rotate left", "", "", "rotate_left", ("cmd+l",), "Rotated left!"),
        ("turn it left", "Preview", "", "rotate_left", ("cmd+l",), "Rotated left!"),
        ("crop it", "", "", "crop", ("cmd+k",), "Cropped and looking sharp!"),
        ("crop the photo", "", "", "crop", ("cmd+k",), "Cropped and looking sharp!"),
        ("crop this picture", "", "", "crop", ("cmd+k",), "Cropped and looking sharp!"),
        ("save it", "", "", "save", ("cmd+s",), "Saved!"),
        ("save the photo", "", "", "save", ("cmd+s",), "Saved!"),
        ("save this picture", "", "", "save", ("cmd+s",), "Saved!"),
        ("fit to screen", "", "", "fit_to_screen", ("cmd+9",), "Fit to screen!"),
        ("actual size", "", "", "actual_size", ("cmd+0",), "Back to actual size!"),
    ],
)
def test_detect_edit_photo_intents(
    utterance: str,
    front_app: str,
    last_photo: str,
    sub_action: str,
    keys: tuple[str, ...],
    ack: str,
) -> None:
    intent = detect_camera_wallpaper_intent(
        utterance,
        front_app=front_app,
        last_photo_path=last_photo,
    )
    assert intent is not None
    assert intent.action == "edit_photo"
    assert intent.sub_action == sub_action
    assert intent.keys == keys
    assert intent.spoken_ack == ack


@pytest.mark.parametrize(
    ("utterance", "front_app", "last_photo"),
    [
        ("make window bigger", "Preview", "/Users/test/pic.jpg"),
        ("make the window bigger", "Preview", "/Users/test/pic.jpg"),
        ("make window smaller", "Preview", "/Users/test/pic.jpg"),
        ("make chrome bigger", "Preview", "/Users/test/pic.jpg"),
        ("make Google Chrome smaller", "Preview", "/Users/test/pic.jpg"),
        ("make safari bigger", "Preview", "/Users/test/pic.jpg"),
        ("make notes bigger", "Preview", "/Users/test/pic.jpg"),
        ("make slack smaller", "Preview", "/Users/test/pic.jpg"),
        ("make zoom bigger", "Preview", "/Users/test/pic.jpg"),
        ("zoom in on chrome", "Preview", "/Users/test/pic.jpg"),
        ("make it bigger", "Google Chrome", ""),
        ("make it smaller", "", ""),
        ("bigger", "", ""),
        ("smaller", "Finder", ""),
        ("save", "Notes", ""),
        ("save a reminder to buy milk", "Preview", "/Users/test/pic.jpg"),
        ("put Chrome on my desktop", "Preview", "/Users/test/pic.jpg"),
        ("open spotify", "", ""),
        ("", "Preview", "/Users/test/pic.jpg"),
    ],
)
def test_edit_photo_guards_do_not_hijack_window_or_other_apps(
    utterance: str,
    front_app: str,
    last_photo: str,
) -> None:
    assert (
        detect_camera_wallpaper_intent(
            utterance,
            front_app=front_app,
            last_photo_path=last_photo,
        )
        is None
    )


@pytest.mark.parametrize(
    "utterance",
    [
        "use it as wallpaper",
        "use this as wallpaper",
        "Hey Bip, set it as my wallpaper",
        "bip set this as my wallpaper",
        "make it my wallpaper",
        "make this my wallpaper",
        "put it on my desktop",
        "set as desktop wallpaper",
        "use this picture as my wallpaper",
    ],
)
def test_detect_set_wallpaper_intents(utterance: str) -> None:
    intent = detect_camera_wallpaper_intent(utterance)
    assert intent is not None
    assert intent.action == "set_wallpaper"
    assert intent.spoken_ack == ACK_SET_WALLPAPER


@pytest.mark.parametrize(
    "utterance",
    [
        "put my wallpaper back",
        "Hey Bip, restore my wallpaper",
        "bip restore wallpaper",
        "revert my wallpaper",
        "change my wallpaper back",
        "old wallpaper back",
        "I want my old wallpaper back",
        "put the wallpaper back please",
    ],
)
def test_detect_restore_wallpaper_intents(utterance: str) -> None:
    intent = detect_camera_wallpaper_intent(utterance)
    assert intent is not None
    assert intent.action == "restore_wallpaper"
    assert intent.spoken_ack == ACK_RESTORE_WALLPAPER


# ---------------------------------------------------------------------------
# 2. Path Validation & Security Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ext", sorted(ALLOWED_IMAGE_EXTENSIONS))
def test_validate_image_path_accepts_all_allowed_extensions(
    tmp_path: pathlib.Path,
    ext: str,
) -> None:
    img = _make_image(tmp_path / f"sample{ext}")
    resolved = validate_image_path(img, allowed_roots=[tmp_path])
    assert resolved == img.resolve()

    upper_img = _make_image(tmp_path / f"UPPER{ext.upper()}")
    resolved_upper = validate_image_path(upper_img, allowed_roots=[tmp_path])
    assert resolved_upper == upper_img.resolve()


@pytest.mark.parametrize(
    "bad_name",
    [
        "script.sh",
        "payload.py",
        "notes.txt",
        "vector.svg",
        "doc.pdf",
        "page.html",
        "bundle.madesktop",
        "no_extension",
    ],
)
def test_validate_image_path_rejects_disallowed_extensions(
    tmp_path: pathlib.Path,
    bad_name: str,
) -> None:
    bad_file = _make_image(tmp_path / bad_name)
    with pytest.raises(ValueError, match="Disallowed image extension"):
        validate_image_path(bad_file, allowed_roots=[tmp_path])


def test_validate_image_path_rejects_nul_control_traversal_and_non_regular(
    tmp_path: pathlib.Path,
) -> None:
    good = _make_image(tmp_path / "ok.jpg")

    with pytest.raises(ValueError):
        validate_image_path("", allowed_roots=[tmp_path])

    with pytest.raises(ValueError):
        validate_image_path(f"{good}\x00.png", allowed_roots=[tmp_path])

    with pytest.raises(ValueError):
        validate_image_path(f"{good}\n", allowed_roots=[tmp_path])

    sub = tmp_path / "sub"
    sub.mkdir()
    traversal = sub / ".." / "ok.jpg"
    with pytest.raises(ValueError, match="traversal"):
        validate_image_path(traversal, allowed_roots=[tmp_path])

    fake_dir = tmp_path / "dir.jpg"
    fake_dir.mkdir()
    with pytest.raises(ValueError, match="regular file"):
        validate_image_path(fake_dir, allowed_roots=[tmp_path])

    fifo_path = tmp_path / "pipe.png"
    os.mkfifo(fifo_path)
    with pytest.raises(ValueError, match="regular file"):
        validate_image_path(fifo_path, allowed_roots=[tmp_path])

    with pytest.raises(ValueError, match="exist"):
        validate_image_path(tmp_path / "missing.jpg", allowed_roots=[tmp_path])


def test_validate_image_path_rejects_escaping_symlink_and_allows_contained_symlink(
    tmp_path: pathlib.Path,
) -> None:
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()

    outside_img = _make_image(outside / "secret.jpg")
    escaping_link = allowed / "escape.jpg"
    escaping_link.symlink_to(outside_img)

    with pytest.raises(ValueError, match="outside allowed roots"):
        validate_image_path(escaping_link, allowed_roots=[allowed])

    inside_img = _make_image(allowed / "real.png")
    safe_link = allowed / "alias.png"
    safe_link.symlink_to(inside_img)
    assert validate_image_path(safe_link, allowed_roots=[allowed]) == inside_img.resolve()


# ---------------------------------------------------------------------------
# 3. WallpaperManager Unit Tests
# ---------------------------------------------------------------------------


def test_wallpaper_manager_get_set_backup_no_overwrite_and_restore(
    tmp_path: pathlib.Path,
) -> None:
    state_dir = tmp_path / "bip_state"
    photos = tmp_path / "photos"
    orig_wp = _make_image(photos / "original_desktop.heic")
    photo1 = _make_image(photos / 'berlin "team" $(whoami); id.jpg')
    photo2 = _make_image(photos / "second_photo.png")

    recorded_calls: list[tuple[str, ...]] = []
    current_desktop = [str(orig_wp.resolve())]

    def fake_runner(argv: tuple[str, ...], timeout: float) -> tuple[int, str, str]:
        recorded_calls.append(argv)
        assert timeout > 0
        assert argv[0] == "/usr/bin/osascript"
        assert argv[1] == "-e"
        script = argv[2]
        if script == _GET_WALLPAPERS_AS:
            return (0, "\n".join(current_desktop), "")
        if script == _SET_WALLPAPER_AS:
            assert argv[3] == "--"
            current_desktop[:] = [argv[4]]
            return (0, "", "")
        raise AssertionError(f"Unexpected script: {script}")

    wm = WallpaperManager(
        state_dir=state_dir,
        runner=fake_runner,
        allowed_roots=[tmp_path],
    )

    assert wm.get_current_wallpapers() == [str(orig_wp.resolve())]

    # First set_wallpaper: creates 0o700 dir and 0o600 backup, passes metachar filename via argv
    res1 = wm.set_wallpaper(photo1)
    assert res1["ok"] is True
    assert res1["backup_saved"] is True
    assert res1["image_path"] == str(photo1.resolve())
    assert res1["previous_wallpapers"] == [str(orig_wp.resolve())]
    assert current_desktop == [str(photo1.resolve())]
    assert stat.S_IMODE(state_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(wm.backup_path.stat().st_mode) == 0o600
    # Verify filename was passed strictly as argv after "--", never interpolated into script
    set_call = recorded_calls[-1]
    assert set_call[2] == _SET_WALLPAPER_AS
    assert "$(whoami)" not in set_call[2]
    assert set_call[4] == str(photo1.resolve())

    # Second set_wallpaper: MUST NOT overwrite existing active backup!
    res2 = wm.set_wallpaper(photo2)
    assert res2["ok"] is True
    assert res2["backup_saved"] is False
    assert res2["previous_wallpapers"] == [str(orig_wp.resolve())]
    assert current_desktop == [str(photo2.resolve())]
    saved_backup = json.loads(wm.backup_path.read_text(encoding="utf-8"))
    assert saved_backup["wallpapers"] == [str(orig_wp.resolve())]

    # Restore: brings back true ORIGINAL wallpaper (not photo1!) and removes backup file
    restore_res = wm.restore_wallpaper()
    assert restore_res["ok"] is True
    assert restore_res["restored"] == [str(orig_wp.resolve())]
    assert current_desktop == [str(orig_wp.resolve())]
    assert not wm.backup_path.exists()

    # Restore again with no backup returns ok=False cleanly
    restore_again = wm.restore_wallpaper()
    assert restore_again["ok"] is False
    assert restore_again["restored"] == []


def test_wallpaper_manager_multi_desktop_restore_and_failure_preserves_backup(
    tmp_path: pathlib.Path,
) -> None:
    state_dir = tmp_path / "state"
    wp1 = _make_image(tmp_path / "desk1.heic")
    wp2 = _make_image(tmp_path / "desk2.jpg")
    new_photo = _make_image(tmp_path / "new.png")

    fail_second_desktop = {"fail": True}
    applied: list[tuple[str, str]] = []

    def fake_runner(argv: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
        script = argv[2]
        if script == _GET_WALLPAPERS_AS:
            return subprocess.CompletedProcess(
                argv, 0, stdout=f"{wp1.resolve()}\n{wp2.resolve()}\n", stderr=""
            )
        if script == _SET_WALLPAPER_AS:
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
        if script == _SET_DESKTOP_WALLPAPER_AS:
            desk_idx, path = argv[4], argv[5]
            if desk_idx == "2" and fail_second_desktop["fail"]:
                return subprocess.CompletedProcess(argv, 1, stdout="", stderr="TCC denied")
            applied.append((desk_idx, path))
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
        raise AssertionError(f"Unexpected argv: {argv}")

    wm = WallpaperManager(state_dir=state_dir, runner=fake_runner, allowed_roots=[tmp_path])
    res = wm.set_wallpaper(new_photo)
    assert res["ok"] is True
    assert res["previous_wallpapers"] == [str(wp1.resolve()), str(wp2.resolve())]

    # First restore fails on desktop 2 -> backup MUST be preserved for retry
    bad_restore = wm.restore_wallpaper()
    assert bad_restore["ok"] is False
    assert wm.backup_path.exists()

    # Retry succeeds -> both desktops restored & backup cleaned up
    fail_second_desktop["fail"] = False
    applied.clear()
    good_restore = wm.restore_wallpaper()
    assert good_restore["ok"] is True
    assert applied == [("1", str(wp1.resolve())), ("2", str(wp2.resolve()))]
    assert not wm.backup_path.exists()


def test_wallpaper_manager_rejects_tampered_backup_and_symlink_state(
    tmp_path: pathlib.Path,
) -> None:
    state_dir = tmp_path / "state"
    state_dir.mkdir(mode=0o700)
    evil_script = _make_image(tmp_path / "evil.sh", b"#!/bin/sh\necho pwned\n")

    calls: list[tuple[str, ...]] = []

    def fake_runner(argv: tuple[str, ...]) -> tuple[int, str, str]:
        calls.append(argv)
        return (0, "", "")

    wm = WallpaperManager(state_dir=state_dir, runner=fake_runner, allowed_roots=[tmp_path])
    wm.backup_path.write_text(
        json.dumps({"version": 1, "wallpapers": [str(evil_script.resolve())]}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Disallowed image extension"):
        wm.restore_wallpaper()
    assert calls == []

    # Symlinked state file is refused
    target = tmp_path / "outside.json"
    target.write_text("{}", encoding="utf-8")
    wm.backup_path.unlink()
    wm.backup_path.symlink_to(target)
    photo = _make_image(tmp_path / "pic.jpg")
    with pytest.raises(ValueError, match="symlink"):
        wm.set_wallpaper(photo)


def test_wallpaper_manager_rejects_unsafe_state_dir() -> None:
    with pytest.raises(ValueError):
        WallpaperManager(state_dir=pathlib.Path("/etc/bip"))
    traversal_dir = pathlib.Path(tempfile.gettempdir()) / ".." / "etc" / "bip"
    with pytest.raises(ValueError):
        WallpaperManager(state_dir=traversal_dir)


def test_save_load_last_photo_and_find_newest_photo(tmp_path: pathlib.Path) -> None:
    state_dir = tmp_path / "state"
    pb_dir = tmp_path / "PhotoBooth"
    desktop_dir = tmp_path / "Desktop"
    outside_dir = tmp_path / "outside"
    pb_dir.mkdir()
    desktop_dir.mkdir()
    outside_dir.mkdir()

    old_photo = _make_image(pb_dir / "old.jpg")
    new_photo = _make_image(desktop_dir / "new.png")
    _make_image(desktop_dir / "ignore.txt")
    _make_image(pb_dir / ".hidden.jpg")
    (pb_dir / "subdir.jpg").mkdir()
    outside_photo = _make_image(outside_dir / "escape.jpg")
    (desktop_dir / "escape_link.jpg").symlink_to(outside_photo)

    now = time.time()
    os.utime(old_photo, (now - 100, now - 100))
    os.utime(new_photo, (now - 5, now - 5))
    os.utime(outside_photo, (now + 50, now + 50))

    wm = WallpaperManager(state_dir=state_dir, allowed_roots=[pb_dir, desktop_dir])

    # Newest overall ignores escaping symlink, hidden files, txt files, and dirs
    newest = wm.find_newest_photo(search_dirs=[pb_dir, desktop_dir])
    assert newest == new_photo.resolve()

    # Respects since_mtime threshold
    recent = wm.find_newest_photo(search_dirs=[pb_dir, desktop_dir], since_mtime=now - 10)
    assert recent == new_photo.resolve()
    assert wm.find_newest_photo(search_dirs=[pb_dir, desktop_dir], since_mtime=now) is None

    # Persist & reload last photo with 0o600 mode
    saved = wm.save_last_photo(new_photo)
    assert saved == new_photo.resolve()
    assert stat.S_IMODE(wm.last_photo_state_path.stat().st_mode) == 0o600
    assert wm.load_last_photo() == new_photo.resolve()

    # Deleted file causes load_last_photo to return None safely
    new_photo.unlink()
    assert wm.load_last_photo() is None


# ---------------------------------------------------------------------------
# 4. Async Executor End-to-End Tests
# ---------------------------------------------------------------------------


def test_find_shutter_button_ref_filters_non_shutter_buttons() -> None:
    snapshot = {
        "front_app": "Photo Booth",
        "elements": [
            {"ref": "e1", "role": "button", "title": "Effects"},
            {"ref": "e2", "role": "button", "title": "Record Video"},
            {"ref": "e3", "role": "button", "title": "Take Photo"},
            {"ref": "e4", "role": "button", "title": "Close"},
        ],
    }
    assert find_shutter_button_ref(snapshot) == "e3"

    no_shutter = {
        "front_app": "Photo Booth",
        "elements": [{"ref": "e1", "role": "button", "title": "Effects"}],
    }
    assert find_shutter_button_ref(no_shutter) is None


@pytest.mark.asyncio
async def test_execute_take_photo_uses_ax_shutter_ref_and_persists_new_photo(
    tmp_path: pathlib.Path,
) -> None:
    state_dir = tmp_path / "state"
    pb_dir = tmp_path / "pb"
    pb_dir.mkdir()
    old_img = _make_image(pb_dir / "older.jpg")
    old_ts = time.time() - 30.0
    os.utime(old_img, (old_ts, old_ts))

    wm = WallpaperManager(state_dir=state_dir, allowed_roots=[tmp_path])
    tool_calls: list[tuple[str, dict[str, Any]]] = []
    created_photo = pb_dir / "berlin_selfie.jpg"

    async def fake_exec(tool: str, args: dict[str, Any]) -> dict[str, Any]:
        tool_calls.append((tool, args))
        if tool == "click" and args.get("ref") == "e7":
            _make_image(created_photo)
            future_ts = time.time() + 1.0
            os.utime(created_photo, (future_ts, future_ts))
        return {"ok": True}

    async def fake_refresh() -> dict[str, Any]:
        return {
            "front_app": "Photo Booth",
            "elements": [
                {"ref": "e2", "role": "button", "title": "Effects"},
                {"ref": "e7", "role": "button", "title": "Take Photo"},
            ],
        }

    intent = detect_camera_wallpaper_intent("Hey Bip, say cheese!")
    assert intent is not None
    res = await execute_camera_wallpaper_intent(
        intent,
        execute_tool_fn=fake_exec,
        wallpaper_manager=wm,
        refresh_screen_fn=fake_refresh,
        sleep_fn=_noop_sleep,
        photo_search_dirs=[pb_dir],
    )

    assert res["ok"] is True
    assert res["action"] == "take_photo"
    assert res["spoken_ack"] == ACK_TAKE_PHOTO
    assert res["photo_path"] == str(created_photo.resolve())
    assert tool_calls == [
        ("open_app", {"app": "Photo Booth"}),
        ("click", {"ref": "e7"}),
    ]
    assert wm.load_last_photo() == created_photo.resolve()


@pytest.mark.asyncio
async def test_execute_take_photo_falls_back_to_return_key_when_no_shutter_ref(
    tmp_path: pathlib.Path,
) -> None:
    state_dir = tmp_path / "state"
    pb_dir = tmp_path / "pb"
    pb_dir.mkdir()
    wm = WallpaperManager(state_dir=state_dir, allowed_roots=[tmp_path])
    tool_calls: list[tuple[str, dict[str, Any]]] = []
    captured = pb_dir / "shot_01.jpg"
    sleep_calls = {"count": 0}

    async def fake_exec(tool: str, args: dict[str, Any]) -> dict[str, Any]:
        tool_calls.append((tool, args))
        return {"ok": True}

    async def fake_sleep(_sec: float) -> None:
        sleep_calls["count"] += 1
        # Simulate Photo Booth writing the photo on poll #2 after countdown
        if sleep_calls["count"] == 2:
            _make_image(captured)
            ts = time.time() + 1.0
            os.utime(captured, (ts, ts))

    intent = detect_camera_wallpaper_intent("take a photo")
    assert intent is not None
    res = await execute_camera_wallpaper_intent(
        intent,
        execute_tool_fn=fake_exec,
        wallpaper_manager=wm,
        refresh_screen_fn=None,
        sleep_fn=fake_sleep,
        photo_search_dirs=[pb_dir],
    )

    assert res["ok"] is True
    assert res["photo_path"] == str(captured.resolve())
    assert tool_calls == [
        ("open_app", {"app": "Photo Booth"}),
        ("press_keys", {"keys": "return"}),
    ]
    assert wm.load_last_photo() == captured.resolve()


@pytest.mark.asyncio
async def test_execute_open_photo_falls_back_to_static_open_preview(
    tmp_path: pathlib.Path,
) -> None:
    state_dir = tmp_path / "state"
    photo = _make_image(tmp_path / "Pictures" / "berlin.jpg")
    runner_calls: list[tuple[str, ...]] = []

    def fake_runner(argv: tuple[str, ...]) -> tuple[int, str, str]:
        runner_calls.append(argv)
        return (0, "", "")

    wm = WallpaperManager(state_dir=state_dir, runner=fake_runner, allowed_roots=[tmp_path])
    wm.save_last_photo(photo)

    async def failing_open_file(tool: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool == "open_file":
            return {"ok": False, "detail": "Path outside DEFAULT_ALLOWED_FILE_ROOTS"}
        return {"ok": True}

    intent = detect_camera_wallpaper_intent("open this picture")
    assert intent is not None
    res = await execute_camera_wallpaper_intent(
        intent,
        execute_tool_fn=failing_open_file,
        wallpaper_manager=wm,
        sleep_fn=_noop_sleep,
    )

    assert res["ok"] is True
    assert res["action"] == "open_photo"
    assert res["photo_path"] == str(photo.resolve())
    assert runner_calls == [("/usr/bin/open", "-a", "Preview", "--", str(photo.resolve()))]


@pytest.mark.asyncio
async def test_full_camera_to_preview_to_wallpaper_and_restore_journey(
    tmp_path: pathlib.Path,
) -> None:
    state_dir = tmp_path / "state"
    pb_dir = tmp_path / "PhotoBooth"
    pb_dir.mkdir()
    original_wp = _make_image(tmp_path / "original.heic")
    captured_photo = pb_dir / "berlin_crowd.jpg"
    desktop_state = {"wallpaper": str(original_wp.resolve())}

    def fake_runner(argv: tuple[str, ...]) -> tuple[int, str, str]:
        if argv[0] == "/usr/bin/osascript":
            if argv[2] == _GET_WALLPAPERS_AS:
                return (0, desktop_state["wallpaper"], "")
            if argv[2] == _SET_WALLPAPER_AS:
                desktop_state["wallpaper"] = argv[4]
                return (0, "", "")
        if argv[0] == "/usr/bin/open":
            return (0, "", "")
        raise AssertionError(f"Unexpected runner argv: {argv}")

    wm = WallpaperManager(state_dir=state_dir, runner=fake_runner, allowed_roots=[tmp_path])
    recorded_tools: list[tuple[str, dict[str, Any]]] = []

    async def fake_exec(tool: str, args: dict[str, Any]) -> dict[str, Any]:
        recorded_tools.append((tool, args))
        if tool == "press_keys" and args.get("keys") == "return":
            _make_image(captured_photo)
            ts = time.time() + 1.0
            os.utime(captured_photo, (ts, ts))
        return {"ok": True}

    # 1. Open camera
    i1 = detect_camera_wallpaper_intent("Hey Bip, open camera")
    assert i1 is not None
    r1 = await execute_camera_wallpaper_intent(
        i1,
        execute_tool_fn=fake_exec,
        wallpaper_manager=wm,
        sleep_fn=_noop_sleep,
    )
    assert r1["ok"] is True
    assert r1["action"] == "open_camera"

    # 2. Take photo
    i2 = detect_camera_wallpaper_intent("take a picture")
    assert i2 is not None
    r2 = await execute_camera_wallpaper_intent(
        i2,
        execute_tool_fn=fake_exec,
        wallpaper_manager=wm,
        sleep_fn=_noop_sleep,
        photo_search_dirs=[pb_dir],
    )
    assert r2["ok"] is True
    assert r2["spoken_ack"] == ACK_TAKE_PHOTO
    assert r2["photo_path"] == str(captured_photo.resolve())

    # 3. Open photo in Preview
    i3 = detect_camera_wallpaper_intent("open this picture")
    assert i3 is not None
    r3 = await execute_camera_wallpaper_intent(
        i3,
        execute_tool_fn=fake_exec,
        wallpaper_manager=wm,
        sleep_fn=_noop_sleep,
    )
    assert r3["ok"] is True
    assert r3["photo_path"] == str(captured_photo.resolve())

    # 4. Preview edits: zoom in, rotate right, crop, save
    edit_utterances = [
        ("make it bigger", ["cmd+=", "cmd+="], "Zooming right in!"),
        ("rotate it", ["cmd+r"], "Rotated it for you!"),
        ("crop the photo", ["cmd+k"], "Cropped and looking sharp!"),
        ("save it", ["cmd+s"], "Saved!"),
    ]
    for utt, expected_keys, expected_ack in edit_utterances:
        recorded_tools.clear()
        intent = detect_camera_wallpaper_intent(
            utt,
            front_app="Preview",
            last_photo_path=str(captured_photo),
        )
        assert intent is not None
        res = await execute_camera_wallpaper_intent(
            intent,
            execute_tool_fn=fake_exec,
            wallpaper_manager=wm,
            sleep_fn=_noop_sleep,
        )
        assert res["ok"] is True
        assert res["spoken_ack"] == expected_ack
        sent_keys = [args["keys"] for tool, args in recorded_tools if tool == "press_keys"]
        assert sent_keys == expected_keys

    # 5. Set wallpaper
    i5 = detect_camera_wallpaper_intent("use it as wallpaper")
    assert i5 is not None
    r5 = await execute_camera_wallpaper_intent(
        i5,
        execute_tool_fn=fake_exec,
        wallpaper_manager=wm,
        sleep_fn=_noop_sleep,
    )
    assert r5["ok"] is True
    assert r5["spoken_ack"] == ACK_SET_WALLPAPER
    assert desktop_state["wallpaper"] == str(captured_photo.resolve())
    assert wm.backup_path.exists()

    # 6. Restore original wallpaper
    i6 = detect_camera_wallpaper_intent("put my wallpaper back")
    assert i6 is not None
    r6 = await execute_camera_wallpaper_intent(
        i6,
        execute_tool_fn=fake_exec,
        wallpaper_manager=wm,
        sleep_fn=_noop_sleep,
    )
    assert r6["ok"] is True
    assert r6["spoken_ack"] == ACK_RESTORE_WALLPAPER
    assert desktop_state["wallpaper"] == str(original_wp.resolve())
    assert not wm.backup_path.exists()


@pytest.mark.asyncio
async def test_execute_missing_photo_and_unknown_action_fail_gracefully(
    tmp_path: pathlib.Path,
) -> None:
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    wm = WallpaperManager(state_dir=tmp_path / "state", allowed_roots=[tmp_path])

    async def fake_exec(tool: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True}

    open_intent = detect_camera_wallpaper_intent("open this photo")
    assert open_intent is not None
    r_open = await execute_camera_wallpaper_intent(
        open_intent,
        execute_tool_fn=fake_exec,
        wallpaper_manager=wm,
        sleep_fn=_noop_sleep,
        photo_search_dirs=[empty_dir],
    )
    assert r_open["ok"] is False
    assert r_open["photo_path"] is None

    wp_intent = detect_camera_wallpaper_intent("use it as wallpaper")
    assert wp_intent is not None
    r_wp = await execute_camera_wallpaper_intent(
        wp_intent,
        execute_tool_fn=fake_exec,
        wallpaper_manager=wm,
        sleep_fn=_noop_sleep,
        photo_search_dirs=[empty_dir],
    )
    assert r_wp["ok"] is False

    unknown = CameraWallpaperIntent(action="nonexistent")
    r_unk = await execute_camera_wallpaper_intent(
        unknown,
        execute_tool_fn=fake_exec,
        wallpaper_manager=wm,
        sleep_fn=_noop_sleep,
    )
    assert r_unk["ok"] is False


# ---------------------------------------------------------------------------
# 5. Static SAST / Aikido Hygiene Audit on core/camera_and_wallpaper.py
# ---------------------------------------------------------------------------


def test_camera_and_wallpaper_module_is_sast_clean() -> None:
    module_path = (
        pathlib.Path(__file__).resolve().parent.parent / "core" / "camera_and_wallpaper.py"
    )
    source = module_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(module_path))

    # Zero bare asserts outside tests/
    asserts = [node for node in ast.walk(tree) if isinstance(node, ast.Assert)]
    assert asserts == []

    # Zero shell keyword True, os.system calls, or hardcoded temp-dir literals
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "shell" and isinstance(kw.value, ast.Constant):
                    assert kw.value.value is not True
            if (
                isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "os"
            ):
                assert node.func.attr != "system"
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            val = node.value
            assert not val.startswith("/" + "tmp")
            assert not val.startswith("/private/" + "tmp")
