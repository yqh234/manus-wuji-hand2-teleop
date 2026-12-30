"""Dependency-light visual control panel."""
import json
import os
import signal
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable


class Panel:
    def __init__(self, root):
        self.root = root
        self.jobs = {}
        root.title("Hand 2 Control")
        root.geometry("620x500")
        root.configure(bg="#101719")
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#101719")
        style.configure("Card.TFrame", background="#172224")
        style.configure("TLabel", background="#101719", foreground="#eaf2f0", font=("DejaVu Sans", 12))
        style.configure("Title.TLabel", font=("DejaVu Sans", 24, "bold"))
        style.configure("Muted.TLabel", foreground="#9aacab")
        style.configure("TButton", padding=10, font=("DejaVu Sans", 11, "bold"))
        style.configure("Accent.TButton", background="#0c8f70", foreground="white")
        style.configure("Danger.TButton", background="#a63d45", foreground="white")
        style.configure("TCheckbutton", background="#172224", foreground="#dce8e5")
        outer = ttk.Frame(root, padding=24)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="Hand 2 Control", style="Title.TLabel").pack(anchor="w")
        ttk.Label(outer, text="MANUS · MuJoCo · WUJI Hand 2", style="Muted.TLabel").pack(anchor="w", pady=(2, 14))

        card = ttk.Frame(outer, style="Card.TFrame", padding=14)
        card.pack(fill="x", pady=6)
        ttk.Label(card, text="手套输入").grid(row=0, column=0, sticky="w")
        self.side = tk.StringVar(value="right")
        ttk.Combobox(card, textvariable=self.side, values=("right", "left"), width=10, state="readonly").grid(row=0, column=1, padx=8)
        ttk.Button(card, text="连接手套", command=self.connect_glove).grid(row=0, column=2)
        self.glove = ttk.Label(card, text="未连接", style="Muted.TLabel")
        self.glove.grid(row=1, column=0, columnspan=3, sticky="w", pady=(10, 0))

        card2 = ttk.Frame(outer, style="Card.TFrame", padding=14)
        card2.pack(fill="x", pady=6)
        ttk.Label(card2, text="仿真").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Button(card2, text="启动手套仿真", style="Accent.TButton", command=self.start_sim).grid(row=1, column=0, padx=(0, 8), pady=(10, 0), sticky="ew")
        ttk.Button(card2, text="停止仿真", command=lambda: self.stop("sim")).grid(row=1, column=1, pady=(10, 0), sticky="ew")

        card3 = ttk.Frame(outer, style="Card.TFrame", padding=14)
        card3.pack(fill="x", pady=6)
        ttk.Label(card3, text="真机").grid(row=0, column=0, columnspan=2, sticky="w")
        self.safe = tk.BooleanVar()
        ttk.Checkbutton(card3, text="确认固定、空载、净空，并能立即断电", variable=self.safe).grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Button(card3, text="启动真机跟随", style="Accent.TButton", command=self.start_real).grid(row=2, column=0, padx=(0, 8), pady=(10, 0), sticky="ew")
        ttk.Button(card3, text="停止并失能", style="Danger.TButton", command=self.stop_all).grid(row=2, column=1, pady=(10, 0), sticky="ew")
        self.status = ttk.Label(outer, text="就绪")
        self.status.pack(anchor="w", pady=(12, 0))
        self.refresh()

    def run(self, key, args, env=None):
        self.stop(key)
        e = os.environ.copy(); e.update(env or {})
        self.jobs[key] = subprocess.Popen([PYTHON, "-I", *args], cwd=ROOT, env=e, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)

    def connect_glove(self):
        self.run("glove", ["outputs/glove.py"], {"MANUS_GLOVE_SIDE": self.side.get(), "MANUS_CONNECTION_MODE": "integrated"})
        self.status.config(text=f"正在连接 {self.side.get()} 手套")

    def start_sim(self):
        self.run("sim", ["outputs/hand_sim.py", "--source", "manus", "--exact"])
        self.status.config(text="MuJoCo 手套跟随已启动")

    def start_real(self):
        if not self.safe.get():
            self.status.config(text="请先确认现场安全条件"); return
        self.run("real", ["outputs/glove_controller.py", "--live", "--position"])
        self.status.config(text="真机跟随已启动")

    def stop(self, key):
        p = self.jobs.pop(key, None)
        if p and p.poll() is None:
            p.send_signal(signal.SIGINT)

    def stop_all(self):
        for key in list(self.jobs): self.stop(key)
        self.safe.set(False); self.status.config(text="已停止并失能")

    def refresh(self):
        try:
            with urlopen("http://127.0.0.1:8756/frame", timeout=.15) as r: d = json.loads(r.read())
            self.glove.config(text=d.get("error") or f"{d.get('hz', 0)} Hz · age {float(d.get('age', 0))*1000:.0f} ms · 20 joints")
        except Exception: self.glove.config(text="手套服务未响应")
        self.root.after(500, self.refresh)

    def close(self): self.stop_all(); self.root.destroy()


root = tk.Tk(); panel = Panel(root); root.protocol("WM_DELETE_WINDOW", panel.close); root.mainloop()
