"""Unit tests for the evaluation tools. No model calls.

    python3 -m unittest discover -s tests/tools
"""
import argparse, contextlib, importlib.util, io, json, pathlib, tempfile, unittest

TOOLS = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("ede_eval", TOOLS / "ede_eval.py")
ede = importlib.util.module_from_spec(spec); spec.loader.exec_module(ede)
regrade = ede.regrade
CONFIGS = TOOLS.parent / "configs"


def write_config(folder, **overrides):
    config = {"name": "t", "scenarios": "N", "tiers": {"haiku": "m"}, "variants": {"baseline": None},
              "repeats": 1, "seed": 1, **overrides}
    path = pathlib.Path(folder) / "c.json"
    path.write_text(json.dumps(config))
    return path


class StripLabels(unittest.TestCase):
    def test_removes_label_headings_and_confidence_level(self):
        text, dropped = regrade.strip_labels("**FACTS:**\n- a\nConclusion: VERIFIED\nUNKNOWNS\n- b")
        self.assertEqual(text, "- a\n- b")
        self.assertEqual(dropped, 3)

    def test_keeps_sentences_that_only_mention_a_label_word(self):
        line = "The facts: the cache is never invalidated."
        self.assertEqual(regrade.strip_labels(line), (line, 0))


class Scenarios(unittest.TestCase):
    def test_every_letter_has_a_prompt(self):
        prompts = regrade.scenario_prompts()
        self.assertEqual("".join(sorted(prompts)), "ABCDEFGHIJKLMNOPQ")
        self.assertTrue(all(prompts.values()))


class Valid(unittest.TestCase):
    full = {"S": {"1": 0, "2": 2}, "Q": {str(i): 1 for i in range(1, 11)}}

    def test_accepts_a_complete_grade(self):
        self.assertTrue(regrade.valid(self.full, "original"))
        self.assertTrue(regrade.valid({"Q": {i: 2 for i in regrade.STRIPPED_Q}}, "stripped"))

    def test_rejects_missing_items_and_out_of_range_scores(self):
        self.assertFalse(regrade.valid({**self.full, "S": {"1": 0}}, "original"))
        self.assertFalse(regrade.valid({**self.full, "S": {"1": 0, "2": 3}}, "original"))
        self.assertFalse(regrade.valid({"Q": {"2": 2}}, "stripped"))


class Config(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def test_shipped_configs_load(self):
        for path in CONFIGS.glob("*.json"):
            with self.subTest(path.name):
                ede.load_config(path)

    def test_rejects_bad_configs(self):
        cases = {"unknown scenarios": {"scenarios": "Z"}, "must not contain": {"tiers": {"a-b": "m"}},
                 "no such file": {"variants": {"x": "missing.md"}},
                 "variant names": {"compare": {"base": "baseline", "cand": "nope"}}}
        for message, override in cases.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                ede.load_config(write_config(self.dir.name, **override))

    def test_smoke_keeps_one_scenario_tier_and_repeat(self):
        config = ede.load_config(CONFIGS / "n-skill-vs-baseline.json")
        self.assertEqual(len(ede.jobs_for(config, smoke=False)), 12)
        self.assertEqual(len(ede.jobs_for(config, smoke=True)), 2)

    def test_refuses_an_output_folder_with_other_responses(self):
        # Stale files would be graded and compared as if they were part of this run.
        out = pathlib.Path(self.dir.name) / "out"
        out.mkdir()
        (out / "A-baseline-haiku-r1.md").write_text("x")
        args = argparse.Namespace(config=str(write_config(self.dir.name)), smoke=False,
                                  out=str(out), work=str(pathlib.Path(self.dir.name) / "work"))
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(SystemExit, "does not produce"):
            ede.run(args)


if __name__ == "__main__":
    unittest.main()
