"""SHA-256 verified downloader for BIP's Distil-trained GGUF LoRA adapters (`models-v1`).

Supports non-interactive downloads via:
1. Authenticated `gh release download` (works on both private and public GitHub repos)
2. `GITHUB_TOKEN` GitHub Releases REST API asset stream
3. Direct public HTTPS release asset URL (`https://github.com/Bip-Hack/bib/releases/download/models-v1/...`)
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_ADAPTER_REPO = "Bip-Hack/bip"
DEFAULT_ADAPTER_TAG = "models-v1"


@dataclass(frozen=True)
class TunedAdapterSpec:
    adapter_id: str
    asset_name: str
    target_relpath: str
    tier: str
    size_bytes: int
    sha256: str


TUNED_ADAPTERS: dict[str, TunedAdapterSpec] = {
    "distil_2b": TunedAdapterSpec(
        adapter_id="distil_2b",
        asset_name="bib-distil-2b-lora.gguf",
        target_relpath="bib-distil-2b-lora.gguf",
        tier="2B",
        size_bytes=174601216,
        sha256="a6ecc2df740dd0bad74d7307a433770a925d8001806a1d8f8be0567a9922b12a",
    ),
    "thinking_4b": TunedAdapterSpec(
        adapter_id="thinking_4b",
        asset_name="bib-qwen3.5-4b-r3-lora.gguf",
        target_relpath="adapters/bib-qwen3.5-4b-r3-lora.gguf",
        tier="4B",
        size_bytes=339756320,
        sha256="9e3f4d1926a60b8b72c22e1a2dca11e3eb763ce27c6c1fbef98fe416f53b129c",
    ),
    "drawing_4b": TunedAdapterSpec(
        adapter_id="drawing_4b",
        asset_name="bip-qwen3.5-4b-drawing-r3-lora.gguf",
        target_relpath="adapters/drawing/bip-qwen3.5-4b-drawing-r3-lora.gguf",
        tier="4B",
        size_bytes=339756320,
        sha256="620a30c7748ba3b08ca9a9508dd38a7ecd7ecd301038d2e376c7f5b625c268e6",
    ),
    "fast_08b": TunedAdapterSpec(
        adapter_id="fast_08b",
        asset_name="bib-qwen3.5-0.8b-r3-lora.gguf",
        target_relpath="adapters/bib-qwen3.5-0.8b-r3-lora.gguf",
        tier="0.8B",
        size_bytes=102249472,
        sha256="45aabbe75e9da59159af4abefc6b06205658912df28eb61c157b433cf5daff4a",
    ),
}


def compute_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def resolve_adapter_dest(spec: TunedAdapterSpec, cache_dir: Path | None = None) -> Path:
    base = (
        cache_dir
        or Path(os.environ.get("PLOV_MODEL_DIR", str(Path.home() / ".cache" / "plov-models")))
    ).expanduser()
    return base / spec.target_relpath


async def download_verified_adapter(
    adapter_id: str,
    *,
    cache_dir: Path | None = None,
    repo: str | None = None,
    tag: str | None = None,
    timeout_sec: float = 600.0,
) -> dict[str, Any]:
    spec = TUNED_ADAPTERS.get(adapter_id)
    if spec is None:
        return {"ok": False, "adapter_id": adapter_id, "error": f"Unknown adapter_id: {adapter_id}"}

    dest = resolve_adapter_dest(spec, cache_dir=cache_dir)
    if dest.is_file() and compute_sha256(dest) == spec.sha256:
        return {
            "ok": True,
            "adapter_id": adapter_id,
            "path": str(dest),
            "sha256": spec.sha256,
            "cached": True,
        }

    target_repo = (repo or os.environ.get("BIB_ADAPTER_RELEASE_REPO", DEFAULT_ADAPTER_REPO)).strip()
    target_tag = (tag or os.environ.get("BIB_ADAPTER_RELEASE_TAG", DEFAULT_ADAPTER_TAG)).strip()
    base_override = os.environ.get("BIB_ADAPTER_RELEASE_BASE_URL", "").strip().rstrip("/")
    dest.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="bip-adapter-dl-", dir=str(dest.parent)) as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        part_file = tmp_dir / spec.asset_name
        downloaded = False
        last_err = ""

        # 1. Explicit base URL override (tests / local mirrors)
        curl_bin = shutil.which("curl")
        if base_override and curl_bin:
            url = f"{base_override}/{spec.asset_name}"
            proc = await asyncio.create_subprocess_exec(
                curl_bin,
                "-fsSL",
                "-o",
                str(part_file),
                url,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
            if proc.returncode == 0 and part_file.is_file():
                downloaded = True
            else:
                last_err = stderr.decode("utf-8", errors="replace").strip()[:160]

        # 2. Non-interactive `gh release download` (works on private & public repos)
        gh_bin = shutil.which("gh")
        if not downloaded and gh_bin and not base_override:
            proc = await asyncio.create_subprocess_exec(
                gh_bin,
                "release",
                "download",
                target_tag,
                "-R",
                target_repo,
                "-p",
                spec.asset_name,
                "-D",
                str(tmp_dir),
                "--clobber",
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
            if proc.returncode == 0 and part_file.is_file():
                downloaded = True
            else:
                last_err = stderr.decode("utf-8", errors="replace").strip()[:160]

        # 3. Direct HTTPS release URL (public repo or GITHUB_TOKEN API)
        if not downloaded and curl_bin and not base_override:
            gh_token = os.environ.get("GITHUB_TOKEN", "").strip()
            if gh_token:
                meta_proc = await asyncio.create_subprocess_exec(
                    curl_bin,
                    "-fsSL",
                    "-H",
                    f"Authorization: Bearer {gh_token}",
                    "-H",
                    "Accept: application/vnd.github+json",
                    f"https://api.github.com/repos/{target_repo}/releases/tags/{target_tag}",
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, _ = await asyncio.wait_for(meta_proc.communicate(), timeout=30.0)
                if meta_proc.returncode == 0:
                    try:
                        rel_obj = json.loads(stdout.decode("utf-8", errors="replace"))
                        asset_id = next(
                            (a["id"] for a in rel_obj.get("assets", []) if a.get("name") == spec.asset_name),
                            None,
                        )
                        if asset_id is not None:
                            dl_proc = await asyncio.create_subprocess_exec(
                                curl_bin,
                                "-fsSL",
                                "-H",
                                f"Authorization: Bearer {gh_token}",
                                "-H",
                                "Accept: application/octet-stream",
                                "-o",
                                str(part_file),
                                f"https://api.github.com/repos/{target_repo}/releases/assets/{asset_id}",
                                stdin=asyncio.subprocess.DEVNULL,
                                stdout=asyncio.subprocess.DEVNULL,
                                stderr=asyncio.subprocess.PIPE,
                            )
                            _, stderr = await asyncio.wait_for(dl_proc.communicate(), timeout=timeout_sec)
                            if dl_proc.returncode == 0 and part_file.is_file():
                                downloaded = True
                            else:
                                last_err = stderr.decode("utf-8", errors="replace").strip()[:160]
                    except Exception as exc:
                        last_err = str(exc)[:160]

            if not downloaded:
                pub_url = f"https://github.com/{target_repo}/releases/download/{target_tag}/{spec.asset_name}"
                proc = await asyncio.create_subprocess_exec(
                    curl_bin,
                    "-fsSL",
                    "-o",
                    str(part_file),
                    pub_url,
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.PIPE,
                )
                _, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
                if proc.returncode == 0 and part_file.is_file():
                    downloaded = True
                else:
                    last_err = stderr.decode("utf-8", errors="replace").strip()[:160]

        if not downloaded or not part_file.is_file():
            return {
                "ok": False,
                "adapter_id": adapter_id,
                "error": f"adapter_download_failed: {last_err or 'unreachable'}",
            }

        actual_sha = await asyncio.to_thread(compute_sha256, part_file)
        if actual_sha != spec.sha256:
            part_file.unlink(missing_ok=True)
            return {
                "ok": False,
                "adapter_id": adapter_id,
                "error": f"sha256_mismatch: expected {spec.sha256}, got {actual_sha}",
            }

        part_file.replace(dest)
        return {
            "ok": True,
            "adapter_id": adapter_id,
            "path": str(dest),
            "sha256": actual_sha,
            "cached": False,
        }
