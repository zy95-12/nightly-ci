#!/usr/bin/env python3
"""Offline tests for runreport.py (no Docker, no network).

Run: python3 tests/test_runreport.py
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import runreport


def write_run(path: Path, buckets: list[str], *, commit="a" * 40, window=None,
              run_id=None) -> Path:
    n = len(buckets)
    passed = sum(b == "PASS" for b in buckets)
    errors = sum(b == "ERROR" for b in buckets)
    not_run = sum(b == "NOT_RUN" for b in buckets)
    judged = n - errors - not_run
    doc = {
        "schema": "digitalmate-bench-gaia-165/v2",
        "runId": run_id or path.stem,
        "source_commit": commit,
        "window": window or "2026-12-02 04:04 → 2026-12-02 06:26 (Asia/Shanghai)",
        "raw": {"pass": passed, "n": n, "rate": round(passed / n, 3) if n else 0},
        "product": {"pass": passed, "den": judged,
                    "rate": round(passed / judged, 3) if judged else 0},
        "buckets": {"PASS": passed, "ERROR": errors, "FAIL": buckets.count("FAIL"),
                    "NOT_RUN": not_run},
        "latency_ms": {"p50": 149000, "p95": 935000, "n": n},
        "tasks": [{"id": f"T{i:03d}", "bucket": b} for i, b in enumerate(buckets)],
    }
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return path


def buckets(passed: int, total: int = 165, errors: int = 0) -> list[str]:
    """passed PASS, then errors ERROR, then FAIL; tasks stay aligned by index."""
    return ["PASS"] * passed + ["ERROR"] * errors + ["FAIL"] * (total - passed - errors)


def write_noise(state_dir: Path, band: float = 6.0) -> None:
    (state_dir / "pass3.json").write_text(json.dumps({
        "schema": runreport.PASS3_SCHEMA,
        "target": "release",
        "band_pp": band,
        "sigma_pp": 2.5,
        "range_pp": band,
        "basis": "test series",
        "series": [],
    }), encoding="utf-8")


class TransitionTest(unittest.TestCase):
    def test_counts_each_direction(self):
        previous = {"a": "PASS", "b": "FAIL", "c": "ERROR", "d": "PASS",
                    "e": "FAIL", "f": "NOT_RUN", "g": "ERROR"}
        current = {"a": "FAIL", "b": "PASS", "c": "PASS", "d": "PASS",
                   "e": "ERROR", "f": "PASS", "g": "FAIL"}
        got = runreport.transitions(previous, current)
        self.assertEqual(got["aligned"], 7)
        self.assertEqual(got["failToPass"], 1)       # b; f was NOT_RUN, not FAIL
        self.assertEqual(got["errorToPass"], 1)      # c
        self.assertEqual(got["notPassToPass"], 3)
        self.assertEqual(got["passToFail"], 1)       # a
        self.assertEqual(got["passToError"], 0)
        self.assertEqual(got["passToNotPass"], 1)

    def test_only_shared_tasks(self):
        got = runreport.transitions({"a": "FAIL"}, {"b": "PASS"})
        self.assertEqual(got["aligned"], 0)
        self.assertEqual(got["notPassToPass"], 0)


class PreviousRunTest(unittest.TestCase):
    def test_newest_full_run_skips_smoke_and_current(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            write_run(state / "dm-release-20261201.json", buckets(100))
            write_run(state / "dm-release-20261202.json", buckets(101))
            write_run(state / "dm-release-20261202-smoke.json", buckets(2))
            write_run(state / "dm-release-20261203.json", buckets(102))
            got = runreport.previous_run(state, "dm-release-20261203.json", "release")
            self.assertIsNotNone(got)
            self.assertEqual(got[0].name, "dm-release-20261202.json")

    def test_other_target_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            write_run(state / "dm-main-20261202.json", buckets(100))
            self.assertIsNone(runreport.previous_run(state, "dm-release-20261203.json", "release"))


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)
        write_noise(self.state)

    def tearDown(self):
        self.tmp.cleanup()

    def test_three_lines_and_normal_tone(self):
        # The 2026-12-02 18:14 run against the 04:04 run: PASS 105->104, ERROR 16->20,
        # 20 tasks moved into PASS and 21 moved out.
        previous = (["PASS"] * 84 + ["PASS"] * 8 + ["PASS"] * 13
                    + ["FAIL"] * 12 + ["ERROR"] * 8 + ["FAIL"] * 26
                    + ["ERROR"] * 7 + ["ERROR"] * 1 + ["FAIL"] * 6)
        current = (["PASS"] * 84 + ["FAIL"] * 8 + ["ERROR"] * 13
                   + ["PASS"] * 12 + ["PASS"] * 8 + ["FAIL"] * 26
                   + ["FAIL"] * 7 + ["ERROR"] * 1 + ["ERROR"] * 6)
        write_run(self.state / "dm-release-20261201.json", previous, commit="b" * 40)
        current_path = write_run(self.state / "dm-release-20261202.json", current,
                                 commit="a" * 40)
        report = runreport.build_report(current_path, self.state, "release")
        self.assertEqual(len(report["lines"]), 3)
        self.assertEqual(report["tone"], "ok")
        self.assertIn("165 题", report["lines"][0])
        self.assertIn("未通过→通过", report["lines"][1])
        self.assertIn("波动正常", report["lines"][2])
        self.assertEqual(report["transitions"]["notPassToPass"], 20)
        self.assertEqual(report["transitions"]["passToNotPass"], 21)
        self.assertEqual(report["noise"]["status"], "normal")

    def test_warn_when_delta_exceeds_band(self):
        write_run(self.state / "dm-release-20261201.json", buckets(105), commit="b" * 40)
        current = write_run(self.state / "dm-release-20261202.json", buckets(91), commit="a" * 40)
        report = runreport.build_report(current, self.state, "release")
        # 105/165 - 91/165 = -8.5pp, band 6pp -> warn (< 12pp)
        self.assertEqual(report["tone"], "warn")
        self.assertIn("波动偏大", report["lines"][2])

    def test_bad_beyond_twice_band(self):
        write_run(self.state / "dm-release-20261201.json", buckets(130), commit="b" * 40)
        current = write_run(self.state / "dm-release-20261202.json", buckets(100), commit="a" * 40)
        report = runreport.build_report(current, self.state, "release")
        # -18.2pp, band 6pp -> bad
        self.assertEqual(report["tone"], "bad")
        self.assertIn("波动异常", report["lines"][2])

    def test_first_run_has_no_previous(self):
        current = write_run(self.state / "dm-release-20261202.json", buckets(104))
        report = runreport.build_report(current, self.state, "release")
        self.assertEqual(len(report["lines"]), 3)
        self.assertIsNone(report["previous"])
        self.assertEqual(report["noise"]["status"], "unknown")
        self.assertIn("无上一轮", report["lines"][1])

    def test_cross_commit_is_named(self):
        write_run(self.state / "dm-release-20261201.json", buckets(105), commit="b" * 40)
        current = write_run(self.state / "dm-release-20261202.json", buckets(104), commit="a" * 40)
        report = runreport.build_report(current, self.state, "release")
        self.assertFalse(report["noise"]["sameCommit"])
        self.assertIn("跨版本", report["lines"][2])

    def test_missing_noise_file_uses_default(self):
        (self.state / "pass3.json").unlink()
        write_run(self.state / "dm-release-20261201.json", buckets(105), commit="b" * 40)
        current = write_run(self.state / "dm-release-20261202.json", buckets(104), commit="a" * 40)
        report = runreport.build_report(current, self.state, "release")
        self.assertEqual(report["noise"]["bandPp"], runreport.DEFAULT_NOISE["band_pp"])


class SeriesStatsTest(unittest.TestCase):
    def test_sigma_and_range_in_pp(self):
        sigma, spread = runreport._series_stats([0.691, 0.691, 0.630])
        self.assertAlmostEqual(spread, 6.1, places=1)
        self.assertAlmostEqual(sigma, 3.5, places=1)


class AttachReportTest(unittest.TestCase):
    def test_writes_json_and_entry_only_for_full_release(self):
        import nightly

        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            write_run(state / "dm-release-20261201.json", buckets(105), commit="b" * 40)
            current = write_run(state / "dm-release-20261202.json", buckets(104),
                                commit="a" * 40)
            write_noise(state)

            entry = {"id": "dm-release-20261202"}
            report = nightly.attach_run_report(current, state, entry, "release", False)
            self.assertEqual(report["tone"], "ok")
            self.assertEqual(len(json.loads(current.read_text())["report"]["lines"]), 3)
            self.assertEqual(len(entry["report"]["lines"]), 3)
            self.assertTrue((state / (current.name + ".entry.json")).exists())

            self.assertIsNone(nightly.attach_run_report(current, state, {}, "release", True))
            self.assertIsNone(nightly.attach_run_report(current, state, {}, "main", False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
