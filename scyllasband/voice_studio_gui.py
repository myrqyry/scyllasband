"""Small offline desktop front end; no local HTTP server needed."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import json
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import webbrowser

from .voice_blend import Blend, Mixture, AXES, build_bundle, conditioning_weight
from .voice_studio import DesignBook, PreviewSpec, audition, common_languages, source_voices, sweep, describe_blend, render_preview_clip, mixture_languages
from .studio_preview import ClipCache, LatestPreview, LocalPlayback
from .voice_preferences import PreferenceProfile
from .voice_style import VoiceStyle, STYLE_PRESETS


class Studio:
    def __init__(self, root, bundle, library, threads=2):
        self.root=root
        self.bundle=Path(bundle).resolve(strict=True)
        self.library=Path(library).resolve(strict=True)
        self.threads=threads
        self.voices=source_voices(self.bundle)
        self.book=DesignBook()
        self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix="voice-studio")
        self.session=tempfile.TemporaryDirectory(prefix="scylla-studio-")
        self.serial=0
        self.future=None
        self.last_gallery=None
        self.last_designs={}
        self.last_metrics={}
        self.preferences=PreferenceProfile()
        self.preferences_dirty=False
        self.last_locale=None
        self.style=VoiceStyle()
        self.last_style=VoiceStyle()
        self.preview=None
        self.preview_root=None
        self.dirty=False
        self.clip_cache=ClipCache()
        self.latest=LatestPreview()
        self.debounce=None
        self.player=LocalPlayback()
        self.play_poll=None
        self.live=tk.BooleanVar(value=False)
        self.audio_status=tk.StringVar(value="Playback ready" if self.player.command else "No local player; use gallery")
        root.title("Scylla Voice Studio")
        root.minsize(820,700)
        root.configure(background="#1b1f27")
        style=ttk.Style(root)
        style.theme_use("clam")
        style.configure(".",background="#1b1f27",foreground="#e5e9f2",fieldbackground="#292f3b",
                        bordercolor="#424c5e",lightcolor="#424c5e",darkcolor="#242a35")
        style.configure("TButton",padding=(9,6),background="#303a4a",foreground="#e5e9f2")
        style.map("TButton",background=[("disabled","#252a33"),("active","#45556c")],
                  foreground=[("disabled","#858e9c")])
        style.map("TCombobox",fieldbackground=[("readonly","#292f3b")],
                  foreground=[("readonly","#e5e9f2")])
        style.configure("TLabelframe",padding=8)
        style.configure("Horizontal.TScale",background="#1b1f27",troughcolor="#313947")
        root.protocol("WM_DELETE_WINDOW",self.close)
        frame=ttk.Frame(root,padding=18);frame.pack(fill="both",expand=True)
        frame.columnconfigure(0,weight=3);frame.columnconfigure(1,weight=2)
        frame.rowconfigure(1,weight=1)
        ttk.Label(frame,text="Scylla Voice Studio",font=("Sans",19,"bold")).grid(row=0,column=0,columnspan=2,sticky="w",pady=(0,16))
        editor=ttk.LabelFrame(frame,text="Design a voice",padding=12);editor.grid(row=1,column=0,sticky="nsew",padx=(0,8))
        editor.columnconfigure(1,weight=1)
        self.name=tk.StringVar(value="silk")
        self.a=tk.StringVar(value="scylla")
        self.b=tk.StringVar(value="gwen")
        self.language=tk.StringVar(value="en_us")
        self.weight=tk.DoubleVar(value=50)
        self.ratio=tk.StringVar()
        self.independent=tk.BooleanVar(value=False)
        self.axis_vars={axis:tk.DoubleVar(value=50) for axis in AXES}
        self.axis_labels={axis:tk.StringVar(value="50% B") for axis in AXES}
        self.sweep_axis=tk.StringVar(value="linked")
        self.steps=tk.StringVar(value="4")
        self.seed=tk.StringVar(value="5")
        self.speed=tk.StringVar(value="1")
        self.status=tk.StringVar(value="Choose two trained voices, then generate a comparison.")
        def field(row,label,widget):
            ttk.Label(editor,text=label).grid(row=row,column=0,sticky="w",pady=5,padx=(0,10))
            widget.grid(row=row,column=1,sticky="ew",pady=5)
        field(0,"Voice ID",ttk.Entry(editor,textvariable=self.name))
        combo_a=ttk.Combobox(editor,textvariable=self.a,values=sorted(self.voices),state="readonly")
        combo_b=ttk.Combobox(editor,textvariable=self.b,values=sorted(self.voices),state="readonly")
        field(1,"Parent A",combo_a);field(2,"Parent B",combo_b)
        self.master_slider=ttk.Scale(editor,from_=0,to=100,variable=self.weight,command=lambda _:self.slider_changed())
        field(3,"Linked blend",self.master_slider)
        ttk.Label(editor,textvariable=self.ratio).grid(row=4,column=0,columnspan=2,sticky="w")
        split=ttk.LabelFrame(editor,text="Conditioning",padding=7)
        split.grid(row=5,column=0,columnspan=2,sticky="ew",pady=(6,3))
        split.columnconfigure(1,weight=1)
        ttk.Checkbutton(split,text="Independent ratios",variable=self.independent,command=self.update_ratio).grid(row=0,column=0,columnspan=3,sticky="w")
        self.axis_sliders={}
        for row,axis in enumerate(AXES,1):
            ttk.Label(split,text={"identity":"Identity","prosody":"Prosody","vocoder":"Vocoder"}[axis]).grid(row=row,column=0,sticky="w",padx=(0,8))
            slider=ttk.Scale(split,from_=0,to=100,variable=self.axis_vars[axis],command=lambda _,a=axis:self.slider_changed(a))
            slider.grid(row=row,column=1,sticky="ew",pady=3)
            ttk.Label(split,textvariable=self.axis_labels[axis],width=8).grid(row=row,column=2,sticky="e")
            self.axis_sliders[axis]=slider
        self.sweep_choice=ttk.Combobox(split,textvariable=self.sweep_axis,values=("linked",*AXES),state="readonly",width=12)
        ttk.Label(split,text="Sweep axis").grid(row=4,column=0,sticky="w")
        self.sweep_choice.grid(row=4,column=1,columnspan=2,sticky="ew",pady=3)
        self.locale=ttk.Combobox(editor,textvariable=self.language,state="readonly")
        field(6,"Language",self.locale)
        field(7,"Seed",ttk.Entry(editor,textvariable=self.seed))
        field(8,"Heun steps",ttk.Spinbox(editor,from_=1,to=16,textvariable=self.steps))
        speed_row=ttk.Frame(editor)
        speed_row.columnconfigure(0,weight=1)
        ttk.Entry(speed_row,textvariable=self.speed,width=7).grid(row=0,column=0,sticky="ew",padx=(0,6))
        self.style_label=tk.StringVar(value="Expression: Neutral")
        self.style_button=ttk.Button(speed_row,textvariable=self.style_label,command=self.open_style)
        self.style_button.grid(row=0,column=1,sticky="ew")
        field(9,"Speed",speed_row)
        ttk.Label(editor,text="Audition text").grid(row=10,column=0,columnspan=2,sticky="w",pady=(8,3))
        self.text=tk.Text(editor,height=4,wrap="word",font=("Sans",11),background="#292f3b",foreground="#e5e9f2",insertbackground="#e5e9f2",relief="flat",padx=8,pady=8)
        self.text.insert("1.0","Hello there. I have something wonderful to tell you.")
        self.text.grid(row=11,column=0,columnspan=2,sticky="nsew")
        editor.rowconfigure(11,weight=1)
        self.actions=[self.style_button]
        def button(parent,label,fn,**grid):
            b=ttk.Button(parent,text=label,command=fn);b.grid(**grid);self.actions.append(b);return b
        button(editor,"Compare A / Blend / B",lambda:self.generate(False),row=12,column=0,columnspan=2,sticky="ew",pady=(10,3))
        button(editor,"Generate 5-point sweep",lambda:self.generate(True),row=13,column=0,columnspan=2,sticky="ew",pady=3)
        button(editor,"Add design to collection",self.add_design,row=14,column=0,columnspan=2,sticky="ew",pady=3)
        button(editor,"Multi-parent voice…",self.open_mixture,row=15,column=0,sticky="ew",pady=3)
        button(editor,"Discover voices…",self.open_discovery,row=15,column=1,sticky="ew",pady=3)
        book=ttk.LabelFrame(frame,text="Voice collection",padding=12);book.grid(row=1,column=1,sticky="nsew",padx=(8,0))
        book.columnconfigure(0,weight=1);book.rowconfigure(0,weight=1)
        self.listbox=tk.Listbox(book,exportselection=False,height=11,font=("Sans",11),background="#292f3b",foreground="#e5e9f2",selectbackground="#45556c",selectforeground="#ffffff",relief="flat",highlightthickness=0)
        self.listbox.grid(row=0,column=0,sticky="nsew")
        scrollbar=ttk.Scrollbar(book,command=self.listbox.yview);scrollbar.grid(row=0,column=1,sticky="ns")
        self.listbox.configure(yscrollcommand=scrollbar.set)
        self.listbox.bind("<Double-Button-1>",lambda _:self.edit_selected())
        for i,(label,fn) in enumerate([
                ("Edit selected",self.edit_selected),("Remove selected",self.remove_selected),
                ("Open recipe",self.open_book),("Save recipe as…",self.save_book),
                ("Export new model bundle…",self.export_dialog)],1):
            button(book,label,fn,row=i,column=0,columnspan=2,sticky="ew",pady=3)
        self.open_gallery=button(book,"Open latest audition",self.browse_gallery,row=6,column=0,columnspan=2,sticky="ew",pady=(10,3))
        self.open_gallery.state(["disabled"])
        button(book,"Save latest audition…",self.save_gallery,row=7,column=0,columnspan=2,sticky="ew",pady=3)
        playback=ttk.LabelFrame(book,text="Audition playback",padding=8)
        playback.grid(row=8,column=0,columnspan=2,sticky="ew",pady=(8,0))
        playback.columnconfigure(0,weight=1)
        playback.columnconfigure(1,weight=1)
        ttk.Checkbutton(playback,text="Preview after slider changes",variable=self.live,
                        command=self.live_changed).grid(row=0,column=0,columnspan=2,sticky="w")
        self.quick_button=ttk.Button(playback,text="Play current blend",command=self.request_quick)
        self.quick_button.grid(row=1,column=0,columnspan=2,sticky="ew",pady=3)
        ttk.Button(playback,text="Stop",command=self.stop_playback).grid(row=2,column=0,columnspan=2,sticky="ew",pady=3)
        self.clip_choice=tk.StringVar()
        self.clip_combo=ttk.Combobox(playback,textvariable=self.clip_choice,state="readonly",width=18)
        self.clip_combo.grid(row=3,column=0,sticky="ew",padx=(0,3))
        self.play_gallery=ttk.Button(playback,text="Play clip",command=self.play_selected,state="disabled")
        self.play_gallery.grid(row=3,column=1,sticky="ew")
        self.save_candidate=button(playback,"Add selected design",self.add_audition_design,row=5,column=0,columnspan=2,sticky="ew",pady=3)
        ttk.Label(playback,textvariable=self.audio_status,wraplength=230).grid(row=4,column=0,columnspan=2,sticky="ew",pady=4)
        self.metric_status=tk.StringVar(value="Acoustic estimates appear after audition.")
        ttk.Label(book,textvariable=self.metric_status,wraplength=250).grid(row=9,column=0,columnspan=2,sticky="ew",pady=4)
        button(book,"Explore selected favorite…",self.open_variations,row=10,column=0,columnspan=2,sticky="ew",pady=3)
        button(book,"Voice preferences…",self.open_preferences,row=11,column=0,columnspan=2,sticky="ew",pady=3)
        self.clip_choice.trace_add("write",lambda *_:self.update_clip_metrics())
        # Invalidate playback when its inputs change; never autoplay
        # text edits or settings edits. Slider changes are opt-in.
        for variable in (self.name,self.a,self.b,self.language,self.seed,self.steps,self.speed,self.independent):
            variable.trace_add("write",lambda *_:self.invalidate_quick())
        self.text.bind("<<Modified>>",self.text_modified)
        self.text.edit_modified(False)
        ttk.Label(frame,textvariable=self.status,wraplength=690).grid(row=2,column=0,columnspan=2,sticky="ew",pady=(12,0))
        combo_a.bind("<<ComboboxSelected>>",lambda _:self.update_parents())
        combo_b.bind("<<ComboboxSelected>>",lambda _:self.update_parents())
        self.update_parents()

    def update_ratio(self):
        v=self.weight.get()
        self.ratio.set(f"{self.a.get()} {100-v:.0f}%  ·  {self.b.get()} {v:.0f}%")
        if not hasattr(self,"axis_sliders"):
            return
        independent=self.independent.get()
        self.master_slider.state(["disabled" if independent else "!disabled"])
        if independent:
            self.ratio.set("Independent conditioning · each ratio is parent B's weight")
        for axis in AXES:
            if not independent:
                self.axis_vars[axis].set(v)
            self.axis_labels[axis].set(f"{self.axis_vars[axis].get():.0f}% B")
            self.axis_sliders[axis].state(["!disabled" if independent else "disabled"])
        self.sweep_choice.configure(values=("linked",*AXES) if independent else ("linked",))
        if not independent:self.sweep_axis.set("linked")

    def update_parents(self):
        self.update_ratio()
        try:
            common=common_languages(self.voices,self.a.get(),self.b.get())
        except ValueError:
            common=[]
        self.locale.configure(values=common)
        if self.language.get() not in common:
            self.language.set(common[0] if common else "")

    def design(self):
        overrides={axis:round(self.axis_vars[axis].get(),2)/100 for axis in AXES} if self.independent.get() else {}
        result=Blend(self.name.get().strip(),self.a.get(),self.b.get(),round(self.weight.get(),2)/100,**overrides)
        DesignBook([result])
        common_languages(self.voices,result.a,result.b)
        return result

    def set_style(self,style):
        if not isinstance(style,VoiceStyle):raise ValueError("Invalid style")
        self.invalidate_quick()
        self.style=style
        name=next((k for k,v in STYLE_PRESETS.items() if v==style),"Custom")
        self.style_label.set("Expression: "+name)

    def open_style(self):
        from .style_gui import StyleEditor
        self.invalidate_quick()
        result=StyleEditor(self.root,self.style).show()
        if result is not None:self.set_style(result)

    def preview_spec(self):
        spec=PreviewSpec(self.text.get("1.0","end-1c"),self.language.get(),int(self.seed.get()),int(self.steps.get()),float(self.speed.get()),self.style)
        spec.validate(common_languages(self.voices,self.a.get(),self.b.get()))
        return spec

    def refresh(self):
        self.listbox.delete(0,"end")
        for b in self.book.blends:
            self.listbox.insert("end",f"{b.name} · {describe_blend(b)}")

    def add_design(self):
        try:
            self.store_design(self.design())
        except ValueError as exc: self.status.set(str(exc))

    def store_design(self,b):
        try:
            old=[x for x in self.book.blends if x.name==b.name]
            if old and not messagebox.askyesno("Replace design?",f"Replace {b.name} in this collection?",parent=self.root):
                return
            self.book=DesignBook([x for x in self.book.blends if x.name!=b.name]+[b])
            self.dirty=True;self.refresh();self.status.set(f"Added {b.name}. Save the recipe to keep your collection.")
        except ValueError as exc: self.status.set(str(exc))

    def edit_selected(self):
        if self.future is not None: return
        selected=self.listbox.curselection()
        if not selected: return
        b=self.book.blends[selected[0]]
        if isinstance(b,Mixture):
            self.open_mixture(b);return
        self.name.set(b.name);self.a.set(b.a);self.b.set(b.b);self.weight.set(b.weight*100)
        self.independent.set(any(getattr(b,axis) is not None for axis in AXES))
        for axis in AXES:self.axis_vars[axis].set(conditioning_weight(b,axis)*100)
        self.update_parents()

    def remove_selected(self):
        selected=self.listbox.curselection()
        if not selected: return
        self.book=DesignBook(x for i,x in enumerate(self.book.blends) if i!=selected[0])
        self.dirty=True;self.refresh()

    def open_book(self):
        path=filedialog.askopenfilename(parent=self.root,filetypes=[("Voice recipe","*.json")])
        if not path:return
        try:
            book=DesignBook.load(path)
            if self.dirty and not messagebox.askyesno("Replace collection?","Discard the unsaved collection?",parent=self.root):return
            self.book=book;self.dirty=False;self.refresh();self.status.set(f"Loaded {len(book.blends)} designs.")
        except (OSError,ValueError) as exc:self.status.set(str(exc))

    def save_book(self):
        path=filedialog.asksaveasfilename(parent=self.root,defaultextension=".json",filetypes=[("Voice recipe","*.json")])
        if not path:return
        try:
            self.book.save(path);self.dirty=False;self.status.set(f"Saved {path}")
        except (OSError,ValueError) as exc:self.status.set(str(exc))

    def start(self,label,fn,on_success,*,quick=False):
        if self.future is not None:return
        if not quick:
            self.invalidate_quick()
        self.quick_button.state(["disabled"])
        self.play_gallery.state(["disabled"])
        for action in self.actions:action.state(["disabled"])
        self.status.set(label)
        self.future=self.executor.submit(fn)
        def poll():
            if not self.future.done():
                self.root.after(100,poll);return
            task=self.future;self.future=None
            try:on_success(task.result())
            except Exception as exc:self.status.set(f"Operation failed: {exc}")
            finally:
                for action in self.actions:action.state(["!disabled"])
                if self.last_gallery is None:self.open_gallery.state(["disabled"])
                self.quick_button.state(["!disabled"])
                if self.last_gallery is not None:self.play_gallery.state(["!disabled"])
                self.pump_quick()
        self.root.after(50,poll)

    def text_modified(self,_event=None):
        if self.text.edit_modified():
            self.invalidate_quick()
            self.text.edit_modified(False)

    def invalidate_quick(self):
        self.latest.invalidate()
        if self.debounce is not None:
            self.root.after_cancel(self.debounce);self.debounce=None
        was_playing=self.player.process is not None
        self.player.stop()
        if self.play_poll is not None:
            self.root.after_cancel(self.play_poll);self.play_poll=None
        if was_playing:self.audio_status.set("Stopped")

    def live_changed(self):
        if not self.live.get():self.invalidate_quick()

    def slider_changed(self,axis=None):
        if axis is None:self.update_ratio()
        else:self.axis_labels[axis].set(f"{self.axis_vars[axis].get():.0f}% B")
        self.invalidate_quick()
        if self.live.get():
            self.debounce=self.root.after(300,self.request_quick)

    def request_quick(self):
        if self.debounce is not None:
            self.root.after_cancel(self.debounce);self.debounce=None
        try:
            design=self.design();spec=self.preview_spec()
        except (ValueError,tk.TclError) as exc:
            self.audio_status.set(str(exc));return
        self.player.stop()
        self.latest.offer((design,spec))
        self.pump_quick()

    def pump_quick(self):
        if self.future is not None:return
        job=self.latest.take()
        if job is None:return
        serial,(design,spec)=job
        target=Path(self.session.name)/"quick.wav"
        def work():
            self._ensure_preview()
            return render_preview_clip(self.preview,design,spec,target,cache=self.clip_cache)
        def done(generated):
            if self.latest.finish(serial):
                self.status.set("Current blend ready" if generated else "Current blend reused from cache")
                self.play_path(target)
        def run():
            try:return work()
            except Exception as exc:return exc
        def complete(value):
            if isinstance(value,Exception):
                if self.latest.finish(serial):self.audio_status.set(f"Preview failed: {value}")
            else:done(value)
        self.start("Rendering current blend…",run,complete,quick=True)

    def play_path(self,path):
        if self.play_poll is not None:
            self.root.after_cancel(self.play_poll);self.play_poll=None
        try:
            self.player.play(path)
            self.audio_status.set("Playing "+Path(path).stem)
        except (OSError,RuntimeError) as exc:
            self.audio_status.set(str(exc));return
        def poll():
            self.play_poll=None
            if self.player.process is None:return
            code=self.player.poll()
            if code is None:self.play_poll=self.root.after(75,poll)
            else:self.audio_status.set("Playback finished" if code==0 else f"Local player failed ({code}); use gallery")
        self.play_poll=self.root.after(75,poll)

    def stop_playback(self):
        active=self.latest.active is not None
        self.invalidate_quick()
        if active:self.status.set("Preview stopped; active render will finish silently")
        self.audio_status.set("Stopped")

    def play_selected(self):
        self.invalidate_quick()
        if self.last_gallery is not None and self.clip_choice.get() in self.clip_combo["values"]:
            self.play_path(self.last_gallery/(self.clip_choice.get()+".wav"))

    def _ensure_preview(self):
        # This method runs on the single Studio worker. Reuse its native
        # sessions across auditions; close before deleting preview files.
        if self.preview is None:
            from .dynamic_conditioning import DynamicPreview
            owner=tempfile.TemporaryDirectory(prefix="preview-",dir=self.session.name)
            try:
                self.preview=DynamicPreview(self.bundle,self.library,Path(owner.name)/"model",threads=self.threads)
            except BaseException:
                owner.cleanup()
                raise
            self.preview_root=owner
    def _preview_audition(self,target,blends,spec,contrast=False):
        self._ensure_preview()
        return audition(self.bundle,self.library,target,blends,spec,threads=self.threads,preview=self.preview,cache=self.clip_cache,contrast=contrast)

    def update_clip_metrics(self):
        m=self.last_metrics.get(self.clip_choice.get())
        if not m:
            self.metric_status.set("Acoustic estimates appear after audition.");return
        pitch=f'{m["pitch_hz"]:.0f} Hz' if m["pitch_hz"] is not None else "unavailable"
        centroid=f'{m["centroid_hz"]:.0f} Hz' if m["centroid_hz"] is not None else "unavailable"
        self.metric_status.set(f'Pitch ~{pitch} · centroid {centroid}\n{m["duration_s"]:.2f} s · voiced {m["voiced_fraction"]:.0%}\nDescriptive, not a quality score')

    def rate_selected(self,value):
        design=self.last_designs.get(self.clip_choice.get())
        if design is None or self.last_locale is None:
            raise ValueError("Select a custom audition candidate first")
        if self.last_style!=VoiceStyle():raise ValueError("Rate a Neutral audition to isolate speaker conditioning")
        self.preferences.rate(design,self.last_locale,value)
        self.preferences_dirty=True

    def save_preferences(self,path):
        self.preferences.save(path)
        self.preferences_dirty=False

    def load_preferences(self,path):
        self.preferences=PreferenceProfile.load(path)
        self.preferences_dirty=False

    def open_preferences(self):
        self.invalidate_quick()
        from .preference_gui import PreferenceEditor
        PreferenceEditor(self).show()

    def open_variations(self):
        from .mixture_gui import VariationEditor
        selected=self.listbox.curselection()
        b=self.book.blends[selected[0]] if selected else self.last_designs.get(self.clip_choice.get())
        if b is None:
            self.status.set("Select a saved favorite or audition candidate first.");return
        if not mixture_languages(self.voices,b):
            self.status.set("The selected design has no shared locale.");return
        self.invalidate_quick()
        result=VariationEditor(self.root,self.voices,b,self.language.get()).show()
        if result is None:return
        locale,rows=result
        try:self.generate_designs(rows,self.spec_for_locale(locale),contrast=True)
        except (ValueError,tk.TclError) as exc:self.status.set(str(exc))

    def add_audition_design(self):
        b=self.last_designs.get(self.clip_choice.get())
        if b is None:self.status.set("Select a custom design, not a trained parent.");return
        self.store_design(b)

    def spec_for_locale(self,locale):
        return PreviewSpec(self.text.get("1.0","end-1c"),locale,int(self.seed.get()),int(self.steps.get()),float(self.speed.get()),self.style)

    def open_mixture(self,initial=None):
        from .mixture_gui import MixtureEditor
        self.invalidate_quick()
        result=MixtureEditor(self.root,self.voices,initial,self.language.get()).show()
        if result is None:return
        action,b,locale=result
        if action=="save":self.store_design(b);return
        try:self.generate_designs([b],self.spec_for_locale(locale))
        except (ValueError,tk.TclError) as exc:self.status.set(str(exc))

    def open_discovery(self):
        from .mixture_gui import DiscoveryEditor
        self.invalidate_quick()
        result=DiscoveryEditor(self.root,self.voices,self.language.get(),self.preferences).show()
        if result is None:return
        locale,rows=result
        try:self.generate_designs(rows,self.spec_for_locale(locale),contrast=True)
        except (ValueError,tk.TclError) as exc:self.status.set(str(exc))

    def generate(self,is_sweep):
        try:
            design=self.design();spec=self.preview_spec()
            blends=sweep(design.name,design.a,design.b,design=design,axis=self.sweep_axis.get()) if is_sweep else [design]
        except (ValueError,tk.TclError) as exc:self.status.set(str(exc));return
        self.generate_designs(blends,spec)

    def generate_designs(self,blends,spec,*,contrast=False):
        if self.future is not None:return
        for blend in DesignBook(blends).blends:
            spec.validate(mixture_languages(self.voices,blend))
        self.serial+=1
        target=Path(self.session.name)/f"audition-{self.serial}"
        def done(path):
            self.last_gallery=path
            self.last_designs={b.name:b for b in blends}
            self.last_locale=spec.language
            self.last_style=spec.style
            report=json.loads((path/"acoustics.json").read_text())
            self.last_metrics=report["clips"]
            self.clip_combo.configure(values=report["clip_order"])
            self.clip_choice.set(report["candidate_order"][0])
            self.update_clip_metrics()
            self.status.set(f"Audition ready: {len(blends)} blend(s), plus the original parents. Select a clip to play or open the gallery.")
        self.start("Generating local speech; the window remains responsive…",
            lambda:self._preview_audition(target,blends,spec,contrast),done)

    def browse_gallery(self):
        if self.last_gallery is not None:webbrowser.open((self.last_gallery/"index.html").as_uri())

    def save_gallery(self):
        if self.last_gallery is None:self.status.set("Generate an audition first.");return
        target=filedialog.asksaveasfilename(parent=self.root,title="New audition directory",initialfile="voice-audition")
        if not target:return
        try:
            import shutil
            shutil.copytree(self.last_gallery,target)
            self.status.set(f"Saved audition: {target}")
        except OSError as exc:self.status.set(str(exc))

    def export(self,target):
        blends=self.book.blends
        if not blends:self.status.set("Add designs to the collection first.");return
        self.start("Building a separate voice bundle…",lambda:build_bundle(self.bundle,Path(target),blends),
            lambda p:self.status.set(f"Exported {14+len(blends)} voices (conditioning only): {p}"))

    def export_dialog(self):
        target=filedialog.asksaveasfilename(parent=self.root,title="New bundle directory",initialfile="litert-voice-design")
        if target:self.export(target)

    def close(self):
        if self.future is not None:
            self.status.set("Finish the current local operation before closing.");return
        if self.dirty and not messagebox.askyesno("Close without saving?","Discard the unsaved voice collection?",parent=self.root):return
        if self.preferences_dirty and not messagebox.askyesno("Close without saving ratings?","Discard unsaved voice feedback?",parent=self.root):return
        self.stop_playback()
        if self.preview is not None:
            self.executor.submit(self.preview.close).result()
            self.preview=None
        self.executor.shutdown(wait=True)
        if self.preview_root is not None:
            self.preview_root.cleanup()
        self.session.cleanup()
        self.root.destroy()


def launch(bundle,library,threads=2):
    root=tk.Tk()
    Studio(root,bundle,library,threads)
    root.mainloop()
