"""Stem Splitter queue window.

Pick a mode, add songs or folders, press Start. Songs run one at a time, each in its own stemsplit.py
process, so a failure in one song doesn't stop the queue. Songs can be added while the queue runs.
Paths given on the command line are queued at startup. The output folder is shown at the top and can be
changed there; the first time the window opens with no saved choice, it asks once.
"""
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import stemsplit  # noqa: E402  (for MODES, EXTRAS, collect, is_done, resolve, settings)

# Child runs use python.exe (not pythonw.exe) so their output can be read; CREATE_NO_WINDOW hides the console.
PYTHON = os.path.join(os.path.dirname(sys.executable), "python.exe")
if not os.path.exists(PYTHON):
    PYTHON = sys.executable
ICON = os.path.join(HERE, "stemsplit.ico")


def ask_output_folder(root, initial):
    """Modal dialog: where should song folders go? Returns the chosen folder, or None if cancelled."""
    result = []
    win = tk.Toplevel(root)
    win.title("Choose the output folder")
    win.transient(root)
    win.resizable(False, False)
    if os.path.exists(ICON):
        try:
            win.iconbitmap(ICON)
        except tk.TclError:
            pass
    frame = ttk.Frame(win, padding=14)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Where should Stem Splitter put your split songs?", font=("Segoe UI", 10, "bold")).pack(anchor="w")
    ttk.Label(frame, text="Each song gets its own folder here. You can change this later with the Change… button.",
              wraplength=520).pack(anchor="w", pady=(2, 8))
    var = tk.StringVar(value=initial)
    row = ttk.Frame(frame)
    row.pack(fill="x")
    ttk.Entry(row, textvariable=var, width=62).pack(side="left", fill="x", expand=True)

    def browse():
        d = filedialog.askdirectory(parent=win, title="Output folder", initialdir=var.get() or initial, mustexist=False)
        if d:
            var.set(os.path.normpath(d))

    ttk.Button(row, text="Browse…", command=browse).pack(side="left", padx=(6, 0))
    buttons = ttk.Frame(frame)
    buttons.pack(fill="x", pady=(12, 0))

    def ok():
        if var.get().strip():
            result.append(os.path.abspath(var.get().strip()))
        win.destroy()

    ttk.Button(buttons, text="Use this folder", command=ok).pack(side="right")
    ttk.Button(buttons, text="Use the suggestion", command=win.destroy).pack(side="right", padx=6)
    win.protocol("WM_DELETE_WINDOW", win.destroy)
    win.bind("<Return>", lambda _e: ok())
    win.update_idletasks()
    win.geometry(f"+{root.winfo_rootx() + 60}+{root.winfo_rooty() + 60}")
    win.grab_set()
    root.wait_window(win)
    return result[0] if result else None


def choose_first_run_folder(root):
    """On the first run (no saved output folder, none forced by STEMSPLIT_OUT_ROOT), ask once and save the answer.
    Closing the dialog or choosing "Use the suggestion" saves the suggested default, so it is not asked again."""
    if os.environ.get("STEMSPLIT_OUT_ROOT") or stemsplit.load_settings().get("output_folder"):
        return
    folder = ask_output_folder(root, stemsplit.DEFAULT_OUT_ROOT) or stemsplit.DEFAULT_OUT_ROOT
    try:
        os.makedirs(folder, exist_ok=True)
        stemsplit.save_settings(output_folder=folder)
    except OSError as e:
        messagebox.showerror("Output folder", f"Could not use {folder}:\n{e}")
        return
    stemsplit.OUT_ROOT = folder


class App:
    def __init__(self, root, initial_paths):
        self.root = root
        self.items = {}  # tree iid -> dict(path, mode, status)
        self.events = queue.Queue()
        self.proc = None
        self.running = False
        self.stop_requested = False

        root.title("Stem Splitter")
        root.geometry("1040x660")
        root.minsize(760, 480)
        if os.path.exists(ICON):
            try:
                root.iconbitmap(ICON)
            except tk.TclError:
                pass
        choose_first_run_folder(root)

        top = ttk.Frame(root, padding=8)
        top.pack(fill="x")
        ttk.Label(top, text="Mode for songs you add:").pack(side="left")
        self.mode = tk.StringVar(value="full")
        for key, m in stemsplit.MODES.items():
            ttk.Radiobutton(top, text=m["label"], value=key, variable=self.mode).pack(side="left", padx=6)
        self.reaper = tk.BooleanVar(value=True)
        self.force = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Redo songs already split", variable=self.force).pack(side="right", padx=6)
        ttk.Checkbutton(top, text="Create REAPER project", variable=self.reaper).pack(side="right", padx=6)

        ext = ttk.Frame(root, padding=(8, 0, 8, 8))
        ext.pack(fill="x")
        ttk.Label(ext, text="Extras:").pack(side="left")
        self.extra_vars, self.extra_boxes = {}, {}
        for key, x in stemsplit.EXTRAS.items():
            v = tk.BooleanVar(value=False)
            text = x["label"] + (" (Every instrument only)" if x.get("full_only") else "")
            cb = ttk.Checkbutton(ext, text=text, variable=v)
            cb.pack(side="left", padx=6)
            self.extra_vars[key], self.extra_boxes[key] = v, cb
        self.mode.trace_add("write", lambda *_: self.update_extras())
        self.update_extras()

        outrow = ttk.Frame(root, padding=(8, 0, 8, 8))
        outrow.pack(fill="x")
        ttk.Label(outrow, text="Song folders go in:").pack(side="left")
        self.out_var = tk.StringVar(value=stemsplit.OUT_ROOT)
        ttk.Label(outrow, textvariable=self.out_var, foreground="#444").pack(side="left", padx=6)
        self.out_btn = ttk.Button(outrow, text="Change…", command=self.change_output)
        self.out_btn.pack(side="left")

        bar = ttk.Frame(root, padding=(8, 0))
        bar.pack(fill="x")
        ttk.Button(bar, text="Add songs…", command=self.add_files).pack(side="left")
        ttk.Button(bar, text="Add folder…", command=self.add_folder).pack(side="left", padx=4)
        ttk.Button(bar, text="Remove selected", command=self.remove_selected).pack(side="left", padx=4)
        ttk.Button(bar, text="Clear finished", command=self.clear_finished).pack(side="left", padx=4)
        self.start_btn = ttk.Button(bar, text="Start", command=self.start)
        self.start_btn.pack(side="right")
        self.stop_btn = ttk.Button(bar, text="Stop", command=self.stop, state="disabled")
        self.stop_btn.pack(side="right", padx=4)

        panes = ttk.PanedWindow(root, orient="vertical")
        panes.pack(fill="both", expand=True, padx=8, pady=8)

        qf = ttk.Frame(panes)
        cols = ("mode", "status", "time")
        self.tree = ttk.Treeview(qf, columns=cols, selectmode="extended")
        self.tree.heading("#0", text="Song")
        self.tree.heading("mode", text="Mode")
        self.tree.heading("status", text="Status")
        self.tree.heading("time", text="Time")
        self.tree.column("#0", width=400)
        self.tree.column("mode", width=300, stretch=False)
        self.tree.column("status", width=240, stretch=False)
        self.tree.column("time", width=70, stretch=False, anchor="e")
        sb = ttk.Scrollbar(qf, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", self.open_folder)
        panes.add(qf, weight=3)

        lf = ttk.Frame(panes)
        self.log = tk.Text(lf, height=12, wrap="none", font=("Consolas", 9), state="disabled")
        lsb = ttk.Scrollbar(lf, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=lsb.set)
        self.log.pack(side="left", fill="both", expand=True)
        lsb.pack(side="right", fill="y")
        panes.add(lf, weight=2)

        self.status = tk.StringVar(value="Add songs, then press Start. Double-click a song to open its folder.")
        ttk.Label(root, textvariable=self.status, padding=(8, 0, 8, 6)).pack(fill="x")

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(200, self.poll)
        if initial_paths:
            self.add_paths(initial_paths)

    # ---------- queue editing ----------

    def update_extras(self):
        """Extras that need the Every instrument mode are greyed out in the vocals-only mode."""
        for key, x in stemsplit.EXTRAS.items():
            ok = not x.get("full_only") or self.mode.get() == "full"
            self.extra_boxes[key].configure(state="normal" if ok else "disabled")

    def chosen_extras(self, mode):
        return stemsplit.valid_extras(mode, [k for k, v in self.extra_vars.items() if v.get()])

    def add_paths(self, paths):
        songs = stemsplit.collect(paths)
        mode = self.mode.get()
        extras = self.chosen_extras(mode)
        label = stemsplit.MODES[mode]["label"] + "".join(" + " + stemsplit.EXTRAS[e]["short"] for e in extras)
        queued = {(it["path"], it["mode"], tuple(it["extras"])) for it in self.items.values()
                  if it["status"] in ("queued", "running")}
        added = 0
        for s in songs:
            if (s, mode, tuple(extras)) in queued:
                continue
            done = stemsplit.is_done(s, mode, extras)
            status = "queued" if not done or self.force.get() else "already split"
            iid = self.tree.insert("", "end", text=os.path.basename(s), values=(label, status, ""))
            self.items[iid] = {"path": s, "mode": mode, "extras": extras, "status": status}
            added += 1
        self.status.set(f"Added {added} song(s)." + ("" if songs else " No audio files found there."))

    def change_output(self):
        d = filedialog.askdirectory(parent=self.root, title="Folder for the song folders",
                                    initialdir=stemsplit.OUT_ROOT, mustexist=False)
        if not d:
            return
        d = os.path.abspath(d)
        try:
            os.makedirs(d, exist_ok=True)
            stemsplit.save_settings(output_folder=d)
        except OSError as e:
            messagebox.showerror("Output folder", f"Could not use {d}:\n{e}")
            return
        stemsplit.OUT_ROOT = d
        self.out_var.set(d)
        self.refresh_done_status()
        self.status.set(f"Song folders now go in {d}. Songs already queued use it too.")

    def refresh_done_status(self):
        """'already split' depends on the output folder, so recheck the songs that are not running."""
        for iid, it in self.items.items():
            if it["status"] in ("queued", "already split"):
                done = stemsplit.is_done(it["path"], it["mode"], it["extras"])
                self.set_item(iid, "already split" if done and not self.force.get() else "queued")

    def add_files(self):
        exts = " ".join(f"*{e}" for e in sorted(stemsplit.AUDIO_EXTS))
        paths = filedialog.askopenfilenames(title="Add songs", filetypes=[("Audio", exts), ("All files", "*.*")])
        if paths:
            self.add_paths(list(paths))

    def add_folder(self):
        d = filedialog.askdirectory(title="Add every song in a folder")
        if d:
            self.add_paths([d])

    def remove_selected(self):
        for iid in self.tree.selection():
            if self.items[iid]["status"] != "running":
                self.tree.delete(iid)
                del self.items[iid]

    def clear_finished(self):
        for iid, it in list(self.items.items()):
            if it["status"] not in ("queued", "running"):
                self.tree.delete(iid)
                del self.items[iid]

    def open_folder(self, _event):
        iid = self.tree.focus()
        if iid:
            it = self.items[iid]
            rep = stemsplit.existing_report(it["path"], it["mode"])
            d = os.path.dirname(rep) if rep else stemsplit.resolve(it["path"])[1]
            os.startfile(d if os.path.isdir(d) else os.path.dirname(it["path"]))

    def set_item(self, iid, status=None, elapsed=None):
        if iid not in self.items:
            return
        if status is not None:
            self.items[iid]["status"] = "running" if status.startswith("running") else status
            self.tree.set(iid, "status", status)
        if elapsed is not None:
            self.tree.set(iid, "time", f"{int(elapsed // 60)}:{int(elapsed % 60):02d}")

    # ---------- running ----------

    def start(self):
        if self.running:
            return
        if self.force.get():  # "Redo" applies to songs marked already split when Start is pressed
            for iid, it in self.items.items():
                if it["status"] == "already split":
                    self.set_item(iid, "queued")
        if not any(it["status"] == "queued" for it in self.items.values()):
            self.status.set("Nothing queued.")
            return
        self.running = True
        self.stop_requested = False
        # Tk variables must not be read from the worker thread: capture the options now.
        self.run_force = self.force.get()
        self.run_reaper = self.reaper.get()
        self.start_btn.configure(state="disabled")
        self.out_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        threading.Thread(target=self.worker, daemon=True).start()

    def stop(self):
        if not self.running:
            return
        if not messagebox.askyesno("Stop", "Stop the song that is running now? Its progress is kept, "
                                           "and starting it again resumes where it stopped."):
            return
        self.stop_requested = True
        if self.proc and self.proc.poll() is None:
            subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW)

    def next_item(self):
        for iid in self.tree.get_children():
            if self.items.get(iid, {}).get("status") == "queued":
                return iid
        return None

    def worker(self):
        """Background thread: runs queued songs one at a time. Talks to the UI only through self.events."""
        while not self.stop_requested:
            iid = self.next_item()
            if iid is None:
                break
            it = self.items[iid]
            self.events.put(("item", iid, "running", 0.0))
            cmd = [PYTHON, "-B", "-u", os.path.join(HERE, "stemsplit.py"), "--mode", it["mode"],
                   "--out-root", stemsplit.OUT_ROOT]
            if "leadback" in it["extras"]:
                cmd.append("--lead-backing")
            if "drums" in it["extras"]:
                cmd.append("--drum-parts")
            if self.run_force:
                cmd.append("--force")
            if not self.run_reaper:
                cmd.append("--no-reaper")
            cmd.append(it["path"])
            t0 = time.time()
            result = "failed"
            try:
                self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=HERE,
                                             env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                                             text=True, encoding="utf-8", errors="replace",
                                             creationflags=subprocess.CREATE_NO_WINDOW)
                for line in self.proc.stdout:
                    line = line.rstrip("\n")
                    self.events.put(("log", line))
                    if line.startswith("STAGE "):
                        self.events.put(("item", iid, f"running: {line[6:]}", time.time() - t0))
                    elif line.startswith("DONE "):
                        result = "done"
                    elif line.startswith("SKIP "):
                        result = "already split"
                self.proc.wait()
            except Exception as e:
                self.events.put(("log", f"could not start: {e}"))
            if self.stop_requested and result == "failed":
                result = "stopped"
            self.events.put(("item", iid, result, time.time() - t0))
        self.proc = None
        self.events.put(("finished",))

    def poll(self):
        try:
            while True:
                ev = self.events.get_nowait()
                if ev[0] == "log":
                    self.log.configure(state="normal")
                    self.log.insert("end", ev[1] + "\n")
                    self.log.see("end")
                    self.log.configure(state="disabled")
                elif ev[0] == "item":
                    _, iid, status, elapsed = ev
                    if status == "running":
                        self.items[iid]["started"] = time.time()
                    self.set_item(iid, status, elapsed)
                    if iid in self.items:
                        self.status.set(f"{self.tree.item(iid, 'text')}: {status}")
                elif ev[0] == "finished":
                    self.running = False
                    self.start_btn.configure(state="normal")
                    self.out_btn.configure(state="normal")
                    self.stop_btn.configure(state="disabled")
                    counts = {}
                    for it in self.items.values():
                        counts[it["status"]] = counts.get(it["status"], 0) + 1
                    self.status.set("Queue finished: " + ", ".join(f"{n} {s}" for s, n in counts.items()))
        except queue.Empty:
            pass
        for iid, it in self.items.items():  # tick the clock on the running song
            if it["status"] == "running" and "started" in it:
                self.tree.set(iid, "time", time.strftime("%M:%S", time.gmtime(time.time() - it["started"])))
        self.root.after(500, self.poll)

    def on_close(self):
        if self.running and not messagebox.askyesno(
                "Quit", "A song is still splitting. Quit anyway? Its progress is kept for next time."):
            return
        self.stop_requested = True
        if self.proc and self.proc.poll() is None:
            subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    App(root, sys.argv[1:])
    root.mainloop()
