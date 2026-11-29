"""Runtime settings state & local model inventory for the Bib local engine.

The macOS app persists user preferences in `UserDefaults` (and cloud API keys in
macOS Keychain only) and pushes the active configuration to `POST /api/settings`.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from cloud_brain import (
    BrainMode,
    CloudProvider,
    CloudRoutingMode,
    DEFAULT_GEMINI_FAST_MODEL,
)

HotkeyBehavior = Literal["auto", "hold", "toggle"]
PlacementMode = Literal["notch", "screen_edge", "menu_bar_only"]
LanguageCode = Literal["en", "de", "tr"]
LocalModelTier = Literal["distil_2b", "fast_08b", "thinking_8b"]
ApprovalPolicy = Literal["always", "risky_only"]

# A 2FA phone stays editable this long after its last change, so typing it in Settings works.
PHONE_EDIT_GRACE_SEC = 60.0


def _format_size_mb(path: Path) -> float:
    try:
        return round(path.stat().st_size / (1024 * 1024), 1)
    except OSError:
        return 0.0


def _mask_phone(phone: str) -> str:
    cleaned = (phone or "").strip()
    if len(cleaned) <= 4:
        return "*" * len(cleaned)
    return f"{'*' * (len(cleaned) - 4)}{cleaned[-4:]}"


def _candidate_model_dirs() -> list[Path]:
    dirs: list[Path] = []
    env_dir = os.environ.get("PLOV_MODEL_DIR", "").strip()
    if env_dir:
        dirs.append(Path(env_dir).expanduser())
    for candidate in (
        Path.home() / ".cache" / "plov-models",
        Path.home() / ".cache" / "plov" / "models",
    ):
        if candidate not in dirs:
            dirs.append(candidate)
    return dirs


def inspect_local_models(
    *,
    active_tier: str = "distil_2b",
    trained_available: bool = False,
    llama_ready: bool = False,
    deep_ready: bool = False,
    model_dirs: list[Path] | None = None,
    whisper_dirs: list[Path] | None = None,
) -> list[dict[str, Any]]:
    """Inspect cached local GGUF tiers and Whisper large-v3-turbo download state."""
    search_dirs = model_dirs if model_dirs is not None else _candidate_model_dirs()
    gguf_files: list[Path] = []
    for d in search_dirs:
        if d.is_dir():
            for p in sorted(d.glob("*.gguf")):
                if p.is_file() and not p.name.endswith(".part"):
                    gguf_files.append(p)

    def _find_gguf(predicate) -> Path | None:
        for p in gguf_files:
            if predicate(p.name.lower()):
                return p
        return None

    path_2b = _find_gguf(lambda n: "2b" in n or "1.7b" in n or "distil" in n)
    path_08b = _find_gguf(lambda n: "0.8b" in n or "0.6b" in n)
    path_8b = _find_gguf(lambda n: ("8b" in n or "9b" in n) and "0.8b" not in n)

    # Whisper large-v3-turbo inspection across common local cache directories.
    w_dirs = whisper_dirs if whisper_dirs is not None else [
        Path.home() / ".cache" / "whisper",
        Path.home() / ".cache" / "plov-models",
        Path.home() / ".cache" / "plov" / "models",
        Path("/opt/homebrew/share/whisper-cpp"),
    ]
    whisper_turbo_path: Path | None = None
    whisper_alt_path: Path | None = None
    for d in w_dirs:
        if not d.is_dir():
            continue
        for p in sorted(d.iterdir()):
            if not p.is_file() or p.name.endswith(".part"):
                continue
            low = p.name.lower()
            if "large-v3-turbo" in low or "large_v3_turbo" in low:
                whisper_turbo_path = p
                break
            if (
                whisper_alt_path is None
                and (low.endswith(".pt") or low.endswith(".bin"))
                and ("whisper" in low or "ggml-" in low or low in {"base.pt", "base.en.pt", "small.pt", "medium.pt"})
            ):
                whisper_alt_path = p
        if whisper_turbo_path is not None:
            break

    whisper_state = "downloaded" if whisper_turbo_path else ("fallback_cached" if whisper_alt_path else "not_downloaded")
    whisper_file = whisper_turbo_path.name if whisper_turbo_path else (whisper_alt_path.name if whisper_alt_path else "ggml-large-v3-turbo.bin")
    whisper_size = _format_size_mb(whisper_turbo_path) if whisper_turbo_path else (_format_size_mb(whisper_alt_path) if whisper_alt_path else 0.0)

    return [
        {
            "id": "distil_2b",
            "name": "Distil 2B",
            "subtitle": "Default fast computer-use & chat (Qwen3.5-2B)",
            "kind": "llm",
            "downloaded": path_2b is not None or trained_available,
            "download_state": "ready" if (path_2b is not None or trained_available) else "not_downloaded",
            "loaded": llama_ready and active_tier == "distil_2b",
            "active": active_tier == "distil_2b",
            "file_name": path_2b.name if path_2b else "Qwen3.5-2B-Q4_K_M.gguf",
            "size_mb": _format_size_mb(path_2b) if path_2b else 1280.0,
            "offline": True,
        },
        {
            "id": "fast_08b",
            "name": "0.8B Ultra-Fast",
            "subtitle": "Lightweight low-RAM local tier (Qwen3.5-0.8B)",
            "kind": "llm",
            "downloaded": path_08b is not None,
            "download_state": "ready" if path_08b is not None else "not_downloaded",
            "loaded": llama_ready and active_tier == "fast_08b",
            "active": active_tier == "fast_08b",
            "file_name": path_08b.name if path_08b else "Qwen3.5-0.8B-Q4_K_M.gguf",
            "size_mb": _format_size_mb(path_08b) if path_08b else 532.0,
            "offline": True,
        },
        {
            "id": "thinking_8b",
            "name": "8B Thinking",
            "subtitle": "Lazy deep local reasoning & Teach Mode (Qwen3-8B)",
            "kind": "llm",
            "downloaded": path_8b is not None,
            "download_state": "ready" if path_8b is not None else "not_downloaded",
            "loaded": deep_ready,
            "active": active_tier == "thinking_8b",
            "file_name": path_8b.name if path_8b else "Qwen3-8B-Q4_K_M.gguf",
            "size_mb": _format_size_mb(path_8b) if path_8b else 4795.0,
            "offline": True,
        },
        {
            "id": "whisper_large_v3_turbo",
            "name": "Whisper large-v3-turbo",
            "subtitle": "Local multilingual speech-to-text (DE / EN / TR)",
            "kind": "stt",
            "downloaded": whisper_turbo_path is not None,
            "download_state": whisper_state,
            "loaded": whisper_turbo_path is not None or whisper_alt_path is not None,
            "active": True,
            "file_name": whisper_file,
            "size_mb": whisper_size if whisper_size > 0 else 809.0,
            "offline": True,
        },
    ]


@dataclass
class EngineSettingsStore:
    """In-memory runtime settings synchronized from the macOS Bib Settings window."""

    # General
    hotkey_behavior: HotkeyBehavior = "auto"
    placement: PlacementMode = "notch"
    launch_at_login: bool = False

    # Voice
    language: LanguageCode = "en"
    voice_enabled: bool = True
    voice_volume: float = 0.85
    mute_during_recording: bool = True
    mic_device_uid: str = "system_default"
    output_device_uid: str = "system_default"

    # Models (Brain picker: Offline default, Gemini online, or Auto)
    brain_mode: BrainMode = "offline"
    local_tier: LocalModelTier = "distil_2b"
    cloud_enabled: bool = False
    cloud_provider: CloudProvider = "gemini"
    cloud_model: str = DEFAULT_GEMINI_FAST_MODEL
    cloud_routing_mode: CloudRoutingMode = "auto_reasoning"
    allow_screen_context_to_cloud: bool = False

    # Personality
    spicy_mode: bool = True
    roast_level: int = 2

    # Safety
    # Safe actions run without asking; destructive, sending, money and 2FA actions still confirm.
    approval_policy: ApprovalPolicy = "risky_only"
    vonage_phone: str = ""
    dry_run: bool = False

    # Privacy & Partners
    offline_only: bool = False
    tavily_enabled: bool = False
    clickhouse_memory_enabled: bool = True

    # Browser mode (Safari + Chrome). Profile values only ever fill fields after approval.
    browser_mode_enabled: bool = True
    browser_profile_name: str = ""
    browser_profile_email: str = ""

    # Live connectivity hint from macOS NWPathMonitor
    network_online: bool = True

    # 2FA guard state, not user settings (see changes_needing_2fa).
    _synced_once: bool = field(default=False, repr=False)
    _phone_changed_at: float = field(default=0.0, repr=False)

    def changes_needing_2fa(self, patch: dict[str, Any], *, env_phone: str = "", now: float | None = None) -> list[str]:
        """Fields in `patch` that would weaken 2FA safety, so they need a fresh verified 2FA.

        Re-pointing the effective 2FA number (this phone, else `env_phone` from the environment)
        would redirect 2FA codes, and moving `approval_policy` from "always" to "risky_only" lets
        actions run unapproved. The first sync is trusted: settings live in memory only and the
        app pushes its saved values the moment it connects to a freshly started engine.
        """
        if not self._synced_once:
            return []
        now = time.monotonic() if now is None else now
        guarded: list[str] = []
        new_phone = patch.get("vonage_phone")
        current_target = self.vonage_phone or env_phone
        if (
            isinstance(new_phone, str)
            and current_target
            and (new_phone.strip() or env_phone) != current_target
            and now - self._phone_changed_at > PHONE_EDIT_GRACE_SEC
        ):
            guarded.append("vonage_phone")
        if self.approval_policy == "always" and patch.get("approval_policy") == "risky_only":
            guarded.append("approval_policy")
        return guarded

    def update(self, patch: dict[str, Any], *, env_phone: str = "") -> dict[str, Any]:
        """Apply a partial settings dictionary with safe validation and clamping."""
        if patch.get("hotkey_behavior") in ("auto", "hold", "toggle"):
            self.hotkey_behavior = patch["hotkey_behavior"]
        if patch.get("placement") in ("notch", "screen_edge", "menu_bar_only"):
            self.placement = patch["placement"]
        if "launch_at_login" in patch and patch["launch_at_login"] is not None:
            self.launch_at_login = bool(patch["launch_at_login"])

        if patch.get("language") in ("en", "de", "tr"):
            self.language = patch["language"]
        if "voice_enabled" in patch and patch["voice_enabled"] is not None:
            self.voice_enabled = bool(patch["voice_enabled"])
        if "voice_volume" in patch and patch["voice_volume"] is not None:
            try:
                self.voice_volume = round(max(0.0, min(1.0, float(patch["voice_volume"]))), 2)
            except (TypeError, ValueError):
                pass
        if "mute_during_recording" in patch and patch["mute_during_recording"] is not None:
            self.mute_during_recording = bool(patch["mute_during_recording"])
        if isinstance(patch.get("mic_device_uid"), str) and patch["mic_device_uid"].strip():
            self.mic_device_uid = patch["mic_device_uid"].strip()
        if isinstance(patch.get("output_device_uid"), str) and patch["output_device_uid"].strip():
            self.output_device_uid = patch["output_device_uid"].strip()

        if patch.get("brain_mode") in ("offline", "gemini", "auto"):
            self.brain_mode = patch["brain_mode"]
            if "cloud_enabled" not in patch or patch["cloud_enabled"] is None:
                self.cloud_enabled = self.brain_mode != "offline"
        if patch.get("local_tier") in ("distil_2b", "fast_08b", "thinking_8b"):
            self.local_tier = patch["local_tier"]
        if "cloud_enabled" in patch and patch["cloud_enabled"] is not None:
            self.cloud_enabled = bool(patch["cloud_enabled"])
            if "brain_mode" not in patch or patch["brain_mode"] is None:
                if not self.cloud_enabled:
                    self.brain_mode = "offline"
                elif self.brain_mode == "offline":
                    self.brain_mode = "auto"
        if patch.get("cloud_provider") in ("anthropic", "gemini"):
            self.cloud_provider = patch["cloud_provider"]
        if isinstance(patch.get("cloud_model"), str) and patch["cloud_model"].strip():
            self.cloud_model = patch["cloud_model"].strip()
        if patch.get("cloud_routing_mode") in ("auto_reasoning", "explicit_only"):
            self.cloud_routing_mode = patch["cloud_routing_mode"]
        if "allow_screen_context_to_cloud" in patch and patch["allow_screen_context_to_cloud"] is not None:
            self.allow_screen_context_to_cloud = bool(patch["allow_screen_context_to_cloud"])

        if "spicy_mode" in patch and patch["spicy_mode"] is not None:
            self.spicy_mode = bool(patch["spicy_mode"])
        if "roast_level" in patch and patch["roast_level"] is not None:
            try:
                self.roast_level = max(1, min(3, int(patch["roast_level"])))
            except (TypeError, ValueError):
                pass

        if patch.get("approval_policy") in ("always", "risky_only"):
            self.approval_policy = patch["approval_policy"]
        if isinstance(patch.get("vonage_phone"), str) and patch["vonage_phone"].strip() != self.vonage_phone:
            new_phone = patch["vonage_phone"].strip()
            # Only a real change of the effective 2FA number opens the edit window; writing the
            # env fallback number itself must not, or it would unlock re-pointing for free.
            if (new_phone or env_phone) != (self.vonage_phone or env_phone):
                self._phone_changed_at = time.monotonic()
            self.vonage_phone = new_phone
        if "dry_run" in patch and patch["dry_run"] is not None:
            self.dry_run = bool(patch["dry_run"])

        if "offline_only" in patch and patch["offline_only"] is not None:
            self.offline_only = bool(patch["offline_only"])
        if "tavily_enabled" in patch and patch["tavily_enabled"] is not None:
            self.tavily_enabled = bool(patch["tavily_enabled"])
        if "clickhouse_memory_enabled" in patch and patch["clickhouse_memory_enabled"] is not None:
            self.clickhouse_memory_enabled = bool(patch["clickhouse_memory_enabled"])
        if "network_online" in patch and patch["network_online"] is not None:
            self.network_online = bool(patch["network_online"])

        if "browser_mode_enabled" in patch and patch["browser_mode_enabled"] is not None:
            self.browser_mode_enabled = bool(patch["browser_mode_enabled"])
        if isinstance(patch.get("browser_profile_name"), str):
            self.browser_profile_name = patch["browser_profile_name"].strip()[:120]
        if isinstance(patch.get("browser_profile_email"), str):
            self.browser_profile_email = patch["browser_profile_email"].strip()[:254]

        self._synced_once = True
        return self.to_dict()

    def to_dict(self) -> dict[str, Any]:
        return {
            "hotkey_behavior": self.hotkey_behavior,
            "placement": self.placement,
            "launch_at_login": self.launch_at_login,
            "language": self.language,
            "voice_enabled": self.voice_enabled,
            "voice_volume": self.voice_volume,
            "mute_during_recording": self.mute_during_recording,
            "mic_device_uid": self.mic_device_uid,
            "output_device_uid": self.output_device_uid,
            "brain_mode": "offline" if self.offline_only else self.brain_mode,
            "local_tier": self.local_tier,
            "cloud_enabled": self.cloud_enabled and not self.offline_only,
            "cloud_provider": self.cloud_provider,
            "cloud_model": self.cloud_model,
            "cloud_routing_mode": self.cloud_routing_mode,
            "allow_screen_context_to_cloud": self.allow_screen_context_to_cloud,
            "spicy_mode": self.spicy_mode,
            "roast_level": self.roast_level,
            "approval_policy": self.approval_policy,
            "vonage_phone_configured": bool(self.vonage_phone),
            "vonage_phone_masked": _mask_phone(self.vonage_phone),
            "dry_run": self.dry_run,
            "offline_only": self.offline_only,
            "tavily_enabled": self.tavily_enabled and not self.offline_only,
            "clickhouse_memory_enabled": self.clickhouse_memory_enabled,
            "network_online": self.network_online,
            "browser_mode_enabled": self.browser_mode_enabled,
            "browser_profile_name": self.browser_profile_name,
            "browser_profile_email": self.browser_profile_email,
        }
