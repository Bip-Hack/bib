"""v1.0.4: take_photo succeeds only on a NEW Photo Booth file; crop edits a COPY via sips.

Fake Photo Booth = a fake `execute_tool_fn` that writes (or does not write) a new image into
a temp capture folder. Crop tests use a generated PNG (never a real photo) and real
`/usr/bin/sips`, skipped where sips is absent.
"""

from __future__ import annotations

import pathlib
import shutil
import struct
import zlib
from typing import Any

import pytest

from core.camera_and_wallpaper import (
    ACK_TAKE_PHOTO,
    WallpaperManager,
    compute_crop_box,
    crop_image_copy,
    detect_camera_wallpaper_intent,
    detect_crop_mode,
    execute_camera_wallpaper_intent,
    find_shutter_button_center,
    read_image_size,
)

HAS_SIPS = shutil.which("sips") is not None or pathlib.Path("/usr/bin/sips").exists()


async def _noop_sleep(_s: float) -> None:
    return None


def _png(path: pathlib.Path, w: int, h: int) -> pathlib.Path:
    """Write a real RGB gradient PNG (generated, no camera data)."""
    rows = b"".join(
        b"\x00" + b"".join(bytes([x * 255 // w, y * 255 // h, 128]) for x in range(w))
        for y in range(h)
    )

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )
    return path


def _pb_screen(front: str = "Photo Booth") -> dict[str, Any]:
    return {
        "front_app": front,
        "elements": [
            {"ref": "e2", "role": "AXButton", "title": "Effects"},
            {
                "ref": "e4",
                "role": "AXButton",
                "title": "Take Photo",
                "rect": {"x": 600.0, "y": 700.0, "w": 40.0, "h": 40.0},
            },
        ],
    }


class FakePhotoBooth:
    """Records tool calls; writes a new photo on the configured trigger (or never)."""

    def __init__(self, pb_dir: pathlib.Path, *, fires_on: str | None) -> None:
        self.pb_dir = pb_dir
        self.fires_on = fires_on
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.clicks: list[tuple[float, float]] = []
        self.shots = 0

    def _shoot(self) -> None:
        self.shots += 1
        (self.pb_dir / f"Photo on 29.11.26 at 09.3{self.shots}.jpg").write_bytes(b"\xff\xd8jpeg")

    async def exec(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((tool, dict(args)))
        if self.fires_on == "cmd+t" and tool == "press_keys" and args.get("keys") == "cmd+t":
            self._shoot()
        return {"ok": True}

    def click(self, x: float, y: float) -> bool:
        self.clicks.append((x, y))
        if self.fires_on == "cgevent":
            self._shoot()
        return True

    async def refresh(self) -> dict[str, Any]:
        return _pb_screen()


def _wm(tmp_path: pathlib.Path) -> WallpaperManager:
    return WallpaperManager(state_dir=tmp_path / "state", allowed_roots=[tmp_path])


async def _take(tmp_path: pathlib.Path, booth: FakePhotoBooth, wm: WallpaperManager, **kw: Any):
    intent = detect_camera_wallpaper_intent("can you make a picture")
    assert intent is not None and intent.action == "take_photo"
    return await execute_camera_wallpaper_intent(
        intent,
        execute_tool_fn=booth.exec,
        wallpaper_manager=wm,
        refresh_screen_fn=kw.pop("refresh", booth.refresh),
        sleep_fn=_noop_sleep,
        photo_search_dirs=[booth.pb_dir],
        pointer_click_fn=booth.click,
        **kw,
    )


# ---------------------------------------------------------------------------
# take_photo
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_take_photo_cmd_t_new_file_is_success_and_becomes_it(tmp_path: pathlib.Path) -> None:
    pb = tmp_path / "pb"
    pb.mkdir()
    (pb / "old.jpg").write_bytes(b"\xff\xd8old")
    booth = FakePhotoBooth(pb, fires_on="cmd+t")
    wm = _wm(tmp_path)

    res = await _take(tmp_path, booth, wm)

    assert res["ok"] is True and res["verified"] is True
    assert res["spoken_ack"] == ACK_TAKE_PHOTO
    assert booth.calls == [("open_app", {"app": "Photo Booth"}), ("press_keys", {"keys": "cmd+t"})]
    assert booth.clicks == []
    assert pathlib.Path(res["photo_path"]).name == "Photo on 29.11.26 at 09.31.jpg"
    # "it" for open / make it bigger / wallpaper is the new photo
    assert wm.load_last_photo() == (pb / "Photo on 29.11.26 at 09.31.jpg").resolve()
    # never the old clipboard path, never an AX click on the shutter
    assert not any(t == "click" or a.get("keys") == "cmd+c" for t, a in booth.calls)


@pytest.mark.asyncio
async def test_take_photo_no_new_file_retries_cgevent_click_then_succeeds(
    tmp_path: pathlib.Path,
) -> None:
    pb = tmp_path / "pb"
    pb.mkdir()
    booth = FakePhotoBooth(pb, fires_on="cgevent")
    res = await _take(tmp_path, booth, _wm(tmp_path))

    assert res["ok"] is True
    assert booth.clicks == [(620.0, 720.0)]  # centre of the shutter rect
    assert [t["tool"] for t in res["tools"]] == ["open_app", "press_keys", "cgevent_click"]


@pytest.mark.asyncio
async def test_take_photo_no_new_file_fails_honestly(tmp_path: pathlib.Path) -> None:
    pb = tmp_path / "pb"
    pb.mkdir()
    (pb / "old.jpg").write_bytes(b"\xff\xd8old")
    booth = FakePhotoBooth(pb, fires_on=None)
    wm = _wm(tmp_path)
    wm.save_last_photo(pb / "old.jpg")

    res = await _take(tmp_path, booth, wm)

    assert res["ok"] is False and res["verified"] is False
    assert res["photo_path"] is None
    assert "No new photo" in res["detail"] and "cgevent_click" in res["detail"]
    assert res["spoken_ack"] != ACK_TAKE_PHOTO
    assert len(booth.clicks) == 1  # exactly one retry
    assert wm.load_last_photo() == (pb / "old.jpg").resolve()  # "it" unchanged


@pytest.mark.asyncio
async def test_take_photo_without_shutter_rect_fails_after_cmd_t(tmp_path: pathlib.Path) -> None:
    pb = tmp_path / "pb"
    pb.mkdir()
    booth = FakePhotoBooth(pb, fires_on=None)

    async def no_rect() -> dict[str, Any]:
        return {"front_app": "Photo Booth", "elements": []}

    res = await _take(tmp_path, booth, _wm(tmp_path), refresh=no_rect)
    assert res["ok"] is False
    assert booth.clicks == []
    assert "no shutter rect" in res["detail"]


@pytest.mark.asyncio
async def test_take_photo_refuses_when_photo_booth_never_front(tmp_path: pathlib.Path) -> None:
    pb = tmp_path / "pb"
    pb.mkdir()
    booth = FakePhotoBooth(pb, fires_on="cmd+t")

    async def finder() -> dict[str, Any]:
        return {"front_app": "Finder", "elements": []}

    res = await _take(tmp_path, booth, _wm(tmp_path), refresh=finder)
    assert res["ok"] is False
    assert "not frontmost" in res["detail"]
    assert not any(t == "press_keys" for t, _ in booth.calls)  # no cmd+t into Finder


@pytest.mark.asyncio
async def test_take_photo_unreadable_folder_is_not_success(tmp_path: pathlib.Path) -> None:
    pb = tmp_path / "pb"
    pb.mkdir()
    booth = FakePhotoBooth(pb, fires_on=None)
    pb.chmod(0o000)
    try:
        res = await _take(tmp_path, booth, _wm(tmp_path))
    finally:
        pb.chmod(0o755)
    assert res["ok"] is False
    assert "not readable" in res["detail"]


@pytest.mark.asyncio
async def test_take_photo_menu_fallback_when_chord_cannot_be_sent(tmp_path: pathlib.Path) -> None:
    pb = tmp_path / "pb"
    pb.mkdir()
    calls: list[tuple[str, dict[str, Any]]] = []

    async def exec_(tool: str, args: dict[str, Any]) -> dict[str, Any]:
        calls.append((tool, args))
        if tool == "press_keys":
            return {"ok": False, "detail": "keys blocked"}
        if tool == "invoke_menu":
            (pb / "Photo on menu.jpg").write_bytes(b"\xff\xd8")
        return {"ok": True}

    intent = detect_camera_wallpaper_intent("take a photo")
    assert intent is not None
    res = await execute_camera_wallpaper_intent(
        intent,
        execute_tool_fn=exec_,
        wallpaper_manager=_wm(tmp_path),
        refresh_screen_fn=lambda: _pb_screen(),
        sleep_fn=_noop_sleep,
        photo_search_dirs=[pb],
        pointer_click_fn=lambda _x, _y: True,
    )
    assert res["ok"] is True
    assert ("invoke_menu", {"path": ["File", "Take Photo"]}) in calls


def test_shutter_center_from_rect() -> None:
    assert find_shutter_button_center(_pb_screen()) == (620.0, 720.0)
    assert find_shutter_button_center({"front_app": "Photo Booth", "elements": []}) is None


@pytest.mark.parametrize(
    "utterance",
    [
        "can you make a picture",
        "Great, can you make a picture",
        "Hey babe, make a picture",
        "Can you please make a picture",
        "take a picture",
        "take a photo",
        "make a photo",
        "make photo",
        "snap a pic",
        "take a pitcure",
        "take me a quick photo",
        "make a selfie please",
        "say cheese",
    ],
)
def test_photo_phrasings_route_to_deterministic_take_photo(utterance: str) -> None:
    intent = detect_camera_wallpaper_intent(utterance, front_app="Photo Booth")
    assert intent is not None and intent.action == "take_photo"


@pytest.mark.parametrize(
    "utterance",
    ["take a screenshot", "make it bigger", "make the picture bigger", "make a picture bigger"],
)
def test_non_shutter_phrasings_do_not_take_photo(utterance: str) -> None:
    intent = detect_camera_wallpaper_intent(
        utterance, front_app="Preview", last_photo_path="/x.jpg"
    )
    assert intent is None or intent.action != "take_photo"


# ---------------------------------------------------------------------------
# crop
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("utterance", "mode"),
    [
        ("okay can you crop it", "square"),
        ("can you crop the picture", "square"),
        ("crop to a square", "square"),
        ("crop it a bit", "tighter"),
        ("crop it tighter", "tighter"),
        ("crop the left half", "half_left"),
        ("crop the right half", "half_right"),
        ("crop the top half", "half_top"),
        ("crop the bottom half", "half_bottom"),
        ("crop it to 16:9", "wide"),
        ("crop it to portrait", "portrait"),
    ],
)
def test_crop_phrasings_detect_crop_and_mode(utterance: str, mode: str) -> None:
    intent = detect_camera_wallpaper_intent(
        utterance, front_app="Preview", last_photo_path="/x.jpg"
    )
    assert intent is not None and (intent.action, intent.sub_action) == ("edit_photo", "crop")
    assert detect_crop_mode(intent.normalized_utterance) == mode


def test_compute_crop_box_shapes() -> None:
    assert compute_crop_box(1280, 720, "square") == (720, 720, 280, 0)
    assert compute_crop_box(1000, 500, "tighter") == (800, 400, 100, 50)
    assert compute_crop_box(1000, 500, "half_right") == (500, 500, 500, 0)
    assert compute_crop_box(1000, 500, "half_bottom") == (1000, 250, 0, 250)
    assert compute_crop_box(1600, 1200, "wide") == (1600, 900, 0, 150)
    assert compute_crop_box(1280, 720, "portrait") == (540, 720, 370, 0)
    # already square -> still a visible change
    assert compute_crop_box(500, 500, "square") == (400, 400, 50, 50)


@pytest.mark.skipif(not HAS_SIPS, reason="needs /usr/bin/sips (macOS)")
def test_crop_image_copy_writes_copy_and_keeps_original(tmp_path: pathlib.Path) -> None:
    src = _png(tmp_path / "pb" / "Photo on 29.11.26.png", 64, 36)
    before = src.read_bytes()
    out, in_size, out_size = crop_image_copy(src, tmp_path / "Bip", "square")
    assert in_size == (64, 36) and out_size == (36, 36)
    assert out.name == "Photo on 29.11.26 cropped.png" and out.parent == tmp_path / "Bip"
    assert src.read_bytes() == before
    out2, _, size2 = crop_image_copy(out, tmp_path / "Bip", "half_left")
    assert out2.name == "Photo on 29.11.26 cropped 2.png" and size2 == (18, 36)


@pytest.mark.skipif(not HAS_SIPS, reason="needs /usr/bin/sips (macOS)")
@pytest.mark.asyncio
async def test_execute_crop_opens_copy_and_moves_it(tmp_path: pathlib.Path) -> None:
    src = _png(tmp_path / "pb" / "selfie.png", 80, 40)
    runner_calls: list[tuple[str, ...]] = []

    def runner(argv: tuple[str, ...]) -> tuple[int, str, str]:
        runner_calls.append(argv)
        return (0, "", "")

    wm = WallpaperManager(state_dir=tmp_path / "state", runner=runner, allowed_roots=[tmp_path])
    wm.save_last_photo(src)
    calls: list[tuple[str, dict[str, Any]]] = []

    async def exec_(tool: str, args: dict[str, Any]) -> dict[str, Any]:
        calls.append((tool, args))
        return {"ok": True}

    async def preview_screen() -> dict[str, Any]:
        return {"front_app": "Preview", "window_title": "selfie.png", "elements": []}

    intent = detect_camera_wallpaper_intent(
        "okay can you crop it", front_app="Preview", last_photo_path=str(src)
    )
    assert intent is not None
    res = await execute_camera_wallpaper_intent(
        intent,
        execute_tool_fn=exec_,
        wallpaper_manager=wm,
        refresh_screen_fn=preview_screen,
        sleep_fn=_noop_sleep,
        photo_search_dirs=[tmp_path / "pb"],
    )
    assert res["ok"] is True and res["verified"] is True
    out = pathlib.Path(res["photo_path"])
    assert read_image_size(out) == (40, 40)
    assert read_image_size(src) == (80, 40)
    assert wm.load_last_photo() == out.resolve()  # "it" is now the cropped copy
    assert ("press_keys", {"keys": "cmd+w"}) in calls  # original's Preview window replaced
    assert not any(a.get("keys") == "cmd+k" for _, a in calls)
    assert runner_calls and runner_calls[-1][:3] == ("/usr/bin/open", "-a", "Preview")


@pytest.mark.asyncio
async def test_execute_crop_unreadable_image_fails_honestly(tmp_path: pathlib.Path) -> None:
    bogus = tmp_path / "pb" / "bogus.jpg"
    bogus.parent.mkdir(parents=True)
    bogus.write_bytes(b"not an image")
    wm = _wm(tmp_path)
    wm.save_last_photo(bogus)
    intent = detect_camera_wallpaper_intent(
        "crop it", front_app="Preview", last_photo_path=str(bogus)
    )
    assert intent is not None

    async def exec_(_t: str, _a: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True}

    res = await execute_camera_wallpaper_intent(
        intent, execute_tool_fn=exec_, wallpaper_manager=wm, sleep_fn=_noop_sleep
    )
    assert res["ok"] is False and res["verified"] is False
    assert wm.load_last_photo() == bogus.resolve()


@pytest.mark.asyncio
async def test_keystroke_edit_refuses_when_preview_not_front(tmp_path: pathlib.Path) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    async def exec_(tool: str, args: dict[str, Any]) -> dict[str, Any]:
        calls.append((tool, args))
        return {"ok": True}

    async def finder() -> dict[str, Any]:
        return {"front_app": "Finder", "elements": []}

    intent = detect_camera_wallpaper_intent(
        "zoom in", front_app="Preview", last_photo_path="/x.jpg"
    )
    assert intent is not None and intent.sub_action == "zoom_in"
    res = await execute_camera_wallpaper_intent(
        intent,
        execute_tool_fn=exec_,
        wallpaper_manager=_wm(tmp_path),
        refresh_screen_fn=finder,
        sleep_fn=_noop_sleep,
    )
    assert res["ok"] is False and calls == []


@pytest.mark.parametrize("front", ["Photo Booth", "Preview"])
def test_open_it_opens_the_photo_when_photo_apps_are_front(front: str) -> None:
    for utt in ("open it", "can you open it", "show me that"):
        intent = detect_camera_wallpaper_intent(utt, front_app=front, last_photo_path="/x.jpg")
        assert intent is not None and intent.action == "open_photo"


def test_open_it_elsewhere_is_not_hijacked() -> None:
    assert (
        detect_camera_wallpaper_intent("open it", front_app="Finder", last_photo_path="/x.jpg")
        is None
    )
