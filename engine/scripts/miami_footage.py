#!/usr/bin/env python3
"""Locate, download, or generate the Miami vacation demo footage for BIP's `make_reel` skill.

Footage stays in Google Drive / iCloud Drive (never committed as multi-MB video binaries to git).
Use this helper to:
  1. Locate existing clips in Google Drive / iCloud Drive / $BIP_REEL_FOOTAGE_DIR (`--status`).
  2. Copy or symlink clips into a local workspace directory (`--dest ~/Movies/BIP-Miami-Trip`).
  3. Download a packaged clip archive from a configurable URL (`--download-url <url>`).
  4. Regenerate the 11 fictional Miami clips via Google's Gemini Omni Flash Interactions API
     (`--generate`, reading GEMINI_API_KEY or `--key-file`, never logging or storing the key).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from make_reel import discover_footage_dir, discover_local_music, list_video_clips  # noqa: E402

OMNI_MODEL = "gemini-omni-1.2-flash"
INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"

STYLE_GUARD = (
    "5-second cinematic handheld travel vacation video clip, 16:9, vibrant sun-drenched and warm neon Miami color grading. "
    "Fictional young couple in their mid-20s (woman with dark wavy hair, man with short tousled brown hair) in summer vacation wear. "
    "Original fictional people only, no real celebrities, no logos, no brand marks, no text overlays, no watermarks, no UI elements, "
    "no video game logos or HUD."
)

PLAYFUL_NIGHT_GUARD = (
    "5-second cinematic action-comedy movie-trailer vacation clip, 16:9, electric neon pink and cyan Miami night color grading, "
    "fictional young couple in their mid-20s (woman with dark wavy hair, man with short brown hair). "
    "Playful lighthearted cinema vibe only: strictly NO violence, NO weapons, NO injuries, NO real police insignia or agency names, "
    "NO video game logos, NO HUD, NO text overlays, NO watermarks, NO real people."
)

MIAMI_CLIP_PROMPTS: list[tuple[str, str]] = [
    (
        "01_miami_beach.mp4",
        f"{STYLE_GUARD} The couple walks barefoot along a sunny Miami beach at golden hour, turquoise ocean waves, swaying palm trees, warm lens flare.",
    ),
    (
        "02_ocean_drive_sunset_neon.mp4",
        f"{STYLE_GUARD} The couple walks hand in hand down Miami Ocean Drive at sunset past glowing pink and cyan neon Art Deco hotels and silhouetted palms. She says: 'Look at those neon lights!'",
    ),
    (
        "03_jet_ski_bay.mp4",
        f"{STYLE_GUARD} Dynamic action shot of the couple riding a white jet ski across sparkling turquoise Biscayne Bay with Miami skyline behind them. He laughs: 'Best day of the whole trip!'",
    ),
    (
        "04_rooftop_pool_skyline.mp4",
        f"{STYLE_GUARD} The couple relaxing at a Miami rooftop infinity pool at golden hour overlooking palm-lined high-rises. She smiles: 'We are never leaving Miami.'",
    ),
    (
        "05_palm_trees_boulevard.mp4",
        f"{STYLE_GUARD} Gliding shot along a sun-drenched Miami coastal boulevard lined with towering swaying palm trees against a coral-and-gold sunset sky.",
    ),
    (
        "06_convertible_coastal.mp4",
        f"{STYLE_GUARD} The couple cruising in a vintage open-top convertible across a Miami bay causeway at dusk, wind in their hair, glowing twilight skyline. He grins: 'Turn it up, sunset drive!'",
    ),
    (
        "07_night_skyline_water.mp4",
        f"{STYLE_GUARD} Dramatic evening waterfront view of the glittering Miami night skyline glowing in magenta, electric teal, and gold reflecting on the bay. She says: 'Miami at night hits different.'",
    ),
    (
        "08_miami_cafe_food.mp4",
        f"{STYLE_GUARD} Vibrant outdoor Miami cafe table with tropical ceviche, tostones, and citrus drinks as the couple clinks glasses laughing. He says: 'Cheers to Miami nights!'",
    ),
    (
        "09_neon_causeway_chase.mp4",
        f"{PLAYFUL_NIGHT_GUARD} Playful high-energy night scene of the couple laughing in a retro open-top convertible speeding across a neon-lit Miami causeway at night, distant blurred red and blue flashing lights shimmering far behind them on the bridge. She grins: 'Step on it, they are right behind us!'",
    ),
    (
        "10_palm_street_swerve.mp4",
        f"{PLAYFUL_NIGHT_GUARD} Dynamic tracking shot of the retro open-top convertible making a smooth playful swerve down a neon palm-lined Miami street at night, distant blurred red-and-blue bokeh fading far behind. He laughs: 'We lost them, let us go!'",
    ),
    (
        "11_neon_night_toast.mp4",
        f"{STYLE_GUARD} Intimate neon-lit Miami rooftop terrace at night with cyan and magenta bokeh city lights as the couple laughs and toasts together: 'Best vacation ever!'",
    ),
]

ROYALTY_FREE_MUSIC_URL = (
    "https://archive.org/download/VestronVulture/Vestron%20Vulture/Hyperchase/Miami%20Connection.mp3"
)
ROYALTY_FREE_MUSIC_ATTRIBUTION = (
    "Vestron Vulture — Miami Connection (Archive.org: VestronVulture, Public Domain Mark 1.0)"
)


def _read_key(key_file: str | None) -> str:
    env_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if env_key:
        return env_key
    if key_file:
        p = Path(key_file).expanduser()
        if p.is_file():
            return p.read_text(encoding="utf-8").strip()
    raise SystemExit("GEMINI_API_KEY env var or --key-file is required for --generate")


def generate_clips(dest: Path, *, key_file: str | None = None, force: bool = False) -> None:
    key = _read_key(key_file)
    dest.mkdir(parents=True, exist_ok=True)
    for filename, prompt in MIAMI_CLIP_PROMPTS:
        target = dest / filename
        if target.is_file() and target.stat().st_size > 100_000 and not force:
            print(f"[skip] {filename}")
            continue
        t0 = time.time()
        req = urllib.request.Request(
            INTERACTIONS_URL,
            data=json.dumps(
                {
                    "model": OMNI_MODEL,
                    "input": prompt,
                    "response_modalities": ["video"],
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
            method="POST",
        )
        try:
            with _urlopen_http(req, timeout=240) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                raise SystemExit("Gemini 429 spend cap hit; stopping generation immediately.")
            print(f"[error] {filename}: HTTP {exc.code}", file=sys.stderr)
            continue

        saved = False
        for step in data.get("steps", []):
            content = step.get("content")
            items = content if isinstance(content, list) else ([content] if isinstance(content, dict) else [])
            for item in items:
                if (
                    isinstance(item, dict)
                    and item.get("data")
                    and "video" in str(item.get("mime_type", item.get("type", ""))).lower()
                ):
                    target.write_bytes(base64.b64decode(item["data"]))
                    print(f"[ok] {filename} ({target.stat().st_size:,} bytes, {time.time() - t0:.1f}s)")
                    saved = True
                    break
            if saved:
                break
        if not saved:
            print(f"[warn] {filename}: no video payload returned", file=sys.stderr)



def _urlopen_http(req: urllib.request.Request, timeout: float):
    """urlopen restricted to http(s), so a file:// or custom-scheme URL from --download-url is refused."""
    if not req.full_url.startswith(("http://", "https://")):
        raise ValueError(f"Unsupported URL scheme: {req.full_url!r}")
    return urllib.request.urlopen(req, timeout=timeout)  # nosec B310 # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected


def download_music(dest: Path) -> Path:
    music_dir = dest / "music"
    music_dir.mkdir(parents=True, exist_ok=True)
    out = music_dir / "miami_synthwave_bed.mp3"
    if not out.is_file():
        req = urllib.request.Request(ROYALTY_FREE_MUSIC_URL, headers={"User-Agent": "BIP-Reel/1.0"})
        with _urlopen_http(req, timeout=60) as resp:
            out.write_bytes(resp.read())
    (music_dir / "LICENSE.txt").write_text(
        f"{ROYALTY_FREE_MUSIC_ATTRIBUTION}\nSource: {ROYALTY_FREE_MUSIC_URL}\n",
        encoding="utf-8",
    )
    print(f"[ok] music bed ready: {out}")
    return out


def download_archive(url: str, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    zip_path = dest / "miami_footage.zip"
    req = urllib.request.Request(url, headers={"User-Agent": "BIP-Reel/1.0"})
    with _urlopen_http(req, timeout=180) as resp:
        zip_path.write_bytes(resp.read())
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(dest)
    zip_path.unlink(missing_ok=True)
    print(f"[ok] extracted {len(list_video_clips(dest))} clip(s) into {dest}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage Miami vacation demo footage for BIP make_reel.")
    parser.add_argument("--status", action="store_true", help="Locate footage & music bed and print status JSON.")
    parser.add_argument("--dest", default="", help="Destination directory for copy/download/generate.")
    parser.add_argument("--download-url", default="", help="Download a zip archive of footage into --dest.")
    parser.add_argument("--download-music", action="store_true", help="Fetch the royalty-free 80s synthwave music bed.")
    parser.add_argument("--generate", action="store_true", help="Generate clips via Gemini Omni Flash.")
    parser.add_argument("--key-file", default="", help="Path to Gemini API key file (used only with --generate).")
    parser.add_argument("--force", action="store_true", help="Overwrite existing clips during --generate.")
    args = parser.parse_args()

    if args.download_url:
        dest = Path(args.dest or (Path.home() / "Movies" / "BIP-Miami-Trip")).expanduser()
        download_archive(args.download_url, dest)
        if args.download_music:
            download_music(dest)
        return 0

    if args.generate:
        dest = Path(args.dest or (Path.home() / "Movies" / "BIP-Miami-Trip")).expanduser()
        generate_clips(dest, key_file=args.key_file or None, force=args.force)
        if args.download_music:
            download_music(dest)
        return 0

    found = discover_footage_dir()
    if args.dest and found:
        dest = Path(args.dest).expanduser()
        dest.mkdir(parents=True, exist_ok=True)
        for clip in list_video_clips(found):
            dst = dest / clip.name
            if not dst.exists():
                shutil.copy2(clip, dst)
        music = discover_local_music(source_dir=found)
        if music:
            (dest / "music").mkdir(exist_ok=True)
            dst_m = dest / "music" / music.name
            if not dst_m.exists():
                shutil.copy2(music, dst_m)
        print(f"Synced {len(list_video_clips(dest))} clip(s) from {found} -> {dest}")
        return 0

    if args.download_music:
        dest = Path(args.dest).expanduser() if args.dest else (found or Path.home() / "Movies" / "BIP-Miami-Trip")
        download_music(dest)
        return 0

    clips = list_video_clips(found) if found else []
    music = discover_local_music(source_dir=found) if found else None
    print(
        json.dumps(
            {
                "footage_dir": str(found) if found else None,
                "clips_count": len(clips),
                "clips": [c.name for c in clips],
                "music_bed": str(music) if music else None,
            },
            indent=2,
        )
    )
    return 0 if clips else 1


if __name__ == "__main__":
    raise SystemExit(main())
