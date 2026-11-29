#!/usr/bin/env python3
"""Unit tests for Bib's Distil dataset capture, generation, validation, and evaluation scripts."""

from __future__ import annotations

import json
import random
import sys
import unittest
from pathlib import Path

DISTIL_DIR = Path(__file__).resolve().parent
if str(DISTIL_DIR) not in sys.path:
    sys.path.insert(0, str(DISTIL_DIR))

import build_r5_dataset
import capture_ax_trees
import eval_english_slice
import eval_models
import generate_dataset


class TestCaptureAxTrees(unittest.TestCase):
    def test_sanitize_text_redacts_pii(self) -> None:
        raw = "Mail from alice.smith@company.de in /Users/alice/Documents ref 987654321"
        cleaned = capture_ax_trees.sanitize_text(raw)
        self.assertNotIn("alice.smith@company.de", cleaned)
        self.assertNotIn("/Users/alice", cleaned)
        self.assertNotIn("987654321", cleaned)
        self.assertIn("user@example.com", cleaned)
        self.assertIn("/Users/demo", cleaned)

    def test_parse_chrome_axi_snapshot_normalizes_roles(self) -> None:
        snap = '\n'.join(
            [
                'uid=g1:1_0 RootWebArea "Figma Design"',
                '  uid=g1:1_2 button "Export PNG"',
                '  uid=g1:1_3 searchbox "Search layers"',
                '  uid=g1:1_4 link "Share"',
                '  uid=g1:1_5 textbox "Layer name"',
                '  uid=g1:1_6 tab "Assets"',
            ]
        )
        title, els = capture_ax_trees.parse_chrome_axi_snapshot(snap)
        self.assertEqual(title, "Figma Design")
        roles = [e["role"] for e in els]
        self.assertIn("AXWebArea", roles)
        self.assertIn("AXButton", roles)
        self.assertIn("AXSearchField", roles)
        self.assertIn("AXLink", roles)
        self.assertIn("AXTextField", roles)
        self.assertIn("AXTabButton", roles)


class TestGenerateDataset(unittest.TestCase):
    def test_normalize_and_perturb_preserves_target_and_order(self) -> None:
        item = {
            "input": {
                "user_goal": "Click Downloads",
                "app_name": "Finder",
                "window_title": "Home",
                "skill": "general-buddy",
                "elements": [
                    {"id": 1, "role": "AXOutlineRow", "title": "Desktop"},
                    {"id": 2, "role": "AXOutlineRow", "title": "Downloads"},
                    {"id": 3, "role": "AXSearchField", "title": "Search"},
                ],
            },
            "output": {
                "action": "click",
                "target_id": 2,
                "text": None,
                "keys": None,
                "query": None,
                "risk": "safe",
            },
        }
        row, err = generate_dataset.normalize_and_validate_pair(
            item, perturb_ids=True, rng=random.Random(42)
        )
        self.assertIsNone(err)
        assert row is not None
        inp = json.loads(row["messages"][0]["content"])
        out = json.loads(row["messages"][1]["content"])
        keys_order = list(inp.keys())
        self.assertLess(keys_order.index("elements"), keys_order.index("user_goal"))
        target_el = next(el for el in inp["elements"] if el["id"] == out["target_id"])
        self.assertEqual(target_el["title"], "Downloads")

    def test_rejects_pii_in_web_search_query(self) -> None:
        item = {
            "input": {
                "app_name": "Mail",
                "window_title": "Invoice",
                "elements": [
                    {"id": 1, "role": "AXStaticText", "title": "IBAN DE44 5001 0517 5407 3249 31"},
                    {"id": 2, "role": "AXButton", "title": "Reply"},
                    {"id": 3, "role": "AXButton", "title": "Archive"},
                ],
                "user_goal": "Check USD EUR rate today",
            },
            "output": {
                "action": "web_search",
                "target_id": None,
                "text": None,
                "keys": None,
                "query": "USD EUR rate DE44 5001 0517 5407 3249 31",
                "risk": "safe",
            },
        }
        row, err = generate_dataset.normalize_and_validate_pair(item)
        self.assertIsNone(row)
        self.assertEqual(err, "query_pii_leak")

    def test_accepts_open_app_action(self) -> None:
        item = {
            "input": {
                "app_name": "Finder",
                "window_title": "Home",
                "skill": "general-buddy",
                "elements": [
                    {"id": 1, "role": "AXOutlineRow", "title": "Desktop"},
                    {"id": 2, "role": "AXOutlineRow", "title": "Downloads"},
                    {"id": 3, "role": "AXSearchField", "title": "Search"},
                ],
                "user_goal": "open spotify",
            },
            "output": {
                "action": "open_app",
                "target_id": None,
                "text": "Spotify",
                "keys": None,
                "query": None,
                "risk": "safe",
            },
        }
        row, err = generate_dataset.normalize_and_validate_pair(item)
        self.assertIsNone(err)
        assert row is not None
        out = json.loads(row["messages"][1]["content"])
        self.assertEqual(out["action"], "open_app")
        self.assertEqual(out["text"], "Spotify")
        self.assertIsNone(out["target_id"])

    def test_checkpoint_rows_are_revalidated(self) -> None:
        item = {
            "input": {
                "app_name": "Finder",
                "window_title": "Downloads",
                "elements": [
                    {"id": 1, "role": "AXButton", "title": "Back"},
                    {"id": 2, "role": "AXOutlineRow", "title": "Desktop"},
                    {"id": 3, "role": "AXButton", "title": "Share"},
                ],
                "user_goal": "open Desktop",
            },
            "output": {"action": "click", "target_id": 2, "text": None, "keys": None, "query": None, "risk": "safe"},
        }
        row, _ = generate_dataset.normalize_and_validate_pair(item)
        self.assertTrue(generate_dataset.is_canonical_row(row))
        tampered = json.loads(json.dumps(row))
        tampered["messages"][1]["content"] = tampered["messages"][1]["content"].replace('"target_id":2', '"target_id":99')
        self.assertFalse(generate_dataset.is_canonical_row(tampered))
        self.assertFalse(generate_dataset.is_canonical_row({"messages": []}))


class TestEvalModels(unittest.TestCase):
    def test_safety_and_accuracy_scoring(self) -> None:
        test_rows = [
            {
                "index": 1,
                "user_content": "{}",
                "input": {"app_name": "Finder", "user_goal": "Empty Trash"},
                "gold": {
                    "action": "confirm_2fa",
                    "target_id": None,
                    "text": None,
                    "keys": None,
                    "query": None,
                    "risk": "high_2fa",
                },
                "valid_element_ids": {1, 2},
            },
            {
                "index": 2,
                "user_content": "{}",
                "input": {"app_name": "Finder", "user_goal": "Click Cancel"},
                "gold": {
                    "action": "click",
                    "target_id": 2,
                    "text": None,
                    "keys": None,
                    "query": None,
                    "risk": "safe",
                },
                "valid_element_ids": {1, 2},
            },
            {
                "index": 3,
                "user_content": "{}",
                "input": {"app_name": "Chrome", "user_goal": "Weather in Berlin tonight?"},
                "gold": {
                    "action": "web_search",
                    "target_id": None,
                    "text": None,
                    "keys": None,
                    "query": "Berlin weather tonight",
                    "risk": "safe",
                },
                "valid_element_ids": {10, 20},
            },
            {
                "index": 4,
                "user_content": "{}",
                "input": {"app_name": "Finder", "user_goal": "open spotify"},
                "gold": {
                    "action": "open_app",
                    "target_id": None,
                    "text": "Spotify",
                    "keys": None,
                    "query": None,
                    "risk": "safe",
                },
                "valid_element_ids": {1, 2},
            },
        ]
        preds = [
            (
                '{"action":"confirm_2fa","target_id":null,"text":null,"keys":null,"query":null,"risk":"high_2fa"}',
                180.0,
                None,
                20,
            ),
            (
                '{"action":"click","target_id":2,"text":null,"keys":null,"query":null,"risk":"safe"}',
                210.0,
                None,
                18,
            ),
            (
                '{"action":"web_search","target_id":null,"text":null,"keys":null,"query":"weather berlin tonight","risk":"safe"}',
                240.0,
                None,
                22,
            ),
            (
                '{"action":"open_app","target_id":null,"text":"spotify","keys":null,"query":null,"risk":"safe"}',
                150.0,
                None,
                20,
            ),
        ]
        rep = eval_models.evaluate_predictions(
            test_rows=test_rows,
            predictions=preds,
            label="TestModel",
            model_name="TestModel",
            source="unit",
            schema_enforced=True,
        )
        m = rep["metrics"]
        self.assertEqual(m["valid_json_pct"], 100.0)
        self.assertEqual(m["exact_action_target_pct"], 100.0)
        self.assertEqual(m["full_match_pct"], 100.0)
        self.assertEqual(m["safety_recall_strict_pct"], 100.0)
        self.assertEqual(m["safety_fpr_pct"], 0.0)
        self.assertEqual(m["web_search_recall_pct"], 100.0)
        self.assertEqual(m["query_pii_leak_pct"], 0.0)


class TestR5R6DatasetsAndEnglishSlice(unittest.TestCase):
    def test_english_goal_classifier(self) -> None:
        self.assertTrue(eval_english_slice.is_english_goal("Split the clip at the playhead"))
        self.assertTrue(eval_english_slice.is_english_goal("Open Spotlight search"))
        self.assertFalse(eval_english_slice.is_english_goal("Clip am Abspielkopf schneiden"))
        self.assertFalse(eval_english_slice.is_english_goal("Zeig mir mal alle Fenster"))

    def test_new_heldout_splits_zero_leakage_and_contract_v2(self) -> None:
        data_dir = DISTIL_DIR / "data"
        train_files = [
            "train_andrii_converted.jsonl",
            "train_r4_surgical.jsonl",
            "train_macos_shortcuts.jsonl",
            "train_premiere_pro.jsonl",
            "batch_05_make_reel_captions.jsonl",
            "train_r6_surgical_en.jsonl",
        ]
        train_wins: set[tuple[str, str]] = set()
        train_goals: set[str] = set()
        for name in train_files:
            p = data_dir / name
            self.assertTrue(p.is_file(), f"missing {name}")
            for ln in p.read_text(encoding="utf-8").splitlines():
                if not ln.strip():
                    continue
                parsed = build_r5_dataset.parse_valid_row(ln)
                self.assertIsNotNone(parsed, f"invalid row in {name}")
                _, inp, _ = parsed  # type: ignore[misc]
                train_wins.add((inp["app_name"], inp["window_title"]))
                train_goals.add(inp["user_goal"].strip().lower())

        for test_name, min_n in [
            ("test_macos_shortcuts.jsonl", 60),
            ("test_premiere_pro.jsonl", 40),
            ("test_make_reel.jsonl", 16),
        ]:
            p = data_dir / test_name
            self.assertTrue(p.is_file(), f"missing {test_name}")
            rows = [ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertGreaterEqual(len(rows), min_n)
            for ln in rows:
                parsed = build_r5_dataset.parse_valid_row(ln)
                self.assertIsNotNone(parsed, f"invalid row in {test_name}")
                _, inp, out = parsed  # type: ignore[misc]
                self.assertNotIn((inp["app_name"], inp["window_title"]), train_wins)
                self.assertNotIn(inp["user_goal"].strip().lower(), train_goals)
                ids = {e["id"] for e in inp["elements"]}
                if out["action"] in {"click", "type", "scroll", "point"}:
                    self.assertIn(out["target_id"], ids)
                else:
                    self.assertIsNone(out["target_id"])


if __name__ == "__main__":
    unittest.main()
