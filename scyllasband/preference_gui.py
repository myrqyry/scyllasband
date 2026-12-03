"""Explicit, portable feedback controls. No implicit listening telemetry."""
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from .voice_preferences import PreferenceProfile
from .voice_style import VoiceStyle


class PreferenceEditor:
    def __init__(self,studio):
        self.studio=studio
        self.window=tk.Toplevel(studio.root)
        self.window.title("Voice preferences")
        self.window.transient(studio.root)
        frame=ttk.Frame(self.window,padding=16)
        frame.pack(fill="both",expand=True)
        self.info=tk.StringVar()
        self.status=tk.StringVar()
        ttk.Label(frame,textvariable=self.info,wraplength=420).grid(row=0,column=0,columnspan=3,sticky="w",pady=5)
        self.ratings=[]
        for i,(label,value) in enumerate((("Like",1),("Reject",-1),("Clear rating",0))):
            b=ttk.Button(frame,text=label,command=lambda v=value:self.rate(v))
            b.grid(row=1,column=i,sticky="ew",padx=3,pady=5)
            self.ratings.append(b)
        ttk.Label(frame,text="Only explicit ratings are recorded. Save a profile to retain them between sessions; enable guided discovery when desired.",wraplength=420).grid(row=2,column=0,columnspan=3,sticky="w",pady=8)
        for row,(label,fn) in enumerate((("Save profile as…",self.save),("Open profile…",self.load),("New empty profile",self.reset)),3):
            ttk.Button(frame,text=label,command=fn).grid(row=row,column=0,columnspan=3,sticky="ew",pady=3)
        self.listbox=tk.Listbox(frame,height=6,exportselection=False)
        self.listbox.grid(row=6,column=0,columnspan=3,sticky="ew",pady=(8,3))
        ttk.Button(frame,text="Remove selected rating",command=self.remove_selected).grid(row=7,column=0,columnspan=3,sticky="ew",pady=3)
        ttk.Label(frame,textvariable=self.status,wraplength=420).grid(row=8,column=0,columnspan=3,sticky="w",pady=5)
        ttk.Button(frame,text="Close",command=self.window.destroy).grid(row=9,column=0,columnspan=3,sticky="ew")
        self.refresh()

    def refresh(self):
        s=self.studio
        b=s.last_designs.get(s.clip_choice.get())
        rating=s.preferences.rating(b,s.last_locale) if b is not None and s.last_locale else 0
        label={-1:"Rejected",0:"Unrated",1:"Liked"}[rating]
        count=len(s.preferences.entries)
        self.info.set(f"{b.name} · {s.last_locale} · {label}" if b else "Select a custom audition candidate to rate")
        self.info.set(self.info.get()+f"\n{count} recorded ratings"+(" · unsaved" if s.preferences_dirty else ""))
        neutral=s.last_style==VoiceStyle()
        if b and not neutral:self.info.set(self.info.get()+"\nRate a Neutral audition to isolate the voice design.")
        for button in self.ratings:button.state(["!disabled" if b and neutral else "disabled"])
        self.rows=s.preferences.entries
        self.listbox.delete(0,"end")
        for e in self.rows:
            self.listbox.insert("end",f"{e.blend.name} · {e.locale} · "+("Liked" if e.value==1 else "Rejected"))

    def remove_selected(self):
        selected=self.listbox.curselection()
        if not selected:return
        e=self.rows[selected[0]]
        self.studio.preferences.rate(e.blend,e.locale,0)
        self.studio.preferences_dirty=True
        self.refresh()


    def rate(self,value):
        try:self.studio.rate_selected(value);self.refresh()
        except ValueError as exc:self.status.set(str(exc))

    def save(self):
        path=filedialog.asksaveasfilename(parent=self.window,defaultextension=".json",filetypes=[("Voice preference profile","*.json")])
        if not path:return
        try:self.studio.save_preferences(path);self.status.set("Profile saved to new file");self.refresh()
        except (OSError,ValueError) as exc:self.status.set(str(exc))

    def confirm_discard(self):
        return not self.studio.preferences_dirty or messagebox.askyesno("Discard unsaved feedback?","Replace the current unsaved profile?",parent=self.window)

    def load(self):
        path=filedialog.askopenfilename(parent=self.window,filetypes=[("Voice preference profile","*.json")])
        if not path or not self.confirm_discard():return
        try:self.studio.load_preferences(path);self.status.set("Profile loaded");self.refresh()
        except (OSError,ValueError) as exc:self.status.set(str(exc))

    def reset(self):
        if not self.confirm_discard():return
        self.studio.preferences=PreferenceProfile()
        self.studio.preferences_dirty=False
        self.status.set("New empty profile; saved files unchanged")
        self.refresh()

    def show(self):
        self.window.grab_set()
        self.window.wait_window()
