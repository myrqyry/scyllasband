"""Experimental offline speaker-table expansion for the exact 14-voice v4 LiteRT export.

Build a separate bundle; no model retraining, waveform blending or source edits.
Intentionally reject other graph revisions until their conditioning is audited.
"""
from __future__ import annotations
import argparse
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import tempfile

import numpy as np

MANIFEST_SHA = "06d5e10d993b0db904ca0be662376e2d12600a9b5981666d5b6c92c7e4a0d80d"
GRAPH_SHA = {
    "pitch_estimator": "752d6ebb8ebdf53036eb407a0fadaec14a2571e506918ff0ec28006dbc764cca",
    "duration_predictor": "2d787f7f6b307c8658d71bab269ce168509156b36468c6def37b007c0afe0f4d",
    "vector_estimator": "23852ad48fd9823335c762c9ff5516d464a34fc2b1d0deaccd3ff4725525ca68",
    "vocoder": "d4fff14f8ac9078fd7df504340562147229ec14a69779231861ba76ee732982d",
}
VOICES = "ariadne felix gwen ink max orpheus rex scylla stone tuesday thistle kincade poppy priya".split()
LANGUAGES = "en_us en_gb es it fr de vi".split()


@dataclass(frozen=True)
class Blend:
    name: str
    a: str
    b: str
    weight: float  # default weight of b
    identity: float | None = None
    prosody: float | None = None
    vocoder: float | None = None


AXES = ("identity", "prosody", "vocoder")


@dataclass(frozen=True)
class Mixture:
    name: str
    parents: tuple[str, ...]
    weights: tuple[float, ...]
    identity: tuple[float, ...] | None = None
    prosody: tuple[float, ...] | None = None
    vocoder: tuple[float, ...] | None = None

    def __post_init__(self):
        for key in ("parents","weights",*AXES):
            value=getattr(self,key)
            if value is None and key in AXES:
                continue
            if not isinstance(value,(tuple,list)):
                raise ValueError("Mixture fields must be arrays")
            object.__setattr__(self,key,tuple(value))

    @property
    def a(self):
        return self.parents[0]


def parents_of(blend):
    return blend.parents if isinstance(blend,Mixture) else (blend.a,blend.b)


def parent_weights(blend,axis):
    if axis not in AXES:
        raise ValueError("Unknown conditioning axis")
    if isinstance(blend,Mixture):
        value=getattr(blend,axis)
        return blend.weights if value is None else value
    w=conditioning_weight(blend,axis)
    return (1-w,w)


def validate_parents(blend):
    parents=parents_of(blend)
    if not 2<=len(parents)<=4 or any(not isinstance(v,str) or v not in VOICES for v in parents) or len(set(parents))!=len(parents):
        raise ValueError("Select two to four distinct trained voices")
    validate_weights(blend)


def recipe_schema(blends):
    if any(isinstance(b,Mixture) for b in blends):
        return 3
    return 2 if any(any(getattr(b,axis) is not None for axis in AXES) for b in blends) else 1



def conditioning_weight(blend, axis):
    if axis not in AXES:
        raise ValueError("Unknown conditioning axis")
    value = getattr(blend, axis)
    return blend.weight if value is None else value


def validate_weights(blend):
    if isinstance(blend,Mixture):
        for weights in (blend.weights,*(parent_weights(blend,axis) for axis in AXES)):
            if len(weights)!=len(blend.parents) or any(isinstance(w,bool) or not isinstance(w,(int,float)) or not math.isfinite(w) or not 0<=w<=1 for w in weights) or not math.isclose(math.fsum(weights),1,abs_tol=1e-12,rel_tol=0):
                raise ValueError("Each mixture weight vector must be finite, nonnegative and sum to one")
        return
    for value in (blend.weight, *(conditioning_weight(blend, axis) for axis in AXES)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError("Conditioning weights must be finite in [0,1]")


def blend_record(blend):
    # Preserve v1 recipe representation for linked blends.
    return {k: v for k, v in vars(blend).items() if v is not None}


def _sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _align(n, alignment=4096):
    return (n + alignment - 1) // alignment * alignment


def _lerp(a, b, weight):
    # Endpoint copies preserve exact source representations.
    if weight == 0:
        return a.copy()
    if weight == 1:
        return b.copy()
    return ((1-weight)*a.astype(np.float64)+weight*b.astype(np.float64)).astype(np.float32)


def _row_quantized(a, b, sa, sb, weight):
    if weight == 0:
        return a.copy(), sa
    if weight == 1:
        return b.copy(), sb
    x = _lerp(a.astype(np.float32)*sa, b.astype(np.float32)*sb, weight)
    scale = np.float32(max(float(np.max(np.abs(x)))/127, np.finfo(np.float32).tiny))
    return np.clip(np.rint(x/scale), -127, 127).astype(np.int8), scale


def mix_rows(rows, weights):
    """Preserve one-hot and legacy two-parent interpolation exactly."""
    active=[(i,w) for i,w in enumerate(weights) if w]
    if len(active)==1:
        return rows[active[0][0]].copy()
    if len(active)==2:
        return _lerp(rows[active[0][0]],rows[active[1][0]],active[1][1])
    result=np.zeros_like(rows[0],dtype=np.float64)
    for i,w in active:
        result+=w*rows[i].astype(np.float64)
    return result.astype(np.float32)


def mix_quantized(rows, scales, weights):
    active=[(i,w) for i,w in enumerate(weights) if w]
    if len(active)==1:
        i=active[0][0]
        return rows[i].copy(),scales[i]
    if len(active)==2:
        i,j=active[0][0],active[1][0]
        return _row_quantized(rows[i],rows[j],scales[i],scales[j],active[1][1])
    x=mix_rows(rows.astype(np.float32)*scales[:,None],weights)
    scale=np.float32(max(float(np.max(np.abs(x)))/127,np.finfo(np.float32).tiny))
    return np.clip(np.rint(x/scale),-127,127).astype(np.int8),scale


def blend_rows(rows,blend,axis):
    indices=[VOICES.index(v) for v in parents_of(blend)]
    return mix_rows(rows[indices],parent_weights(blend,axis))


def blend_quantized(rows,scales,blend,axis):
    indices=[VOICES.index(v) for v in parents_of(blend)]
    return mix_quantized(rows[indices],scales[indices],parent_weights(blend,axis))


def _pack(model):
    import flatbuffers
    builder = flatbuffers.Builder(1024)
    root = model.Pack(builder)
    builder.Finish(root, file_identifier=b"TFL3")
    return builder.Output()


def _rewrite_graph(source, target, name, blends):
    from ai_edge_litert import schema_py_generated as schema
    blob = source.read_bytes()
    _require(hashlib.sha256(blob).hexdigest() == GRAPH_SHA[name], f"Unqualified graph: {name}")
    model = schema.ModelT.InitFromObj(schema.Model.GetRootAsModel(blob, 0))
    _require(not model.externalBuffers and not model.externalBufferGroups, "Unexpected external-buffer schema")
    _require(len(model.subgraphs) == {"duration_predictor":3,"pitch_estimator":9,"vector_estimator":15,"vocoder":9}[name], "Unexpected signature count")
    rows = len(VOICES)*len(LANGUAGES)
    n = len(blends)
    buffers = model.buffers
    patches = {}

    def raw(index):
        buf = buffers[index]
        if buf.offset > 1:
            _require(buf.data is None and buf.offset+buf.size<=len(blob), "Invalid external buffer")
            return memoryview(blob)[buf.offset:buf.offset+buf.size]
        _require(buf.data is not None, "Missing constant")
        return memoryview(buf.data)

    def replace(index, data):
        data=bytes(data)
        if index in patches:
            _require(patches[index]==data, "Conflicting shared buffer modification")
        patches[index]=data

    touched={}
    expected_shapes = [(rows,512),(rows,32),(rows,32),(rows,32),(rows,)]
    for g in model.subgraphs:
        def tensor(i):
            return g.tensors[i]
        def op(i, kind):
            x=g.operators[i]
            _require(model.operatorCodes[x.opcodeIndex].builtinCode==kind, "Unexpected conditioning operator")
            return x
        if name != "vocoder":
            # Audit: voice*7+language, negative index correction, reshape,
            # then five GATHER_ND tables in every signature.
            wrap=tensor(op(3,schema.BuiltinOperator.ADD).inputs[1])
            _require(bytes(raw(wrap.buffer))==np.array([rows],dtype="<i4").tobytes(), "Unexpected index wrap")
            replace(wrap.buffer,np.array([rows+n*len(LANGUAGES)],dtype="<i4").tobytes())
            stride=tensor(op(0,schema.BuiltinOperator.MUL).inputs[1])
            _require(bytes(raw(stride.buffer))==np.array([len(LANGUAGES)],dtype="<i4").tobytes(), "Unexpected language stride")
            index=op(5,schema.BuiltinOperator.RESHAPE).outputs[0]
            for i,shape in zip(range(6,11),expected_shapes,strict=True):
                lookup=op(i,schema.BuiltinOperator.GATHER_ND)
                _require(lookup.inputs[1]==index,"Unexpected conditioning index")
                t=tensor(lookup.inputs[0])
                _require(tuple(t.shape)==shape and t.type==schema.TensorType.FLOAT32 and t.shapeSignature is None,"Unexpected float table")
                values=np.frombuffer(raw(t.buffer),dtype="<f4").reshape(shape)
                shaped=values.reshape((len(VOICES),len(LANGUAGES),*shape[1:]))
                axis = "identity" if i == 6 else "prosody"
                extra=[blend_rows(shaped,b,axis) for b in blends]
                expanded=np.concatenate([shaped,*[x[None,...] for x in extra]],axis=0).reshape((rows+n*len(LANGUAGES),*shape[1:]))
                replace(t.buffer,expanded.astype("<f4",copy=False).tobytes())
                t.shape=np.array(expanded.shape,dtype=np.int32)
                touched[t.buffer]=rows+n*len(LANGUAGES)
        # The duration/pitch/flow graphs also have an independent quantized
        # speaker-ID embedding, beyond their five locale reference tables.
        # Find the lookup by its exact voice-ID input.
        voice_inputs=[i for i in g.inputs if b"voice_id" in g.tensors[i].name]
        _require(len(voice_inputs)==1,"Unexpected voice input")
        matches=[o for o in g.operators
                 if model.operatorCodes[o.opcodeIndex].builtinCode==schema.BuiltinOperator.EMBEDDING_LOOKUP
                 and o.inputs[0]==voice_inputs[0]]
        _require(len(matches)==1,"Unexpected direct speaker lookup count")
        lookup=matches[0]
        width={"duration_predictor":320,"pitch_estimator":384,"vector_estimator":512,"vocoder":384}[name]
        t=tensor(lookup.inputs[1]); q=t.quantization
        _require(tuple(t.shape)==(len(VOICES),width) and t.type==schema.TensorType.INT8 and t.shapeSignature is None,"Unexpected speaker embedding table")
        _require(q.quantizedDimension==0 and len(q.scale)==len(q.zeroPoint)==len(VOICES)
                 and np.all(q.zeroPoint==0) and np.isfinite(q.scale).all() and np.all(q.scale>0)
                 and q.min is None and q.max is None and q.details is None,"Unexpected speaker embedding quantization")
        values=np.frombuffer(raw(t.buffer),dtype=np.int8).reshape(t.shape)
        rows_and_scales=[blend_quantized(values,q.scale,b,"vocoder" if name=="vocoder" else "identity") for b in blends]
        expanded=np.concatenate([values,np.stack([r[0] for r in rows_and_scales])])
        replace(t.buffer,expanded.tobytes())
        t.shape=np.array(expanded.shape,dtype=np.int32)
        q.scale=np.concatenate([q.scale,np.asarray([r[1] for r in rows_and_scales],dtype=np.float32)])
        q.zeroPoint=np.concatenate([q.zeroPoint,np.zeros(n,dtype=np.int64)])
        touched[t.buffer]=len(VOICES)+n

    # The exact pinned graphs share table buffers across signatures.
    # Check every table reference was resized, not just the first signature.
    for g in model.subgraphs:
        for t in g.tensors:
            if t.buffer in touched:
                _require(int(t.shape[0])==touched[t.buffer], "Unmodified shared table reference")

    # Preserve original external weight bytes verbatim; keep their offsets
    # relative to a common aligned shift. Modified external buffers are
    # appended separately. Repack only FlatBuffer metadata, never weights.
    external={i:(buf.offset,buf.size) for i,buf in enumerate(buffers) if buf.offset>1}
    first=min(offset for offset,size in external.values())
    for i,data in patches.items():
        if i not in external:
            buffers[i].data=np.frombuffer(data,dtype=np.uint8).copy()
    # Reserve conservative metadata headroom, aligned for every old buffer.
    shift=_align(max(0,len(_pack(model))-first)+65536)
    pos=_align(len(blob)+shift)
    appended=[]
    for i,(offset,size) in external.items():
        buf=buffers[i]
        if i in patches:
            data=patches[i]
            buf.offset=pos;buf.size=len(data)
            appended.append((pos,data));pos=_align(pos+len(data))
        else:
            buf.offset=offset+shift
    header=_pack(model)
    _require(len(header)<=first+shift,"Repacked metadata overlaps external weights")
    with target.open("wb") as f:
        f.write(header)
        f.seek(first+shift)
        f.write(memoryview(blob)[first:])
        for offset,data in appended:
            f.seek(offset);f.write(data)
    return {"sha256":_sha(target),"modified_buffers":len(patches)}


def build_bundle(source, output, blends):
    from .contract import validate_bundle_layout
    source,output=Path(source).resolve(strict=True),Path(output).resolve()
    _require(not output.exists() and source not in output.parents and output not in source.parents,
             "Output must be a separate nonexistent directory")
    _require(_sha(source/"manifest.json")==MANIFEST_SHA,"Only the exact 14-voice v4-20261106 LiteRT manifest is qualified")
    manifest=json.loads((source/"manifest.json").read_text())
    index=json.loads((source/"assets/voices.json").read_text())
    langs=json.loads((source/"assets/languages.json").read_text())
    _require(index==[dict(id=v,index=i) for i,v in enumerate(VOICES)],"Voice index differs")
    _require(langs==[dict(id=v,index=i) for i,v in enumerate(LANGUAGES)],"Language index differs")
    blends=list(blends)
    _require(1<=len(blends)<=32,"Select 1..32 blends")
    used=set(VOICES)
    parents={v["id"]:v for v in manifest["voices"]}
    for b in blends:
        _require(isinstance(b.name,str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,39}",b.name) and b.name not in used,"Invalid or duplicate blend ID")
        validate_parents(b)
        common=[v for v in parents[b.a]["languages"] if all(v in parents[p]["languages"] for p in parents_of(b))]
        _require(bool(common),"Parents share no supported languages")
        used.add(b.name)
        default=parents[b.a]["default_language"]
        if default not in common: default=common[0]
        manifest["voices"].append(dict(id=b.name,name=b.name,languages=common,default_language=default,
                                       embedding_path=None,styles=["default"]))
        manifest["controls"]["delivery"]["voice_locales"][b.name]=common
        controls=manifest["controls"]
        ps=parent_weights(b,"prosody")
        ids=parents_of(b)
        controls["pitch"]["edges"][b.name]=[math.fsum(w*controls["pitch"]["edges"][v][i] for v,w in zip(ids,ps)) for i in range(2)]
        controls["delivery"]["defaults"][b.name]={key:math.fsum(w*controls["delivery"]["defaults"][v][key] for v,w in zip(ids,ps)) for key in ("intensity","pace","pitch")}
        centers=controls["delivery_modes"]["singing"]["voice_midi_center"]
        centers[b.name]=math.fsum(w*centers[v] for v,w in zip(ids,ps))
        index.append(dict(id=b.name,index=len(index)))
    for name,sha in GRAPH_SHA.items():
        _require(_sha(source/"litert"/(name+".tflite"))==sha,f"Unqualified source graph {name}")
    # BigVGAN uses a different dense speaker selector, not the lookup tables
    # audited here. Remove that optional decoder from the derived bundle.
    controls=manifest["controls"]
    controls["decoders"].pop("bigvgan")
    controls["delivery_modes"]["singing"]["decoder"]="vocos"
    for bucket in controls["target_buckets"]["buckets"]:
        bucket.pop("vocoder_bigvgan",None)
    manifest["components"].pop("vocoder_bigvgan_256")
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".voice-blend-",dir=output.parent) as tmp:
        staged=Path(tmp)/"bundle"
        shutil.copytree(source,staged,ignore=shutil.ignore_patterns(".cache","vocoder_bigvgan.tflite",*(name+".tflite" for name in GRAPH_SHA)))
        graph_report={}
        for name in GRAPH_SHA:
            graph_report[name]=_rewrite_graph(source/"litert"/(name+".tflite"),staged/"litert"/(name+".tflite"),name,blends)
        (staged/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
        (staged/"assets/voices.json").write_text(json.dumps(index,indent=2)+"\n")
        (staged/"voice_blends.json").write_text(json.dumps({
            "schema":recipe_schema(blends),"experimental":True,"method":"linear-conditioning-table-interpolation",
            "qualification":"v4 LiteRT speech; optional BigVGAN excluded; singing not qualified",
            "source_manifest_sha256":MANIFEST_SHA,"source_graphs":GRAPH_SHA,"graphs":graph_report,
            "blends":[blend_record(b) for b in blends]},indent=2)+"\n")
        validate_bundle_layout(staged)
        _require(not output.exists(),"Output appeared during build")
        staged.rename(output)
    return output


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle",required=True,type=Path)
    p.add_argument("--output",required=True,type=Path)
    p.add_argument("--blend",action="append",default=[],metavar="NAME:A:B:WEIGHT[:IDENTITY:PROSODY:VOCODER]")
    p.add_argument("--recipe",type=Path,help="portable DesignBook JSON with pair or multi-parent designs")
    args=p.parse_args(argv)
    try:
        from .voice_studio import DesignBook
        blends=list(DesignBook.load(args.recipe).blends) if args.recipe else []
        for value in args.blend:
            parts=value.split(":")
            if len(parts) not in (4,7):
                raise ValueError("Expected NAME:A:B:WEIGHT or NAME:A:B:WEIGHT:IDENTITY:PROSODY:VOCODER")
            blends.append(Blend(*parts[:3],*(float(x) for x in parts[3:])))
        print(build_bundle(args.bundle,args.output,blends))
    except (ValueError,OSError,ImportError) as exc:
        p.error(str(exc))


if __name__=="__main__":
    # Recipe loading imports the canonical module; use the same class identities.
    from .voice_blend import main as canonical_main
    canonical_main()
