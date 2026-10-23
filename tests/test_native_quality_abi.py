"""ABI quality presets exercised against a compiled native lib when provided."""
from __future__ import annotations

import ctypes as C
import os
import unittest


class _Request(C.Structure):
    _fields_ = [
        ("text", C.c_void_p), ("voice_id", C.c_void_p),
        ("language", C.c_void_p), ("delivery", C.c_void_p),
        ("speed", C.c_float), ("steps", C.c_int32), ("sampler", C.c_int32),
        ("seed", C.c_uint64), ("has_seed", C.c_int32),
        ("temperature", C.c_float), ("normalize_text", C.c_int32),
    ]


class QualityAbiTest(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("SCYLLASBAND_NATIVE_LIBRARY"), "set SCYLLASBAND_NATIVE_LIBRARY to a built lib")
    def test_binary_compatible_quality_helper(self):
        lib = C.CDLL(os.environ["SCYLLASBAND_NATIVE_LIBRARY"])
        lib.scyllasband_request_init.argtypes = [C.POINTER(_Request)]
        lib.scyllasband_request_set_quality.argtypes = [C.POINTER(_Request), C.c_int32]
        lib.scyllasband_request_set_quality.restype = C.c_int32
        request = _Request()
        lib.scyllasband_request_init(C.byref(request))
        self.assertEqual((request.steps, request.sampler, request.temperature), (0, 0, 1.0))
        for tier, steps, sampler, temperature in ((0, 0, 0, 1.0), (1, 2, 2, 1.0), (2, 8, 1, .92), (3, 16, 4, .88)):
            with self.subTest(tier=tier):
                self.assertEqual(lib.scyllasband_request_set_quality(C.byref(request), tier), 0)
                self.assertEqual((request.steps, request.sampler), (steps, sampler))
                self.assertAlmostEqual(request.temperature, temperature, places=6)
        self.assertNotEqual(lib.scyllasband_request_set_quality(C.byref(request), 99), 0)
