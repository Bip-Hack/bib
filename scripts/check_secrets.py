#!/usr/bin/env python3
"""Fast local security & Aikido pre-flight gate for Bip."""

from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", ".venv", ".build", "__pycache__", "runs", "data", "models", "slm-out"}

SECRET_PATTERNS = [
    (re.compile(r"AIza[0-9A-Za-z_-]{20,}"), "Google API key"),
    (re.compile(r"tvly-[0-9A-Za-z_-]{16,}"), "Tavily API key"),
    (re.compile(r"gsk_[0-9A-Za-z]{20,}"), "Gradium/Groq API key"),
    (re.compile(r"sk-[0-9A-Za-z]{20,}"), "OpenAI/Anthropic key"),
    (re.compile(r"gh[opusr]_[0-9A-Za-z]{20,}"), "GitHub token"),
    (re.compile(r"BEGIN (RSA|EC|OPENSSH|PRIVATE) KEY"), "Private key block"),
]

SAST_PATTERNS = [
    (re.compile(r"shell\s*=\s*True"), "subprocess shell=True"),
    (re.compile(r"\bos\.system\s*\("), "os.system() call"),
    (re.compile(r"f[\"']\s*(INSERT\s+INTO|SELECT\s+.+\s+FROM|DELETE\s+FROM)", re.I), "f-string SQL (use ArrowSession.insert_arrow / params)"),
    (re.compile(r"yaml\.load\s*\("), "unsafe yaml.load (use yaml.safe_load)"),
    (re.compile(r"\bpickle\.loads?\s*\("), "unsafe pickle deserialization"),
    (re.compile(r"verify\s*=\s*False"), "TLS verification disabled"),
]


def scan_repo(root: pathlib.Path = ROOT) -> list[str]:
    findings: list[str] = []
    for path in root.rglob("*"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if not path.is_file() or path.suffix in {".png", ".jpg", ".wav", ".gguf", ".safetensors"}:
            continue
        rel = path.relative_to(root).as_posix()
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        for pat, label in SECRET_PATTERNS:
            if pat.search(text):
                findings.append(f"[SECRET] {rel}: {label}")

        if path.suffix == ".py" and rel != "scripts/check_secrets.py":
            for lineno, line in enumerate(text.splitlines(), 1):
                for pat, label in SAST_PATTERNS:
                    if pat.search(line):
                        findings.append(f"[SAST] {rel}:{lineno}: {label}")
    return findings


def main() -> int:
    findings = scan_repo()
    if findings:
        for item in findings:
            print(item)
        return 1
    print("check_secrets: PASS (0 secrets, 0 SAST red flags)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
