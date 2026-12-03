"""Modal editors for convex multi-parent designs and seeded discovery."""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk

from .voice_blend import AXES, Mixture, parent_weights
from .voice_studio import DesignBook, discover_voices, mixture_languages


class MixtureEditor:
    def __init__(self, root, voices, initial=None, language="en_us"):
        self.voices=voices
        self.result=None
        self.window=tk.Toplevel(root)
        self.window.title("Multi-parent voice")
        self.window.transient(root)
        frame=ttk.Frame(self.window,padding=14)
        frame.pack(fill="both",expand=True)
        self.name=tk.StringVar(value=initial.name if initial else "trio")
        self.count=tk.IntVar(value=len(initial.parents) if initial else 3)
        self.independent=tk.BooleanVar(value=bool(initial and any(getattr(initial,a) is not None for a in AXES)))
        self.error=tk.StringVar()
        self.language=tk.StringVar(value=language)
        self.parents=[tk.StringVar(value=v) for v in ("scylla","gwen","poppy","felix")]
        self.values={a:[tk.StringVar(value="1") for _ in range(4)] for a in ("linked",*AXES)}
        if initial:
            for i,v in enumerate(initial.parents):
                self.parents[i].set(v)
                self.values["linked"][i].set(repr(initial.weights[i]))
                for axis in AXES:
                    self.values[axis][i].set(repr(parent_weights(initial,axis)[i]))
        ttk.Label(frame,text="Voice ID").grid(row=0,column=0,sticky="w")
        ttk.Entry(frame,textvariable=self.name).grid(row=0,column=1,columnspan=4,sticky="ew")
        ttk.Label(frame,text="Parents").grid(row=1,column=0,sticky="w")
        ttk.Combobox(frame,textvariable=self.count,values=(2,3,4),state="readonly",width=5).grid(row=1,column=1,sticky="w")
        ttk.Checkbutton(frame,text="Independent conditioning",variable=self.independent,command=self.refresh).grid(row=1,column=2,columnspan=3,sticky="w")
        for col,label in enumerate(("Parent","Linked","Identity","Prosody","Vocoder")):
            ttk.Label(frame,text=label).grid(row=2,column=col,padx=4,pady=(12,4))
        self.rows=[]
        for i in range(4):
            widgets=[ttk.Combobox(frame,textvariable=self.parents[i],values=sorted(voices),state="readonly",width=14)]
            widgets.extend(ttk.Entry(frame,textvariable=self.values[a][i],width=10) for a in ("linked",*AXES))
            for col,widget in enumerate(widgets):
                widget.grid(row=i+3,column=col,padx=3,pady=4)
            self.rows.append(widgets)
        ttk.Label(frame,text="Enter relative nonnegative weights. Each group is normalized to 100%. Zero is allowed; all-zero groups are rejected.",wraplength=510).grid(row=7,column=0,columnspan=5,sticky="w",pady=8)
        ttk.Label(frame,text="Audition locale").grid(row=8,column=0,sticky="w")
        self.locale=ttk.Combobox(frame,textvariable=self.language,state="readonly")
        self.locale.grid(row=8,column=1,columnspan=4,sticky="ew")
        ttk.Label(frame,textvariable=self.error,wraplength=510).grid(row=9,column=0,columnspan=5,sticky="w")
        ttk.Button(frame,text="Audition",command=lambda:self.accept("audition")).grid(row=10,column=1,pady=8)
        ttk.Button(frame,text="Add / update collection",command=lambda:self.accept("save")).grid(row=10,column=2,columnspan=3,pady=8)
        self.count.trace_add("write",lambda *_:self.refresh())
        for p in self.parents:p.trace_add("write",lambda *_:self.refresh())
        self.refresh()

    def refresh(self):
        for i,widgets in enumerate(self.rows):
            for j,w in enumerate(widgets):
                enabled=i<self.count.get() and (j<2 or self.independent.get())
                if j==0:w.configure(state="readonly" if enabled else "disabled")
                else:w.state(["!disabled" if enabled else "disabled"])
        parents=[p.get() for p in self.parents[:self.count.get()]]
        common=[l for l in self.voices[parents[0]]["languages"] if all(l in self.voices[p]["languages"] for p in parents)] if len(set(parents))==len(parents) and all(p in self.voices for p in parents) else []
        self.locale.configure(values=common)
        if self.language.get() not in common:self.language.set(common[0] if common else "")


    def design(self):
        n=self.count.get()
        def weights(axis):
            values=tuple(float(v.get()) for v in self.values[axis][:n])
            total=math.fsum(values)
            if not all(math.isfinite(w) and w>=0 for w in values) or not math.isfinite(total) or total<=0:
                raise ValueError("Weights must be finite, nonnegative and not all zero")
            # Preserve already-normalized recipes on edit.
            return values if math.isclose(total,1,abs_tol=1e-12,rel_tol=0) else tuple(w/total for w in values)
        b=Mixture(self.name.get().strip(),tuple(p.get() for p in self.parents[:n]),weights("linked"),
                  **({a:weights(a) for a in AXES} if self.independent.get() else {}))
        DesignBook([b])
        if not mixture_languages(self.voices,b):raise ValueError("Parents share no locale")
        return b

    def accept(self,action):
        try:self.result=(action,self.design(),self.language.get())
        except (ValueError,OverflowError,tk.TclError) as exc:self.error.set(str(exc));return
        self.window.destroy()

    def show(self):
        self.window.grab_set()
        self.window.wait_window()
        return self.result


class DiscoveryEditor:
    def __init__(self,root,voices,language,profile=None):
        self.voices=voices
        self.result=None
        self.window=tk.Toplevel(root);self.window.title("Discover voices");self.window.transient(root)
        frame=ttk.Frame(self.window,padding=16);frame.pack(fill="both",expand=True)
        self.language=tk.StringVar(value=language)
        self.count=tk.StringVar(value="6")
        self.parents=tk.StringVar(value="3")
        self.seed=tk.StringVar(value="5")
        self.mode=tk.StringVar(value="Exploratory")
        self.profile=profile
        self.guided=tk.BooleanVar(value=False)
        self.error=tk.StringVar()
        fields=[("Language",ttk.Combobox(frame,textvariable=self.language,values=sorted({l for v in voices.values() for l in v["languages"]}),state="readonly")),
                ("Candidates",ttk.Spinbox(frame,textvariable=self.count,from_=1,to=12)),
                ("Parents per voice",ttk.Combobox(frame,textvariable=self.parents,values=(2,3,4),state="readonly")),
                ("Discovery seed",ttk.Entry(frame,textvariable=self.seed)),
                ("Style",ttk.Combobox(frame,textvariable=self.mode,values=("Familiar","Exploratory","Balanced"),state="readonly"))]
        for i,(label,widget) in enumerate(fields):
            ttk.Label(frame,text=label).grid(row=i,column=0,sticky="w",padx=(0,10),pady=5)
            widget.grid(row=i,column=1,sticky="ew",pady=5)
        ttk.Label(frame,text="Sample convex mixtures, then listen and save your favorites. The seed reproduces the same candidate recipes.",wraplength=350).grid(row=5,column=0,columnspan=2,pady=10)
        ttk.Label(frame,textvariable=self.error,wraplength=350).grid(row=6,column=0,columnspan=2)
        ttk.Checkbutton(frame,text="Use profile likes / rejects",variable=self.guided,
                        state="normal" if profile and profile.entries else "disabled").grid(row=7,column=0,columnspan=2,sticky="w")
        ttk.Button(frame,text="Generate auditions",command=self.accept).grid(row=8,column=0,columnspan=2,sticky="ew")

    def accept(self):
        try:
            locale=self.language.get()
            opts=dict(count=int(self.count.get()),parent_count=int(self.parents.get()),seed=int(self.seed.get()),alpha={"Familiar":.25,"Exploratory":1,"Balanced":4}[self.mode.get()])
            if self.guided.get() and self.profile is not None:
                from .voice_preferences import guided_discovery
                rows=guided_discovery(self.voices,locale,self.profile,**opts)
            else:
                rows=discover_voices(self.voices,locale,**opts)
            self.result=(locale,rows)
        except (ValueError,tk.TclError) as exc:self.error.set(str(exc));return
        self.window.destroy()

    def show(self):
        self.window.grab_set()
        self.window.wait_window()
        return self.result


class VariationEditor:
    def __init__(self,root,voices,blend,language):
        self.blend=blend
        self.result=None
        self.window=tk.Toplevel(root);self.window.title("Explore variations");self.window.transient(root)
        frame=ttk.Frame(self.window,padding=16);frame.pack(fill="both",expand=True)
        common=mixture_languages(voices,blend)
        self.language=tk.StringVar(value=language if language in common else common[0])
        self.count=tk.StringVar(value="6")
        self.seed=tk.StringVar(value="5")
        self.radius=tk.DoubleVar(value=20)
        self.label=tk.StringVar(value="20%")
        self.error=tk.StringVar()
        ttk.Label(frame,text=f"Starting design: {blend.name}").grid(row=0,column=0,columnspan=2,sticky="w")
        fields=[("Language",ttk.Combobox(frame,textvariable=self.language,values=common,state="readonly")),
                ("Candidates",ttk.Spinbox(frame,textvariable=self.count,from_=1,to=12)),
                ("Variation seed",ttk.Entry(frame,textvariable=self.seed)),
                ("Neighborhood",ttk.Scale(frame,from_=0,to=100,variable=self.radius,command=lambda v:self.label.set(f"{float(v):.0f}%")))]
        for i,(label,widget) in enumerate(fields,1):
            ttk.Label(frame,text=label).grid(row=i,column=0,sticky="w",padx=(0,10),pady=5)
            widget.grid(row=i,column=1,sticky="ew",pady=5)
        ttk.Label(frame,textvariable=self.label).grid(row=5,column=1,sticky="e")
        ttk.Label(frame,text="Keep the same parents. Mix the saved weights toward seeded random targets; each independent group varies separately. Listen before saving.",wraplength=350).grid(row=6,column=0,columnspan=2,pady=10)
        ttk.Label(frame,textvariable=self.error,wraplength=350).grid(row=7,column=0,columnspan=2)
        ttk.Button(frame,text="Generate variations",command=self.accept).grid(row=8,column=0,columnspan=2,sticky="ew")

    def accept(self):
        from .voice_explorer import variations
        try:
            rows=variations(self.blend,count=int(self.count.get()),seed=int(self.seed.get()),radius=self.radius.get()/100)
            self.result=(self.language.get(),rows)
        except (ValueError,tk.TclError) as exc:self.error.set(str(exc));return
        self.window.destroy()

    def show(self):
        self.window.grab_set()
        self.window.wait_window()
        return self.result
