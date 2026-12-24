"""Start ついとる and offer to install missing Python packages."""

from importlib.util import find_spec
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading


ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")


def missing_packages() -> list[str]:
    required = [
        ("twscrape", "twscrape"),
        ("fastapi", "fastapi"),
        ("uvicorn", "uvicorn"),
        ("webview", "pywebview"),
    ]
    return [package for module, package in required if find_spec(module) is None]


def install_missing(packages: list[str]) -> bool:
    try:
        import tkinter as tk
        from tkinter import messagebox, ttk
    except ImportError:
        print("必要なライブラリがありません。PythonをTk対応でインストールしてから再実行してください。")
        return False

    root = tk.Tk()
    root.withdraw()
    names = ", ".join(packages)
    if not messagebox.askyesno(
        "必要なライブラリをインストール",
        f"起動に必要なライブラリが見つかりません。\n\n{names}\n\nこのツールからインストールしますか？",
        parent=root,
    ):
        root.destroy()
        return False

    window = tk.Toplevel(root)
    window.title("ライブラリをインストール中")
    win_w, win_h = 400, 130
    win_x = max(0, (window.winfo_screenwidth() - win_w) // 2)
    win_y = max(0, (window.winfo_screenheight() - win_h) // 2)
    window.geometry(f"{win_w}x{win_h}+{win_x}+{win_y}")
    window.resizable(False, False)
    window.transient(root)
    window.protocol("WM_DELETE_WINDOW", lambda: None)
    ttk.Label(window, text="必要なライブラリをインストールしています…").pack(padx=20, pady=(22, 12))
    bar = ttk.Progressbar(window, mode="indeterminate")
    bar.pack(fill="x", padx=20)
    bar.start(10)
    result_queue: queue.Queue[tuple[int, str]] = queue.Queue()
    install_succeeded = False

    def run_install() -> None:
        try:
            completed = subprocess.run(
                [sys.executable, "-m", "pip", "install", *packages],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            details = completed.stderr or completed.stdout
            result_queue.put((completed.returncode, details[-3000:]))
        except Exception as error:
            result_queue.put((1, str(error)))

    threading.Thread(target=run_install, daemon=True).start()

    def poll_install() -> None:
        nonlocal install_succeeded
        try:
            code, details = result_queue.get_nowait()
        except queue.Empty:
            root.after(250, poll_install)
            return
        install_succeeded = code == 0
        bar.stop()
        window.destroy()
        root.destroy()
        if code == 0:
            messagebox.showinfo("インストール完了", "必要なライブラリをインストールしました。ツールを起動します。")
        else:
            messagebox.showerror(
                "インストールできませんでした",
                "ライブラリのインストールに失敗しました。インターネット接続やPythonのpipを確認してください。\n\n"
                + (details or "詳細なエラー情報はありません。"),
            )

    root.after(250, poll_install)
    root.mainloop()
    return install_succeeded


if __name__ == "__main__":
    background = any(arg in {"--background", "--headless"} for arg in sys.argv[1:])
    if not getattr(sys, "frozen", False):
        missing = missing_packages()
        if missing and not install_missing(missing):
            raise SystemExit(1)
    if background:
        from webapp import start_server_only

        start_server_only()
    else:
        from webapp import start_app

        start_app()
