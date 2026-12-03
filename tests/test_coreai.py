"""Core AI session-runner contracts using a fake async backend; no Apple runtime required."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import gc
from pathlib import Path
import sys
import threading
import types
import unittest
from unittest.mock import patch

import numpy as np

from scyllasband.coreai import coreai_session_factory


class _FakeArray:
    def __init__(self, value):
        self.value = np.asarray(value, dtype=np.float32)

    def numpy(self):
        return self.value


class _FakeFunction:
    def __init__(self, barrier):
        self.barrier = barrier
        self.active = 0
        self.max_active = 0

    def desc(self):
        return None

    def __call__(self, arrays):
        async def run():
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            try:
                await asyncio.sleep(0.03)
                return {"result": _FakeArray(arrays["data"].value)}
            finally:
                self.active -= 1

        self.barrier.wait(timeout=2)
        return run()


class _FakeModel:
    function_names = ["main"]

    def __init__(self, function):
        self.function = function

    async def load_function(self, name):
        return self.function


class CoreAIConcurrencyTest(unittest.TestCase):
    def test_parallel_runs_are_serialized_and_loop_closes_with_sessions(self):
        barrier = threading.Barrier(2)
        function = _FakeFunction(barrier)
        model = _FakeModel(function)
        runtime = types.ModuleType("coreai.runtime")
        runtime.NDArray = _FakeArray

        class Descriptor:
            dtype = "float32"

        function.desc = types.SimpleNamespace(input_descriptor=lambda name: Descriptor())

        class AIModel:
            @staticmethod
            async def load(path, specialization_options):
                return model

        class ComputeUnitKind:
            @staticmethod
            def gpu():
                return "gpu"

        class SpecializationOptions:
            @staticmethod
            def from_preferred_compute_unit_kind(value):
                return value

        runtime.AIModel = AIModel
        runtime.ComputeUnitKind = ComputeUnitKind
        runtime.SpecializationOptions = SpecializationOptions
        coreai = types.ModuleType("coreai")
        coreai.runtime = runtime
        created_loops = []
        original_new_event_loop = asyncio.new_event_loop

        def tracking_loop():
            loop = original_new_event_loop()
            created_loops.append(loop)
            return loop

        spec = {"artifacts": {"coreai": {"path": "mock.aimodel", "function": "main"}}, "inputs": ["data"]}
        with patch.dict(sys.modules, {"coreai": coreai, "coreai.runtime": runtime}):
            with patch("scyllasband.coreai.asyncio.new_event_loop", tracking_loop):
                factory = coreai_session_factory(Path("/tmp"))
                session = factory("g2p", spec)
                with ThreadPoolExecutor(max_workers=2) as pool:
                    futures = [pool.submit(session.run, {"data": np.array([i], np.float32)}) for i in (1, 2)]
                    results = [f.result(timeout=4) for f in futures]
                self.assertEqual([v.item() for v in results], [1., 2.])
                self.assertEqual(function.max_active, 1)
                del session, factory
                gc.collect()
                self.assertTrue(created_loops[0].is_closed())
