"""Hold-to-talk (29.11): Opt+B held = listening, released = the turn ends; silence never ends a held capture."""
import asyncio
from types import SimpleNamespace

from core import voice
from core.voice import LiveAudioController


def _ctl():
    ctl = LiveAudioController.__new__(LiveAudioController)
    ctl._state = ctl.STATE_IDLE_WAKE
    ctl._preroll = []
    ctl._capture_frames = []
    ctl._capture_source = "wake"
    ctl._holding = False
    ctl._release_tail_frames = None
    ctl.voice_out = None
    ctl.frame_ms = 20.0
    ctl.min_speech_ms = 200.0
    ctl.silence_end_ms = 1050.0
    ctl.max_capture_sec = 10.0
    ctl.initial_silence_timeout_sec = 3.5
    ctl.wake_engine = SimpleNamespace(enabled=False)
    ctl._logs = []
    ctl._log = ctl._logs.append
    ctl._loop = None
    ctl.is_echo_suppressed = lambda: False
    ctl._stop_tts_for_barge_in = lambda: False
    ctl._reset_vad = lambda: None
    ctl._drain_queue = lambda: None
    ctl.finished = 0

    async def finish():
        ctl.finished += 1
        ctl._state = ctl.STATE_TRANSCRIBING

    async def status(*_a, **_k):
        return None

    ctl._finish_capture_and_transcribe = finish
    ctl._emit_status = status
    return ctl


def test_held_capture_ignores_silence_and_ends_on_release():
    ctl = _ctl()
    assert ctl.trigger_ptt(source="ipc", emit_status=False, hold=True)
    assert ctl._holding
    ctl._capture_speech_frames = 30
    ctl._capture_silence_frames = 200  # 4 s of silence: a normal capture would have ended
    ctl._capture_post_frames = 300

    assert ctl.release_ptt()
    assert not ctl._holding
    tail = ctl._release_tail_frames
    assert tail == round(voice.HOLD_RELEASE_TAIL_MS / ctl.frame_ms)
    assert not ctl.release_ptt()  # a second release is a no-op


def test_release_without_hold_is_a_noop():
    ctl = _ctl()
    assert ctl.trigger_ptt(source="ipc", emit_status=False)
    assert not ctl._holding
    assert not ctl.release_ptt()


def test_opt_b_takes_over_a_hands_free_capture_and_holds():
    ctl = _ctl()
    ctl._state = ctl.STATE_CAPTURING
    ctl._capture_source = "hands_free"
    assert ctl.trigger_ptt(source="ipc", emit_status=False, hold=True)
    assert ctl._capture_source == "ipc" and ctl._holding


def test_repeat_press_while_holding_keeps_listening():
    ctl = _ctl()
    assert ctl.trigger_ptt(source="ipc", emit_status=False, hold=True)
    assert not ctl.trigger_ptt(source="ipc", emit_status=False, hold=True)
    assert ctl._holding


def test_daemon_defaults_to_hold_to_talk_only():
    from core import daemon

    assert daemon.HOLD_TO_TALK_ONLY is True
    assert "release_listen" in daemon._DAEMON_INCOMING_TYPES


def test_process_frame_keeps_a_held_capture_open_through_silence():
    ctl = _ctl()
    ctl._check_silent_mic_tcc = lambda frame: None
    ctl._eval_capture_vad = lambda frame: 0.0
    ctl._last_rms_emit_frame = 0
    ctl._capture_post_frames = 0
    ctl._capture_silence_frames = 0
    for name in ("capture_vad_threshold", "vad_threshold", "rms_threshold"):
        setattr(ctl, name, 0.5)
    assert ctl.trigger_ptt(source="ipc", emit_status=False, hold=True)
    ctl._capture_speech_frames = 30
    frame = [0.0] * 320

    async def run(n):
        for _ in range(n):
            await ctl.process_frame(frame)

    asyncio.run(run(300))  # 6 s of silence while held
    assert ctl.finished == 0 and ctl._state == ctl.STATE_CAPTURING
    assert ctl.release_ptt()
    asyncio.run(run(20))
    assert ctl.finished == 1


def test_whisper_loop_of_a_screen_label_is_dropped_but_real_commands_stay():
    from core.voice import _is_prompt_loop, build_initial_prompt

    prompt = build_initial_prompt(apps=["Google Chrome"], screen_labels=["More options for Tino Pi", "Directions"])
    loop = "Tino Pi More options for Tino Pi More options for Tino Pi More options for Tino Pi"
    assert _is_prompt_loop(loop, prompt)
    assert not _is_prompt_loop("click more options for Tino Pi", prompt)  # 'click' is not from the prompt
    assert not _is_prompt_loop("Directions", prompt)
    assert not _is_prompt_loop("open Slack, open Notes, open Slack again please", prompt)


def test_spotify_top_result_play_button_is_found_after_its_row():
    from core.pipelines import find_spotify_top_result_play_ref

    els = [
        {"ref": "e1", "role": "AXButton", "title": "Play"},  # the player bar: resumes the old track
        {"ref": "e6", "role": "AXComboBox", "title": "What do you want to play?"},
        {"ref": "e20", "role": "AXLink", "title": "Playlists"},
        {"ref": "e39", "role": "AXRow", "title": "Never Gonna Give You Up"},
        {"ref": "e40", "role": "AXStaticText", "title": "Playlists"},
        {"ref": "e43", "role": "AXLink", "title": "Never Gonna Give You Up"},
        {"ref": "e44", "role": "AXButton", "title": "Play"},
        {"ref": "e56", "role": "AXRow", "title": "Never, Never Gonna Give Ya Up"},
    ]
    assert find_spotify_top_result_play_ref(els, "Never Gonna Give You Up") == "e44"
    assert find_spotify_top_result_play_ref(els, "Bohemian Rhapsody") is None
    assert find_spotify_top_result_play_ref([], "x") is None



def test_spotify_play_button_found_when_query_names_the_artist_too():
    # 29.11 live tree on mbp for "AC DC Back in Black": the top result is titled "Back In Black".
    from core.pipelines import find_spotify_top_result_play_ref

    els = [
        {"ref": "e6", "role": "AXComboBox", "label": "What do you want to play?"},
        {"ref": "e20", "role": "AXLink", "label": "Playlists"},
        {"ref": "e39", "role": "AXRow", "label": "Back In Black"},
        {"ref": "e40", "role": "AXStaticText", "label": "Playlists"},
        {"ref": "e43", "role": "AXLink", "label": "Back In Black"},
        {"ref": "e44", "role": "AXButton", "label": "Play"},
        {"ref": "e49", "role": "AXLink", "label": "AC/DC"},
        {"ref": "e143", "role": "AXButton", "label": "Play"},
    ]
    assert find_spotify_top_result_play_ref(els, "AC DC Back in Black") == "e44"
    # A title covering less than half of the query (the artist alone) is not the song.
    assert find_spotify_top_result_play_ref(els[6:], "AC DC Back in Black") is None
