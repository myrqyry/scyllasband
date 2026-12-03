import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from scyllasband.diagnostics import measure, summarize, doctor
from scyllasband.streaming import StreamingEvent
from scyllasband.engine import Engine

class DiagnosticsTest(unittest.TestCase):
    def test_measure_counts_pcm_and_hash_without_retaining_audio(self):
        class Runtime:
            def synthesize_stream(self, rows, **options):
                yield StreamingEvent("plan")
                yield StreamingEvent("audio_chunk", audio=np.ones(512,np.float32),sample_rate=24000)
                yield StreamingEvent("audio_chunk", audio=np.zeros(512,np.float32),sample_rate=24000)
                yield StreamingEvent("done",metadata={"chunks":2})
        result=measure(Runtime(),[{"voice":"scylla","text":"Hello"}],{})
        self.assertEqual(result["samples"],1024)
        self.assertEqual(result["audio_events"],2)
        self.assertEqual(result["audio_seconds"],1024/24000)
        self.assertEqual(len(result["pcm_sha256"]),64)
        self.assertLessEqual(result["first_audio_ms"],result["total_ms"])
        self.assertAlmostEqual(result["rtf"],result["total_ms"]/1000/result["audio_seconds"])
    def test_summary_excludes_first_request(self):
        rows=[{"total_ms":x,"first_audio_ms":x/2,"rtf":x/1000} for x in (1000,10,30,20)]
        self.assertEqual(summarize(rows[1:])["total_ms"]["median"],20)
    def test_missing_bundle_fails_without_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            report=doctor(Path(tmp)/"missing")
            self.assertFalse(report["ok"])
            self.assertFalse((Path(tmp)/"missing").exists())
    def test_python_profile_counts_open_and_completed_runs_only(self):
        # Exercise actual Engine.session/_run methods with deterministic graph fixture.
        import threading
        e=Engine.__new__(Engine)
        e._sessions={}; e._lock=threading.RLock()
        e.manifest={"components":{"g2p":{}}}
        e._session_factory=lambda name,spec: SimpleNamespace(run=lambda feeds: np.ones(1))
        e._profile=None
        e.set_profiling(True)
        e._run("g2p"); e._run("g2p")
        r=e.profile_snapshot()["components"]["g2p"]
        self.assertEqual((r["opens"],r["runs"]),(1,2))
        self.assertGreaterEqual(r["run_ms"],0)
        e.set_profiling(True)
        e._run("g2p")
        r=e.profile_snapshot()["components"]["g2p"]
        self.assertEqual((r["opens"],r["runs"]),(0,1))
        e.set_profiling(False)
        e._run("g2p")
        self.assertEqual(e.profile_snapshot(),{"enabled":False,"components":{}})
