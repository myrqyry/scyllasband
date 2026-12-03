"""Bounded session-local audio reuse and latest-only interactive preview."""
from collections import OrderedDict
from pathlib import Path
import shutil
import subprocess

from .voice_blend import AXES, parents_of, parent_weights


def clip_key(spec, blend):
    parents=parents_of(blend)
    ratios=tuple(parent_weights(blend,axis) for axis in AXES)
    for i,v in enumerate(parents):
        if all(row[i]==1 and all(w==0 for j,w in enumerate(row) if j!=i) for row in ratios):
            return spec,("parent",v)
    return spec,(parents,ratios)


class ClipCache:
    """One worker owns the cache. Store immutable WAV bytes, not paths."""
    def __init__(self,max_bytes=16*1024*1024,max_entries=48):
        self.max_bytes=max_bytes
        self.max_entries=max_entries
        self.size_bytes=0
        self._clips=OrderedDict()

    def get(self,key):
        data=self._clips.get(key)
        if data is not None:
            self._clips.move_to_end(key)
        return data

    def put(self,key,data):
        data=bytes(data)
        old=self._clips.pop(key,None)
        if old is not None:
            self.size_bytes-=len(old)
        if len(data)>self.max_bytes or self.max_entries<1:
            return
        self._clips[key]=data
        self.size_bytes+=len(data)
        while self.size_bytes>self.max_bytes or len(self._clips)>self.max_entries:
            _,old=self._clips.popitem(last=False)
            self.size_bytes-=len(old)


class LatestPreview:
    """GUI-thread state: at most one running and one replaceable pending job."""
    def __init__(self):
        self.serial=0
        self.pending=None
        self.active=None

    def offer(self,value):
        self.serial+=1
        self.pending=(self.serial,value)
        return self.serial

    def take(self):
        if self.active is not None or self.pending is None:
            return None
        job=self.pending
        self.pending=None
        self.active=job[0]
        return job

    def finish(self,serial):
        if self.active!=serial:
            return False
        self.active=None
        return self.serial==serial

    def invalidate(self):
        self.serial+=1
        self.pending=None


class LocalPlayback:
    """Own only our player child process. Never change system audio settings."""
    def __init__(self):
        self.command=next((p for name in ("paplay","pw-play","aplay") if (p:=shutil.which(name))),None)
        self.process=None

    def stop(self):
        proc,self.process=self.process,None
        if proc is None:
            return
        if proc.poll() is None:
            proc.terminate()
            try:proc.wait(timeout=.25)
            except subprocess.TimeoutExpired:
                proc.kill();proc.wait()

    def play(self,path):
        self.stop()
        if self.command is None:
            raise RuntimeError("No local WAV player available; use the audition gallery")
        path=Path(path).resolve(strict=True)
        self.process=subprocess.Popen([self.command,str(path)],stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        return self.process

    def poll(self):
        if self.process is None:return None
        result=self.process.poll()
        if result is not None:self.process=None
        return result
