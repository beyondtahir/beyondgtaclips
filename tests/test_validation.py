"""Input-validation regressions: bad numbers/text must fail early and clearly,
never silently mean something else (no clips, whole cache, wrong section).

Run: python3 -m unittest discover -s tests   (from the repo root)
"""

import contextlib
import io
import json
import math
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from bgt import cli, common, highlights, pipeline, settings, story  # noqa: E402
from bgt.common import Problem, parse_clock  # noqa: E402

CFG = {"min_len": 20, "max_len": 45}


def load_with(user_settings=None, cli_values=None):
    with tempfile.TemporaryDirectory() as tmp:
        if user_settings is not None:
            Path(tmp, "settings.json").write_text(json.dumps(user_settings))
        with mock.patch.object(settings, "DATA", Path(tmp)):
            return settings.load(cli_values)


class SettingsTest(unittest.TestCase):
    def test_defaults_still_load(self):
        cfg = load_with()
        self.assertEqual((cfg["clips"], cfg["min_len"], cfg["max_len"]), (4, 20, 45))
        self.assertEqual(cfg["template"], ["hookcard"])

    def test_bad_clips_rejected(self):
        for bad in (0, -1, "4", 2.5, True, None, float("nan")):
            with self.subTest(bad=bad), self.assertRaises(Problem):
                load_with({"clips": bad})

    def test_clip_lengths_zero_negative_not_masked_by_default(self):
        for cli_values in ({"min_len": 0}, {"min_len": -5}, {"max_len": 0},
                           {"min_len": 45}, {"min_len": 50, "max_len": 40}):
            with self.subTest(cli_values=cli_values), self.assertRaises(Problem):
                load_with(cli_values=cli_values)
        cfg = load_with(cli_values={"min_len": 10, "max_len": 30})
        self.assertEqual((cfg["min_len"], cfg["max_len"]), (10, 30))

    def test_accent_hex(self):
        self.assertEqual(load_with(cli_values={"accent": "#ff3b3b"})["accent"], "FF3B3B")
        for bad in ("red", "FF3B", "GGGGGG", "FF3B3B00", 123456, ""):
            with self.subTest(bad=bad), self.assertRaises(Problem):
                load_with(cli_values={"accent": bad})

    def test_wrong_types_and_ranges(self):
        bad_settings = [
            {"trends": "yes"}, {"topic": 5}, {"topic": "  "}, {"rank": "newest"},
            {"clean_captions": "sometimes"}, {"x264_preset": "ludicrous"},
            {"skip_words": "trailer"}, {"aliases": {"gta 6": "gta vi"}},
            {"width": 1079}, {"height": -1920}, {"crf": 99}, {"cam_share": 1.5},
            {"cam_share": 0}, {"min_score": 101}, {"brain_parallel": 0},
            {"max_hours": 0}, {"max_hours": -2}, {"loudness": 0},
            {"template": None}, {"template": 3}, {"language": 5},
            {"per_query": 0}, {"chat_timeout": 0}, {"part_minutes": 0},
        ]
        for bad in bad_settings:
            with self.subTest(bad=bad), self.assertRaises(Problem):
                load_with(bad)

    def test_documented_zero_and_null_meanings_kept(self):
        cfg = load_with({"max_blocks": 0, "max_hours": None, "loudness": None,
                         "accent": None, "language": None})
        self.assertEqual(cfg["max_blocks"], 0)
        self.assertIsNone(cfg["max_hours"])
        cfg = load_with(cli_values={"max_hours": 2.5})
        self.assertEqual(cfg["max_hours"], 2.5)
        cfg = load_with({"template": ["hookcard", 3]})
        self.assertEqual(cfg["template"], ["hookcard", "bubble"])


class CliTest(unittest.TestCase):
    def parse(self, argv):
        with contextlib.redirect_stderr(io.StringIO()):
            return cli.parser().parse_args(argv)

    def test_non_positive_counts_rejected(self):
        for argv in (["find", "--count", "0"], ["find", "--count", "-3"],
                     ["clip", "--clips", "0"], ["clip", "--total", "-1"],
                     ["clip", "--count", "0"], ["clip", "--min", "0"],
                     ["clip", "--max", "-10"], ["clip", "--parallel", "0"],
                     ["clip", "--max-hours", "0"], ["clip", "--max-hours", "-1"],
                     ["clip", "--max-hours", "nan"], ["clip", "--max-hours", "inf"],
                     ["remake", "folder", "--clip", "0"],
                     ["prune", "--days", "0"], ["prune", "--days", "-7"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit):
                self.parse(argv)

    def test_good_values_parse(self):
        opts = self.parse(["clip", "--clips", "3", "--total", "7", "--max-hours", "1.5"])
        self.assertEqual((opts.clips, opts.total, opts.max_hours), (3, 7, 1.5))
        self.assertEqual(self.parse(["prune"]).days, 7)

    def test_prune_guard_and_behaviour(self):
        for bad in (0, -1, "7", True, 1.5):
            with self.subTest(bad=bad), self.assertRaises(Problem):
                cli.prune(bad)
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            old, fresh = cache / "old", cache / "fresh"
            old.mkdir(); fresh.mkdir()
            past = time.time() - 10 * 86400
            os.utime(old, (past, past))
            with mock.patch.object(cli, "CACHE", cache):
                cli.prune(7)
            self.assertFalse(old.exists())
            self.assertTrue(fresh.exists())

    def test_duplicate_urls_count_once(self):
        self.assertEqual(
            cli._dedupe_urls([" https://a ", "https://b", "https://a", "", "  "]),
            ["https://a", "https://b"])


class ParseClockTest(unittest.TestCase):
    def test_good(self):
        self.assertEqual(parse_clock("90"), 90)
        self.assertEqual(parse_clock("1:30"), 90)
        self.assertEqual(parse_clock("1:00:00"), 3600)
        self.assertEqual(parse_clock("0:00:30.5"), 30.5)

    def test_bad(self):
        for bad in ("", ":", "::", "1::2", "1:90", "1:60", "-5", "1:-5", "nan",
                    "inf", "1e3", "abc", "1:2:3:4", "1.5:30"):
            with self.subTest(bad=bad), self.assertRaises(Problem):
                parse_clock(bad)


class TidyTest(unittest.TestCase):
    def test_non_finite_and_negative_times_rejected(self):
        for pick in ({"start": float("nan"), "end": 30},
                     {"start": 0, "end": float("inf")},
                     {"start": -100, "end": -70},
                     {"start": -5, "end": 30},
                     {"start": "soon", "end": 30},
                     {"start": True, "end": 30},
                     "not a dict", None):
            with self.subTest(pick=pick):
                self.assertIsNone(highlights.tidy(pick, [], CFG))

    def test_inf_score_does_not_crash(self):
        out = highlights.tidy({"start": 0, "end": 30, "score": float("inf")}, [], CFG)
        self.assertEqual(out["score"], 50)
        out = highlights.tidy({"start": 0, "end": 30, "score": float("nan")}, [], CFG)
        self.assertEqual(out["score"], 50)

    def test_negative_trigger_payoff_dropped(self):
        out = highlights.tidy({"start": 10, "end": 40, "trigger": -3, "payoff": -1}, [], CFG)
        self.assertNotIn("trigger", out)
        self.assertNotIn("payoff", out)

    def test_alt_hooks_string_is_one_hook(self):
        out = highlights.tidy({"start": 0, "end": 30, "alt_hooks": "hello world"}, [], CFG)
        self.assertEqual(out["alt_hooks"], ["hello world"])
        out = highlights.tidy({"start": 0, "end": 30, "alt_hooks": 42}, [], CFG)
        self.assertEqual(out["alt_hooks"], [])

    def test_hashtags_capped_and_bare_hash_dropped(self):
        out = highlights.tidy(
            {"start": 0, "end": 30,
             "hashtags": ["#", "##", "a", "b", "c", "d", "e", "f", "g"]}, [], CFG, "Kai")
        self.assertLessEqual(len(out["hashtags"]), 6)
        self.assertIn("#kai", out["hashtags"])
        self.assertNotIn("#", out["hashtags"])
        out = highlights.tidy({"start": 0, "end": 30, "hashtags": 42}, [], CFG)
        self.assertEqual(out["hashtags"], [])


class SignalPicksTest(unittest.TestCase):
    VIDEO = {"name": "Kai", "topic": "GTA 6"}

    def test_window_shorter_than_min_len_yields_nothing(self):
        picks = highlights.signal_picks({"words": []}, [10.0] * 30, [], 0, 10, CFG, self.VIDEO, 2)
        self.assertEqual(picks, [])

    def test_short_window_pick_fits_inside(self):
        # 25 s window, min 20 / max 45: the pick must fit, not run past the end.
        picks = highlights.signal_picks({"words": []}, [10.0] * 60, [], 0, 25, CFG, self.VIDEO, 1)
        self.assertTrue(picks)
        for pick in picks:
            self.assertGreaterEqual(pick["start"], 0)
            self.assertLessEqual(pick["end"], 25)
            self.assertGreaterEqual(pick["end"] - pick["start"], CFG["min_len"])

    def test_bad_window_and_count(self):
        heard = {"words": [{"s": float("nan"), "e": 1, "w": "hi"}]}
        for lo, hi, n in ((0, 100, 0), (0, 100, -1), (-5, 100, 1),
                          (50, 40, 1), (float("nan"), 100, 1), (0, float("inf"), 1)):
            with self.subTest(lo=lo, hi=hi, n=n):
                self.assertEqual(
                    highlights.signal_picks(heard, [10.0] * 120, [], lo, hi, CFG, self.VIDEO, n),
                    [])

    def test_nan_signal_does_not_crash(self):
        picks = highlights.signal_picks(
            {"words": []}, [float("nan")] * 60 + [10.0] * 60,
            [float("nan")], 0, 120, CFG, self.VIDEO, 1)
        for pick in picks:
            self.assertTrue(math.isfinite(pick["score"]))

    def test_best_non_positive_n(self):
        cand = [{"start": 0, "end": 30, "score": 90}]
        self.assertEqual(highlights.best(cand, 0, 40), [])
        self.assertEqual(highlights.best(cand, -2, 40), [])


class StoryAndPipelineTest(unittest.TestCase):
    def test_story_alt_hooks_string_is_one_hook(self):
        job = {"offset": 0.0, "length": 30.0, "part_words": []}
        pick = {"start": 0.0, "end": 30.0}
        answer = {"verdict": "keep", "alt_hooks": "one hook here",
                  "start": float("nan"), "end": float("inf")}
        new_pick, _ = story.apply(answer, job, pick, {}, CFG, {}, 60.0)
        self.assertEqual(new_pick["alt_hooks"], ["one hook here"])
        self.assertEqual((new_pick["start"], new_pick["end"]), (0.0, 30.0))

    def test_section_bounds(self):
        class Opts:
            section = "2:00:00-1:00:00"
            new_only = False
        with self.assertRaises(Problem):
            pipeline.section_bounds(Opts(), 7200, Path("."), {"max_hours": None})
        Opts.section = "0:10:00-0:20:00"
        self.assertEqual(
            pipeline.section_bounds(Opts(), 7200, Path("."), {"max_hours": None}),
            (600.0, 1200.0))

    def test_remake_unknown_clip_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "clips.json").write_text(json.dumps(
                {"source": {"name": "Kai"}, "covered": [0, 60],
                 "clips": [{"file": "a.mp4", "files": []}]}))

            class Opts:
                clip = [2]
            with self.assertRaises(Problem):
                pipeline.remake(tmp, Opts(), CFG)


if __name__ == "__main__":
    unittest.main()
