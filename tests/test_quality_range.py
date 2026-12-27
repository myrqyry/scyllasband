"""Opt-in delivery range and NFE presets: contract tests against fake graphs."""
from __future__ import annotations

import unittest
import numpy as np

from scyllasband.delivery import delivery_spec, delivery_tensors, resolve_delivery
from scyllasband.planner import parse_group_lines
from scyllasband.runtime import ScyllasBandRuntime
from scyllasband.streaming import StreamOptions, synthesize_plan_stream
from test_runtime import _fake_engine, Sentence


class RangeQualityTest(unittest.TestCase):
    def test_expanded_values_and_default_unchanged(self):
        self.assertEqual(resolve_delivery("energy=4,tension=0")["energy"], 2.3)
        wide = resolve_delivery("range=expanded,energy=4,tension=0,valence=3.7")
        self.assertEqual((wide["energy"], wide["tension"], wide["valence"]), (4., 0., 3.7))
        self.assertAlmostEqual(float(delivery_tensors("range=expanded,energy=4")[0][0,0]), 0.5)
        self.assertTrue(delivery_spec("range=expanded,energy=4").startswith("range=expanded,"))
        with self.assertRaisesRegex(ValueError, "range"):
            resolve_delivery("range=unlimited,energy=3")

    def test_tag_and_global_expansion_reach_stream_tensors(self):
        engine = _fake_engine()
        runtime = ScyllasBandRuntime(engine, bundle_dir=engine.bundle_dir, backend="onnx")
        rows = parse_group_lines("[scylla:en_us:range=expanded,energy=4] ab ab.", default_voice="scylla", default_language="en_us")
        plan = runtime.plan_records(rows)
        list(synthesize_plan_stream(engine, plan, StreamOptions(steps=1, seed=1)))
        self.assertAlmostEqual(float(next(x for x in engine._fake.calls if x["name"] == "duration_predictor")["delivery_values"][0,0]), 0.5)
        self.assertTrue(plan.chunks[0].expand_delivery_range)
        plan2 = runtime.plan_text("ab ab.", voice_id="scylla", delivery="energy=4", expand_delivery_range=True)
        self.assertEqual(plan2.chunks[0].delivery["energy"], 4)

    def test_old_positional_request_arguments_remain_valid(self):
        from scyllasband.runtime import SynthesisRequest
        request = SynthesisRequest("Hello.", "scylla", "en_us", None, 1.25)
        self.assertEqual(request.speed, 1.25)
        self.assertEqual(request.quality, "standard")

    def test_quality_presets_overrides_and_validation(self):
        engine = _fake_engine()
        runtime = ScyllasBandRuntime(engine, bundle_dir=engine.bundle_dir, backend="onnx")
        self.assertEqual((runtime.stream_options().steps, runtime.stream_options().sampler), (4, "euler"))
        self.assertEqual((runtime.stream_options(quality="high").steps, runtime.stream_options(quality="high").sampler), (8, "heun"))
        self.assertEqual((runtime.stream_options(quality="ultra").steps, runtime.stream_options(quality="ultra").sampler), (16, "rk4"))
        self.assertEqual((runtime.stream_options(quality="ultra", steps=2, sampler="midpoint").steps,
                          runtime.stream_options(quality="ultra", steps=2, sampler="midpoint").sampler), (2, "midpoint"))
        for kwargs in ({"quality": "bogus"}, {"steps": -1}, {"steps": 0}, {"sampler": "bad"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                runtime.stream_options(**kwargs)


    def test_cli_exposes_presets_and_range_option(self):
        from scyllasband.cli import build_parser, _options
        parser = build_parser()
        args = parser.parse_args(["speak", "--quality", "ultra", "--expand-delivery-range", "--voice", "scylla", "ab."])
        options = _options(args)
        self.assertEqual(options["quality"], "ultra")
        self.assertTrue(options["expand_delivery_range"])
        self.assertIsNone(options["temperature"])
        for command in ("speak", "group-speak", "stream", "plan"):
            args = parser.parse_args([command, "--quality", "high", "--expand-delivery-range", "ab."])
            self.assertEqual(args.quality, "high")
            self.assertTrue(args.expand_delivery_range)

    def test_group_speak_cli_respects_expand_delivery_range(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import patch
        from scyllasband import cli

        captured = {}

        class FakeRuntime:
            def render_records(self, records, **kwargs):
                captured["records"] = records
                captured["kwargs"] = kwargs
                return SimpleNamespace(audio=np.zeros(16, dtype=np.float32), sample_rate=24000, metadata={})

        with TemporaryDirectory() as tmp:
            out_wav = Path(tmp) / "out.wav"
            with patch.object(cli, "_runtime", return_value=FakeRuntime()):
                rc = cli.main(["group-speak", "--expand-delivery-range", "-o", str(out_wav),
                               "[scylla:en_us:energy=4] ab."])
            self.assertEqual(rc, 0)
            self.assertTrue(captured["kwargs"]["expand_delivery_range"])
            self.assertEqual(resolve_delivery(captured["records"][0]["delivery"])["energy"], 4.0)
            self.assertIn("range=expanded,", captured["records"][0]["delivery"])

            with patch.object(cli, "_runtime", return_value=FakeRuntime()):
                rc = cli.main(["group-speak", "-o", str(out_wav), "[scylla:en_us:energy=4] ab."])
            self.assertEqual(rc, 0)
            self.assertFalse(captured["kwargs"]["expand_delivery_range"])
            self.assertEqual(resolve_delivery(captured["records"][0]["delivery"])["energy"], 2.3)

            with patch.object(cli, "_runtime", return_value=FakeRuntime()):
                rc = cli.main(["group-speak", "--expand-delivery-range", "-o", str(out_wav),
                               "[scylla:en_us:range=standard,energy=4] ab."])
            self.assertEqual(rc, 0)
            self.assertEqual(resolve_delivery(captured["records"][0]["delivery"])["energy"], 2.3)

    def test_explicit_standard_marker_overrides_global_expand(self):
        engine = _fake_engine()
        runtime = ScyllasBandRuntime(engine, bundle_dir=engine.bundle_dir, backend="onnx")
        plan = runtime.plan_text("ab.", voice_id="scylla", delivery="range=standard,energy=4",
                                 expand_delivery_range=True)
        self.assertFalse(plan.chunks[0].expand_delivery_range)
        self.assertEqual(plan.chunks[0].delivery["energy"], 2.3)
        rows = parse_group_lines("[scylla:en_us:range=expanded,energy=4] ab. [scylla:en_us:range=standard,energy=4] ab.",
                                 default_voice="scylla", default_language="en_us")
        plan = runtime.plan_records(rows)
        self.assertEqual(len({c.chain_id for c in plan.chunks}), 2)
        self.assertEqual([c.delivery["energy"] for c in plan.chunks], [4., 2.3])
    def test_solver_evaluation_count_and_fused_bypass(self):
        engine = _fake_engine(apple=True)
        sentence = Sentence(phones=["<sil>", "a", "b", "<end_stmt>", "<sil>"], word_starts=[])
        feed = delivery_tensors(None)[:2]
        for sampler, expected in (("euler", 2), ("heun", 4), ("midpoint", 4), ("rk4", 8)):
            engine._fake.calls.clear()
            out = engine.synthesize_sentence(sentence, voice="scylla", language="en_us", delivery=feed, sampler=sampler,
                                             steps=2, rng=np.random.default_rng(9))
            names = [c["name"] for c in engine._fake.calls]
            self.assertEqual(sum(n.startswith("vector_estimator") for n in names), expected)
            self.assertFalse(out.metadata["fused_flow"])
            self.assertTrue(np.isfinite(out.latents).all())
