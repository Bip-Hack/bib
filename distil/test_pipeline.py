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

import capture_ax_trees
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


if __name__ == "__main__":
    unittest.main()
