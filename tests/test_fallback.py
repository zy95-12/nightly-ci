#!/usr/bin/env python3
"""Offline tests for the last-good fallback path (no Docker, no network).

Run: python3 tests/test_fallback.py
"""
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import nightly


class LastGoodTest(unittest.TestCase):
    def test_roundtrip_and_ref(self):
        calls = []

        class Result:
            returncode = 0
            stdout = ""

        original = nightly.run
        nightly.run = lambda cmd, **kw: calls.append(cmd) or Result()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                state_dir = Path(tmp)
                counts = {"results": 165, "pass": 114, "error": 10,
                          "types": {}, "max_seconds": 900}
                nightly.record_last_good("release", state_dir, "a" * 40, counts,
                                         "dm-release-x", 100.0)
                data = nightly.read_last_good(state_dir)
                self.assertEqual(data["sha"], "a" * 40)
                self.assertEqual(data["counts"]["pass"], 114)
                self.assertEqual(data["run_id"], "dm-release-x")
                self.assertTrue(any("refs/heads/last-good/release" in " ".join(cmd)
                                    for cmd in calls))
        finally:
            nightly.run = original

    def test_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(nightly.read_last_good(Path(tmp)))

    def test_record_guard(self):
        good = {"results": 165, "pass": 114, "error": 10}
        broken = {"results": 165, "pass": 0, "error": 160}
        self.assertTrue(nightly.should_record_last_good("head", False, good))
        self.assertFalse(nightly.should_record_last_good("fallback", False, good))
        self.assertFalse(nightly.should_record_last_good("head", True, good))
        self.assertFalse(nightly.should_record_last_good("head", False, broken))
        self.assertFalse(nightly.should_record_last_good("head", False, None))


class WindowTest(unittest.TestCase):
    def test_cutoff(self):
        cfg = {"fallback_by": "03:00"}
        self.assertTrue(nightly.within_fallback_window(
            cfg, datetime(2026, 12, 1, 2, 59))[0])
        self.assertFalse(nightly.within_fallback_window(
            cfg, datetime(2026, 12, 1, 3, 0))[0])

    def test_no_cutoff(self):
        self.assertTrue(nightly.within_fallback_window(
            {"fallback_by": ""}, datetime(2026, 12, 1, 23, 59))[0])


class ShouldFallbackTest(unittest.TestCase):
    baseline = {"sha": "b" * 40, "date": "2026-11-30"}
    cfg = {"fallback_by": ""}
    now = datetime(2026, 12, 1, 0, 5)

    def test_all_retryable_kinds(self):
        for kind in nightly.RETRYABLE_KINDS:
            ok, why = nightly.should_fallback(
                kind, smoke=False, disabled=False, baseline=self.baseline,
                cfg=self.cfg, now=self.now)
            self.assertTrue(ok, f"{kind}: {why}")

    def test_guards(self):
        cases = [
            dict(kind="canary", smoke=True, disabled=False, baseline=self.baseline),
            dict(kind="canary", smoke=False, disabled=True, baseline=self.baseline),
            dict(kind="canary", smoke=False, disabled=False, baseline=None),
            dict(kind="canary", smoke=False, disabled=False,
                 baseline={"sha": ""}),
            dict(kind="preflight", smoke=False, disabled=False, baseline=self.baseline),
        ]
        for kw in cases:
            ok, why = nightly.should_fallback(cfg=self.cfg, now=self.now, **kw)
            self.assertFalse(ok, f"{kw}: {why}")

    def test_cutoff_applies(self):
        ok, _ = nightly.should_fallback(
            "canary", smoke=False, disabled=False, baseline=self.baseline,
            cfg={"fallback_by": "03:00"}, now=datetime(2026, 12, 1, 4, 0))
        self.assertFalse(ok)


class AnnotationTest(unittest.TestCase):
    def test_reason_map_covers_triggers(self):
        for kind in nightly.RETRYABLE_KINDS:
            self.assertIn(kind, nightly.FALLBACK_REASONS)

    def test_note_names_the_baseline(self):
        note = nightly.fallback_note(
            {"sha": "f" * 40, "date": "2026-12-01"}, "canary 两题秒挂")
        self.assertTrue(note.startswith("fallback：回退到 2026-12-01 的 ffffffff"))
        self.assertIn("canary 两题秒挂", note)


if __name__ == "__main__":
    unittest.main(verbosity=2)
