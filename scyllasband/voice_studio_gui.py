"""Small offline desktop front end; no local HTTP server needed."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import webbrowser

from .voice_blend import Blend, build_bundle
from .voice_studio import DesignBook, PreviewSpec, audition, common_languages, source_voices, sweep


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
        self.dirty=False
        root.title("Scylla Voice Studio")
        root.minsize(760,630)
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
        field(3,"Blend",ttk.Scale(editor,from_=0,to=100,variable=self.weight,command=lambda _:self.update_ratio()))
        ttk.Label(editor,textvariable=self.ratio).grid(row=4,column=0,columnspan=2,sticky="w")
        self.locale=ttk.Combobox(editor,textvariable=self.language,state="readonly")
        field(5,"Language",self.locale)
        field(6,"Seed",ttk.Entry(editor,textvariable=self.seed))
        field(7,"Heun steps",ttk.Spinbox(editor,from_=1,to=16,textvariable=self.steps))
        field(8,"Speed",ttk.Entry(editor,textvariable=self.speed))
        ttk.Label(editor,text="Audition text").grid(row=9,column=0,columnspan=2,sticky="w",pady=(8,3))
        self.text=tk.Text(editor,height=4,wrap="word",font=("Sans",11),background="#292f3b",foreground="#e5e9f2",insertbackground="#e5e9f2",relief="flat",padx=8,pady=8)
        self.text.insert("1.0","Hello there. I have something wonderful to tell you.")
        self.text.grid(row=10,column=0,columnspan=2,sticky="nsew")
        editor.rowconfigure(10,weight=1)
        self.actions=[]
        def button(parent,label,fn,**grid):
            b=ttk.Button(parent,text=label,command=fn);b.grid(**grid);self.actions.append(b);return b
        button(editor,"Compare A / Blend / B",lambda:self.generate(False),row=11,column=0,columnspan=2,sticky="ew",pady=(10,3))
        button(editor,"Generate 5-point sweep",lambda:self.generate(True),row=12,column=0,columnspan=2,sticky="ew",pady=3)
        button(editor,"Add design to collection",self.add_design,row=13,column=0,columnspan=2,sticky="ew",pady=3)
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
        ttk.Label(book,text="Double-click a saved design to edit its parameters. Export keeps all original voices.",wraplength=250).grid(row=8,column=0,columnspan=2,sticky="ew",pady=8)
        ttk.Label(frame,textvariable=self.status,wraplength=690).grid(row=2,column=0,columnspan=2,sticky="ew",pady=(12,0))
        combo_a.bind("<<ComboboxSelected>>",lambda _:self.update_parents())
        combo_b.bind("<<ComboboxSelected>>",lambda _:self.update_parents())
        self.update_parents()

    def update_ratio(self):
        v=self.weight.get()
        self.ratio.set(f"{self.a.get()} {100-v:.0f}%  ·  {self.b.get()} {v:.0f}%")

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
        result=Blend(self.name.get().strip(),self.a.get(),self.b.get(),round(self.weight.get(),2)/100)
        DesignBook([result])
        common_languages(self.voices,result.a,result.b)
        return result

    def preview_spec(self):
        spec=PreviewSpec(self.text.get("1.0","end-1c"),self.language.get(),int(self.seed.get()),int(self.steps.get()),float(self.speed.get()))
        spec.validate(common_languages(self.voices,self.a.get(),self.b.get()))
        return spec

    def refresh(self):
        self.listbox.delete(0,"end")
        for b in self.book.blends:
            self.listbox.insert("end",f"{b.name} · {b.a}/{b.b} {b.weight*100:g}% B")

    def add_design(self):
        try:
            b=self.design()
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
        self.name.set(b.name);self.a.set(b.a);self.b.set(b.b);self.weight.set(b.weight*100);self.update_parents()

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

    def start(self,label,fn,on_success):
        if self.future is not None:return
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
        self.root.after(100,poll)

    def generate(self,is_sweep):
        try:
            design=self.design();spec=self.preview_spec()
            blends=sweep(design.name,design.a,design.b) if is_sweep else [design]
        except (ValueError,tk.TclError) as exc:self.status.set(str(exc));return
        self.serial+=1
        target=Path(self.session.name)/f"audition-{self.serial}"
        def done(path):
            self.last_gallery=path
            self.status.set(f"Audition ready: {len(blends)} blend(s), plus both original parents. Open latest audition to listen.")
        self.start("Generating local speech; the window remains responsive…",
            lambda:audition(self.bundle,self.library,target,blends,spec,threads=self.threads),done)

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
            lambda p:self.status.set(f"Exported {14+len(blends)} voices: {p}"))

    def export_dialog(self):
        target=filedialog.asksaveasfilename(parent=self.root,title="New bundle directory",initialfile="litert-voice-design")
        if target:self.export(target)

    def close(self):
        if self.future is not None:
            self.status.set("Finish the current local operation before closing.");return
        if self.dirty and not messagebox.askyesno("Close without saving?","Discard the unsaved voice collection?",parent=self.root):return
        self.executor.shutdown(wait=True)
        self.session.cleanup()
        self.root.destroy()


def launch(bundle,library,threads=2):
    root=tk.Tk()
    Studio(root,bundle,library,threads)
    root.mainloop()
