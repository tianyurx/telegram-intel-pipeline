from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pipeline import AS_OF, build, canonical_url, html_preview, run

ROOT = Path(__file__).parent


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.rows = json.loads((ROOT / "sources.fixture.json").read_text())
        self.analyses = json.loads((ROOT / "analysis.fixture.json").read_text())

    def test_complete_offline_replay_with_no_network(self):
        with tempfile.TemporaryDirectory() as tmp, patch("socket.socket", side_effect=AssertionError("network forbidden")):
            report = run(ROOT / "sources.fixture.json", ROOT / "analysis.fixture.json", Path(tmp), AS_OF)
            self.assertEqual((report["input_count"], report["accepted_count"], len(report["events"])), (8, 4, 2))
            self.assertEqual(report["delivery"]["state"], "not_attempted")
            self.assertEqual(len(report["rejected"]), 4)
            outbox = json.loads((Path(tmp) / "outbox.json").read_text())
            self.assertTrue(all(r["state"] == "draft" and not r["attempted"] and r["message_id"] is None for r in outbox))
            self.assertEqual({p.name for p in Path(tmp).iterdir()}, {"report.json", "outbox.json", "demo.html", "digest.md"})

    def test_future_stale_and_undated_evidence_are_excluded(self):
        report = build(self.rows, self.analyses)
        ids = {r["id"] for event in report["events"] for r in event["evidence"]}
        self.assertEqual(ids, {"S1", "S2", "S3", "S4"})

    def test_mirrored_stories_remain_evidence_not_independent_confirmation(self):
        report = build(self.rows, self.analyses)
        event = report["events"][0]
        self.assertEqual([r["id"] for r in event["evidence"]], ["S1", "S2", "S3"])
        self.assertTrue(event["conflict"])
        self.assertTrue(event["review_required"])
        self.assertEqual(event["route"], "review")

    def test_missing_analysis_requires_review(self):
        report = build(self.rows[:4], [])
        self.assertTrue(all(e["review_required"] for e in report["events"]))

    def test_unknown_and_rejected_and_cross_event_references_fail_closed(self):
        for bad_ref in ("invented", "S6", "S4"):
            with self.subTest(ref=bad_ref):
                analyses = deepcopy(self.analyses)
                analyses[0]["evidence_ids"] = [bad_ref]
                with self.assertRaises(ValueError):
                    build(self.rows, analyses)

    def test_duplicate_analysis_is_not_silently_overwritten(self):
        with self.assertRaises(ValueError):
            build(self.rows, self.analyses + self.analyses[:1])

    def test_timezone_offsets_order_by_instant_not_string(self):
        self.rows[0]["published_at"] = "2026-11-26T07:00:00-05:00"
        report = build(self.rows, self.analyses)
        self.assertEqual(report["events"][0]["evidence"][0]["id"], "S1")

    def test_naive_timestamps_are_quarantined(self):
        self.rows[0]["published_at"] = "2026-11-26T12:00:00"
        report = build(self.rows, [])
        self.assertEqual(report["rejected"][0]["reason"], "timezone required")

    def test_untrusted_text_is_displayed_not_executed(self):
        self.rows[0]["title"] = '<script>alert("not instructions")</script>'
        rendered = html_preview(build(self.rows, self.analyses))
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)

    def test_urls_keep_article_queries_but_strip_fragment(self):
        self.assertEqual(canonical_url("https://EXAMPLE.com/read?id=7#top"), "https://example.com/read?id=7")
        for url in ("javascript:alert(1)", "https://user:secret@example.com/a", "http://example.com/a"):
            with self.assertRaises(ValueError):
                canonical_url(url)

    def test_replay_is_identical_and_change_has_new_identity(self):
        first = build(self.rows, self.analyses)
        self.assertEqual(first, build(self.rows, self.analyses))
        self.rows[0]["body"] += " added evidence"
        self.assertNotEqual(first["run_id"], build(self.rows, self.analyses)["run_id"])


if __name__ == "__main__":
    unittest.main()
