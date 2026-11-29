#!/usr/bin/env python3
"""Unit tests for Bib's use-case seed batches, YouTube/Spotify held-out split, and coverage report."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

DISTIL_DIR = Path(__file__).resolve().parent
DATA_DIR = DISTIL_DIR / "data"
REPO_ROOT = DISTIL_DIR.parent


class UseCaseDatasetTests(unittest.TestCase):
    def test_validate_usecase_data_passes(self) -> None:
        res = subprocess.run(
            [sys.executable, str(DISTIL_DIR / "validate_usecase_data.py")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, msg=res.stderr or res.stdout)
        self.assertIn("USE-CASE VALIDATION PASSED", res.stdout)

    def test_validate_dataset_passes(self) -> None:
        res = subprocess.run(
            [sys.executable, str(DISTIL_DIR / "validate_dataset.py")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, msg=res.stderr or res.stdout)

    def test_youtube_spotify_heldout_disjoint_from_usecase_seeds(self) -> None:
        seeds_path = DATA_DIR / "usecase_seeds.jsonl"
        ho_path = DATA_DIR / "youtube_spotify_heldout.jsonl"
        self.assertTrue(seeds_path.is_file())
        self.assertTrue(ho_path.is_file())

        train_goals: set[str] = set()
        train_wins: set[tuple[str, str]] = set()
        for ln in seeds_path.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            inp = json.loads(json.loads(ln)["messages"][0]["content"])
            train_goals.add(inp["user_goal"].strip().lower())
            train_wins.add((inp["app_name"], inp["window_title"]))

        ho_rows = [ln for ln in ho_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        self.assertGreaterEqual(len(ho_rows), 30)
        for ln in ho_rows:
            inp = json.loads(json.loads(ln)["messages"][0]["content"])
            self.assertNotIn(inp["user_goal"].strip().lower(), train_goals)
            self.assertNotIn((inp["app_name"], inp["window_title"]), train_wins)

    def test_coverage_report_exists_and_matches_row_count(self) -> None:
        cov = (REPO_ROOT / "docs" / "COVERAGE.md").read_text(encoding="utf-8")
        seed_count = sum(
            1 for ln in (DATA_DIR / "usecase_seeds.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()
        )
        self.assertIn(f"**{seed_count}**", cov)
        self.assertIn("batch_04_youtube_and_spotify.jsonl", cov)


if __name__ == "__main__":
    unittest.main()
