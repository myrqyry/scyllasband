"""Edit native delivery and optional, explicitly separate audio effects."""
import tkinter as tk
from tkinter import ttk, filedialog
from .voice_style import VoiceStyle, STYLE_PRESETS, load_style, save_style, EQ_RANGES
from .delivery import DEFAULT_RANGES
STYLE_RANGES={**DEFAULT_RANGES,**EQ_RANGES}


class StyleEditor:
    def __init__(self,root,style):
        self.result=None
        self.window=tk.Toplevel(root)
        self.window.title("Audition expression")
        self.window.transient(root)
        frame=ttk.Frame(self.window,padding=16)
        frame.pack(fill="both",expand=True)
        self.preset=tk.StringVar(value=next((k for k,v in STYLE_PRESETS.items() if v==style),"Custom"))
        self.error=tk.StringVar()
        ttk.Label(frame,text="Style preset").grid(row=0,column=0,sticky="w")
        choices=ttk.Combobox(frame,textvariable=self.preset,values=tuple(STYLE_PRESETS),state="readonly")
        choices.grid(row=0,column=1,columnspan=2,sticky="ew")
        choices.bind("<<ComboboxSelected>>",lambda _:self.set_style(STYLE_PRESETS[self.preset.get()]))
        self.values={k:tk.DoubleVar(value=getattr(style,k) or 0) for k in STYLE_RANGES}
        self.auto={k:tk.BooleanVar(value=getattr(style,k) is None) for k in DEFAULT_RANGES}
        self.labels={k:tk.StringVar() for k in STYLE_RANGES}
        names={"intensity":"Intensity","pace":"Pace","pitch":"Pitch (semitones)","weight":"Weight EQ (dB)","resonance":"Resonance EQ (dB)","air":"Air EQ (dB)"}
        for i,(key,(lo,hi)) in enumerate(STYLE_RANGES.items()):
            row=i+2+2*(i>=3)
            if i in (0,3):
                ttk.Label(frame,text="Model delivery" if i==0 else "Optional audio effects (local FFmpeg)",font=("Sans",11,"bold")).grid(row=row-1,column=0,columnspan=4,sticky="w",pady=(10,4))
            ttk.Label(frame,text=names[key]).grid(row=row,column=0,sticky="w",padx=(0,8))
            ttk.Scale(frame,from_=lo,to=hi,variable=self.values[key],command=lambda _,k=key:self.changed(k),length=240).grid(row=row,column=1,sticky="ew",pady=5)
            ttk.Label(frame,textvariable=self.labels[key],width=8).grid(row=row,column=2,sticky="e")
            if key in self.auto:
                ttk.Checkbutton(frame,text="Auto",variable=self.auto[key],command=lambda k=key:self.auto_changed(k)).grid(row=row,column=3,sticky="w")
        self.set_style(style)
        ttk.Label(frame,text="Intensity, pace and pitch are model controls. Auto retains voice defaults. EQ is offline only; air EQ is not simulated breathing.",wraplength=470).grid(row=13,column=0,columnspan=3,pady=8,sticky="w")
        ttk.Button(frame,text="Save style…",command=self.save).grid(row=14,column=0,sticky="ew",padx=3)
        ttk.Button(frame,text="Open style…",command=self.load).grid(row=14,column=1,sticky="ew",padx=3)
        ttk.Button(frame,text="Apply",command=self.accept).grid(row=14,column=2,sticky="ew",padx=3)
        ttk.Label(frame,textvariable=self.error,wraplength=470).grid(row=15,column=0,columnspan=3,sticky="w",pady=5)

    def changed(self,key):
        if key in self.auto:self.auto[key].set(False)
        self.auto_changed(key)

    def auto_changed(self,key):
        self.labels[key].set("Auto" if key in self.auto and self.auto[key].get() else f"{self.values[key].get():.2f}")
        self.preset.set("Custom")

    def set_style(self,style):
        for key in STYLE_RANGES:
            value=getattr(style,key)
            self.values[key].set(value or 0)
            if key in self.auto:self.auto[key].set(value is None)
            self.labels[key].set("Auto" if value is None else f"{value:.2f}")
        self.preset.set(next((k for k,v in STYLE_PRESETS.items() if v==style),"Custom"))

    def design(self):
        return VoiceStyle(**{k:None if k in self.auto and self.auto[k].get() else round(v.get(),2) for k,v in self.values.items()})

    def accept(self):
        try:self.result=self.design()
        except (ValueError,tk.TclError) as exc:self.error.set(str(exc));return
        self.window.destroy()

    def save(self):
        path=filedialog.asksaveasfilename(parent=self.window,defaultextension=".json",filetypes=[("Voice style","*.json")])
        if not path:return
        try:save_style(self.design(),path);self.error.set("Style saved")
        except (OSError,ValueError) as exc:self.error.set(str(exc))

    def load(self):
        path=filedialog.askopenfilename(parent=self.window,filetypes=[("Voice style","*.json")])
        if not path:return
        try:self.set_style(load_style(path))
        except (OSError,ValueError) as exc:self.error.set(str(exc))

    def show(self):
        self.window.grab_set()
        self.window.wait_window()
        return self.result
