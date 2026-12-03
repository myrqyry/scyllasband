"""Pinned experimental preview export with explicit float conditioning inputs.

No live model replacement. One private model and runtime per preview session;
static bundle export remains a separate operation.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import tempfile
import numpy as np

from .voice_blend import (GRAPH_SHA, MANIFEST_SHA, VOICES, LANGUAGES, _sha,
                          _require, _pack, _align, _lerp, _row_quantized,
                          conditioning_weight, blend_record)
from .voice_studio import check_blend, common_languages, source_voices

CONTRACT = "scyllasband_preview_conditioning_v1"
REFERENCE_INPUTS = ["preview_identity","preview_baseline","preview_delta",
                    "preview_mask","preview_confidence","preview_speaker"]
WIDTHS = {"duration_predictor":320, "vector_estimator":640, "vocoder":384}


def _convert(source, target, name):
    from ai_edge_litert import schema_py_generated as schema
    blob=source.read_bytes()
    import hashlib
    _require(hashlib.sha256(blob).hexdigest()==GRAPH_SHA[name], f"Unqualified graph {name}")
    model=schema.ModelT.InitFromObj(schema.Model.GetRootAsModel(blob,0))
    _require(not model.externalBuffers and not model.externalBufferGroups,"Unexpected external buffers")
    _require(len(model.subgraphs)==(1 if name=="duration_predictor" else 6),"Unexpected subgraph count")
    rows=len(VOICES)*len(LANGUAGES)
    tables={}
    def raw(i):
        b=model.buffers[i]
        if b.offset>1:
            _require(b.data is None and b.offset+b.size<=len(blob),"Invalid external buffer")
            return memoryview(blob)[b.offset:b.offset+b.size]
        _require(b.data is not None,"Missing table data")
        return memoryview(b.data)
    def table(key,data):
        data=np.asarray(data).copy()
        if key in tables:
            _require(tables[key].dtype==data.dtype and tables[key].shape==data.shape and tables[key].tobytes()==data.tobytes(),"Nonidentical bucket tables")
        else: tables[key]=data
    for j,g in enumerate(model.subgraphs):
        signatures=[s for s in model.signatureDefs if s.subgraphIndex==j]
        _require(len(signatures)==1,"Unexpected signature mapping")
        sig=signatures[0]
        def opcode(o): return model.operatorCodes[o.opcodeIndex].builtinCode
        removed=[]
        outputs=[]
        if name!="vocoder":
            for i,shape in zip(range(9,14),[(rows,512),(rows,32),(rows,32),(rows,32),(rows,)],strict=True):
                o=g.operators[i]
                _require(opcode(o)==schema.BuiltinOperator.GATHER_ND,"Unexpected reference lookup")
                t=g.tensors[o.inputs[0]]
                _require(t.type==schema.TensorType.FLOAT32 and tuple(t.shape)==shape,"Unexpected reference table")
                table(str(i),np.frombuffer(raw(t.buffer),dtype="<f4").reshape(shape))
                removed.append(i);outputs.append(int(o.outputs[0]))
        cast=g.operators[7 if name=="vocoder" else 0]
        _require(opcode(cast)==schema.BuiltinOperator.CAST,"Unexpected voice cast")
        matches=[(i,o) for i,o in enumerate(g.operators)
                 if opcode(o)==schema.BuiltinOperator.EMBEDDING_LOOKUP and o.inputs[0]==cast.outputs[0]]
        _require(len(matches)==1,"Unexpected speaker lookup")
        i,o=matches[0]
        t=g.tensors[o.inputs[1]];q=t.quantization
        _require(t.type==schema.TensorType.INT8 and tuple(t.shape)==(len(VOICES),WIDTHS[name])
                 and q.quantizedDimension==0 and len(q.scale)==len(q.zeroPoint)==len(VOICES)
                 and np.all(q.zeroPoint==0) and np.isfinite(q.scale).all() and np.all(q.scale>0),"Unexpected speaker table")
        table("speaker",np.frombuffer(raw(t.buffer),dtype=np.int8).reshape(t.shape))
        table("scale",np.asarray(q.scale,dtype=np.float32))
        removed.append(i);outputs.append(int(o.outputs[0]))
        start=len(g.inputs)
        _require({x.name for x in sig.inputs}=={f"args_{k}".encode() for k in range(start)},"Unexpected signature names")
        for k,idx in enumerate(outputs):
            t=g.tensors[idx]
            shape=([1,512],[1,32],[1,32],[1,32],[1],[1,WIDTHS[name]])[k] if name!="vocoder" else [1,384]
            _require(t.type==schema.TensorType.FLOAT32 and t.buffer==0 and list(t.shape)==shape,"Unexpected lookup output")
            _require(sum(idx in op.outputs for op in g.operators)==1,"Unexpected producer count")
            item=schema.TensorMapT()
            item.name=f"args_{start+k}".encode();item.tensorIndex=idx
            sig.inputs.append(item)
        g.inputs=np.concatenate([g.inputs,np.asarray(outputs,dtype=np.int32)])
        g.operators=[o for i,o in enumerate(g.operators) if i not in removed]
    # Metadata is repacked once; every unmodified external buffer is moved
    # by the same aligned offset. No runtime mutation of compiled weights.
    external=[b for b in model.buffers if b.offset>1]
    first=min(b.offset for b in external)
    shift=_align(max(0,len(_pack(model))-first)+65536)
    for b in external: b.offset+=shift
    header=_pack(model)
    _require(len(header)<=first+shift,"Metadata overlaps weights")
    with target.open("wb") as f:
        f.write(header);f.seek(first+shift);f.write(memoryview(blob)[first:])
    return tables


def build_preview_bundle(source, output):
    source,output=Path(source).resolve(strict=True),Path(output).resolve()
    _require(not output.exists() and source not in output.parents and output not in source.parents,"Choose a new separate preview directory")
    _require(_sha(source/"manifest.json")==MANIFEST_SHA,"Unqualified preview source")
    manifest=json.loads((source/"manifest.json").read_text())
    _require(json.loads((source/"assets/voices.json").read_text())==[dict(id=v,index=i) for i,v in enumerate(VOICES)],"Unexpected voice IDs")
    _require(json.loads((source/"assets/languages.json").read_text())==[dict(id=v,index=i) for i,v in enumerate(LANGUAGES)],"Unexpected locale IDs")
    output.parent.mkdir(parents=True,exist_ok=True)
    tables={}
    with tempfile.TemporaryDirectory(prefix=".dynamic-preview-",dir=output.parent) as tmp:
        staged=Path(tmp)/"bundle"
        shutil.copytree(source,staged,ignore=shutil.ignore_patterns(".cache"))
        for name in WIDTHS:
            data=_convert(source/"litert"/(name+".tflite"),staged/"litert"/(name+".tflite"),name)
            tables.update({name+"_"+k:v for k,v in data.items()})
        manifest["controls"]["graph_input_contract"]=CONTRACT
        for component,spec in manifest["components"].items():
            if component=="duration_predictor" or (component=="vector_estimator" or component.startswith("vector_estimator_")):
                spec["inputs"].extend(REFERENCE_INPUTS)
            elif (component=="vocoder" or component.startswith("vocoder_")):
                spec["inputs"].append("preview_speaker")
        (staged/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
        np.savez(staged/"preview_tables.npz",**tables)
        if output.exists():raise FileExistsError(output)
        staged.rename(output)
    return tables


def payload(tables,blend,language):
    check_blend(blend)
    ai,bi=VOICES.index(blend.a),VOICES.index(blend.b)
    li=LANGUAGES.index(language)
    a,b=ai*len(LANGUAGES)+li,bi*len(LANGUAGES)+li
    chunks=[]
    for name in WIDTHS:
        if name!="vocoder":
            for i in range(9,14):
                t=tables[f"{name}_{i}"]
                w=conditioning_weight(blend,"identity" if i==9 else "prosody")
                chunks.append(_lerp(t[a],t[b],w).reshape(-1))
        t=tables[name+"_speaker"];s=tables[name+"_scale"]
        w=conditioning_weight(blend,"vocoder" if name=="vocoder" else "identity")
        row,scale=_row_quantized(t[ai],t[bi],s[ai],s[bi],w)
        chunks.append(row.astype(np.float32)*scale)
    result=np.concatenate(chunks).astype(np.float32,copy=False)
    _require(result.shape==(2562,) and np.isfinite(result).all(),"Invalid conditioning payload")
    return result


class DynamicPreview:
    """Private preview runtime; call sequentially, close before deleting its bundle."""
    def __init__(self,source,library,output,*,threads=2):
        from .native import NativeScyllasBandRuntime
        self.source=Path(source).resolve(strict=True)
        self.library=Path(library).resolve(strict=True)
        self.voices=source_voices(self.source)
        self.tables=build_preview_bundle(self.source,output)
        self.runtime=NativeScyllasBandRuntime.from_bundle(output,library=library,threads=threads)

    def render(self,blend,request,*,alignment=False):
        check_blend(blend)
        language=self.runtime.resolve_language_for_voice(blend.a,request.language)
        _require(request.voice_id==blend.a and language in common_languages(self.voices,blend.a,blend.b),
                 "Preview request must use parent A and a shared locale")
        result=self.runtime.synthesize_conditioned(request,payload(self.tables,blend,language),alignment=alignment)
        result.metadata["preview_blend"]=blend_record(blend)
        return result

    def close(self):
        self.runtime.close()

    def __enter__(self):return self
    def __exit__(self,*_):self.close()
