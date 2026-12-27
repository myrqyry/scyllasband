import argparse
import unittest
from types import SimpleNamespace

from scyllasband.cli import _options
from scyllasband.planner import plan_records


class PlannerExpandedRangeTests(unittest.TestCase):
    def test_expanded_delivery_values_stay_in_separate_chains(self):
        records = [
            {"voice": "scylla", "language": "en_us", "text": "First line.", "intensity": 2.1},
            {"voice": "scylla", "language": "en_us", "text": "Second line.", "intensity": 2.4},
        ]
        plan = plan_records(records, resolve_language=lambda _v, lang: lang or "en_us", normalize=False)
        self.assertEqual(len(plan.chunks), 2)
        self.assertNotEqual(plan.chunks[0].chain_id, plan.chunks[1].chain_id)
        self.assertAlmostEqual(plan.chunks[0].delivery["intensity"], 2.1)
        self.assertAlmostEqual(plan.chunks[1].delivery["intensity"], 2.4)


class CliPunctuationPauseCapabilityTests(unittest.TestCase):
    def _args(self, *, engine=None, punctuation_pause_ms=120.0):
        return argparse.Namespace(
            steps=None,
            sampler=None,
            speed=1.0,
            seed=None,
            temperature=1.0,
            pause_ms=0.0,
            style=None,
            creak_rule=None,
            edge_silence=None,
            engine=engine,
            punctuation_pause_ms=punctuation_pause_ms,
        )

    def test_auto_selected_python_runtime_rejects_punctuation_pause(self):
        with self.assertRaisesRegex(ValueError, "Punctuation timing requires the native engine"):
            _options(self._args(engine=None), runtime=SimpleNamespace())

    def test_native_runtime_with_capability_accepts_punctuation_pause(self):
        runtime = SimpleNamespace(library=SimpleNamespace(has_punctuation_timing=True))
        opts = _options(self._args(engine=None, punctuation_pause_ms=120.0), runtime=runtime)
        self.assertEqual(opts["punctuation_pause_ms"], 120.0)


if __name__ == "__main__":
    unittest.main()
