import asyncio
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

from twscrape import API
from twscrape.logger import logger as twscrape_logger

from main import fetch_follows, fetch_posts, fetch_search_results, normalize_username


def is_installed_build() -> bool:
    return getattr(sys, "frozen", False) and (Path(sys.executable).resolve().parent / "installed.flag").is_file()


def windows_documents_dir() -> Path:
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            # CSIDL_PERSONAL = 5 (Documents folder, respects OneDrive redirection)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
                return Path(buf.value)
        except Exception:
            pass
    return Path.home() / "Documents"


def resolve_app_root() -> Path:
    if is_installed_build():
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
        data_root = base / "twtoru"
        data_root.mkdir(parents=True, exist_ok=True)
        return data_root
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def resolve_data_root() -> Path:
    if is_installed_build():
        docs_dir = windows_documents_dir() / "twtoru"
        docs_dir.mkdir(parents=True, exist_ok=True)
        return docs_dir
    return ROOT / "data"


IS_INSTALLED = is_installed_build()
BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
ROOT = resolve_app_root()
DATA_ROOT = resolve_data_root()
STATIC = BUNDLE_ROOT / "static"
app = FastAPI(title="ついとる")
ALLOWED_ORIGIN_RE = re.compile(r"^https?://(?:127\.0\.0\.1|localhost)(?::\d+)?$|^https://[a-z0-9-]+\.github\.io$", re.IGNORECASE)


@app.middleware("http")
async def cors_and_pna_middleware(request: Request, call_next):
    origin = request.headers.get("origin", "")
    allowed = bool(origin and ALLOWED_ORIGIN_RE.match(origin))
    if request.method == "OPTIONS" and allowed:
        headers = {
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type",
            "Access-Control-Max-Age": "600",
        }
        if request.headers.get("access-control-request-private-network") == "true":
            headers["Access-Control-Allow-Private-Network"] = "true"
        return Response(status_code=204, headers=headers)
    response = await call_next(request)
    if allowed:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
        if request.headers.get("access-control-request-private-network") == "true":
            response.headers["Access-Control-Allow-Private-Network"] = "true"
    return response


app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.mount("/fonts", StaticFiles(directory=BUNDLE_ROOT / "fonts"), name="fonts")
app.mount("/assets", StaticFiles(directory=BUNDLE_ROOT / "public" / "assets"), name="assets")
job_lock = threading.Lock()
stop_event = threading.Event()
job = {"running": False, "status": "待機中", "logs": [], "last_output": "", "done": False}
JST = timezone(timedelta(hours=9))
MAX_HISTORY_ITEMS = 200


def history_file() -> Path:
    return ROOT / "data" / "history.json"


def count_jsonl_lines(path: Path) -> int:
    if not path.is_file():
        return 0
    count = 0
    try:
        with path.open("rb") as file:
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                count += chunk.count(b"\n")
    except OSError:
        return 0
    return count


def load_history() -> list[dict]:
    path = history_file()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_history(items: list[dict]) -> None:
    path = history_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(items[:MAX_HISTORY_ITEMS], ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def append_history(
    mode: str,
    relation: str,
    query: str,
    output: str,
    start: str,
    end: str,
    status: str,
    message: str,
    limit: int = 0,
    recheck: bool = False,
) -> None:
    output_path = resolve_output_path(output)
    entry = {
        "id": uuid.uuid4().hex[:12],
        "timestamp": datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S"),
        "mode": mode,
        "relation": relation if mode == "follow" else "",
        "query": query,
        "output": output,
        "start": start if mode != "follow" else "",
        "end": end if mode != "follow" else "",
        "limit": limit if limit and limit > 0 else 0,
        "recheck": bool(recheck) if mode == "account" else False,
        "status": status,
        "message": message,
        "count": count_jsonl_lines(output_path),
    }
    with job_lock:
        items = load_history()
        items.insert(0, entry)
        save_history(items)


def translate_error(error: Exception) -> str:
    raw = str(error).strip()
    lower = raw.lower()
    error_type = type(error).__name__.lower()

    if any(k in lower for k in ("no account available", "no active account", "empty pool")):
        return "有効な Cookie アカウントがありません。「設定 → Cookieアカウント」から登録または状態を確認してください。"
    if re.search(r"\b326\b", lower) or any(
        k in lower for k in ("authorization: denied", "access control", "locked", "suspended", "account is temporarily")
    ):
        return "X アカウントがアクセス制限またはロックされています。ブラウザーで x.com にログインしてロックを解除してください。"
    if re.search(r"\b(401|403)\b", lower) or any(
        k in lower for k in ("could not authenticate", "invalid or expired token", "bad authentication", "unauthorized")
    ):
        return "認証に失敗しました。Cookie（auth_token / ct0）が期限切れか無効な可能性があります。登録し直してください。"
    if re.search(r"\b429\b", lower) or any(k in lower for k in ("rate limit", "too many requests")):
        return "X のレート制限に達しました。しばらく時間を置いてから再度お試しください。"
    if re.search(r"\b404\b", lower) or any(k in lower for k in ("not found", "usernotfound", "does not exist")):
        return "指定されたユーザーまたは対象が見つかりませんでした。ユーザー名を確認してください。"
    if any(k in lower for k in ("protected", "private account")):
        return "非公開アカウントのため情報を取得できませんでした。"
    if any(k in lower or k in error_type for k in ("timeout", "timed out", "connection", "connecterror", "gaierror", "network", "ssl", "dns")):
        return "通信に失敗しました。インターネット接続や X へのアクセス状況を確認して再度お試しください。"
    if isinstance(error, (PermissionError, FileNotFoundError, IsADirectoryError)) or any(
        k in lower for k in ("permission denied", "no such file or directory", "is a directory", "cannot access")
    ):
        return "保存先ファイルに書き込めませんでした。別のアプリで開かれていないか、保存先フォルダーのパスと権限を確認してください。"
    if any(k in lower or k in error_type for k in ("jsondecodeerror", "expecting value")):
        return "取得データまたは保存済みファイルの読み込みに失敗しました。"
    if any(k in lower for k in ("invalid isoformat", "time data")):
        return "日付の形式が正しくありません。開始日・終了日を選び直してください。"
    if any(k in lower for k in ("cookie", "auth_token", "ct0")):
        return "Cookie の形式が正しくありません。auth_token と ct0 の値を正しく入力してください。"
    if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", raw):
        return raw
    if not raw:
        return f"処理中にエラーが発生しました（{type(error).__name__}）。処理ログを確認してください。"
    return f"処理中にエラーが発生しました。処理ログを確認してください（{raw[:120]}）。"


RATE_LIMIT_RE = re.compile(r"next\s+available\s+at\s+(\d{1,2}:\d{2}(?::\d{2})?)", re.IGNORECASE)
RECHECK_RE = re.compile(r"再確認中:\s*(\d{4}-\d{2}-\d{2})\s*〜\s*(\d{4}-\d{2}-\d{2})")


def detect_wait_status(line: str) -> str | None:
    match = RATE_LIMIT_RE.search(line)
    if match:
        return f"レート制限のため待機中（再開予定: {match.group(1)}）"
    if "no account available" in line.lower():
        return "レート制限またはアカウント制限のため待機中…"
    recheck_match = RECHECK_RE.search(line)
    if recheck_match:
        return f"全期間を再確認中: {recheck_match.group(1)} 〜 {recheck_match.group(2)}"
    return None


def resolve_output_path(path_text: str) -> Path:
    target = Path(path_text).expanduser()
    if target.is_absolute():
        return target
    parts = target.parts
    if parts and parts[0].lower() == "data":
        return DATA_ROOT.joinpath(*parts[1:])
    return ROOT / target


class LogWriter(io.TextIOBase):
    def write(self, text: str) -> int:
        for line in text.splitlines():
            if line:
                wait_status = detect_wait_status(line)
                with job_lock:
                    job["logs"].append(line)
                    job["logs"] = job["logs"][-500:]
                    if wait_status and job["running"] and not stop_event.is_set():
                        job["status"] = wait_status
        return len(text)

    def flush(self):
        pass


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/favicon.ico")
def favicon():
    return FileResponse(BUNDLE_ROOT / "public" / "assets" / "logo" / "favicon" / "favicon.ico")


@app.get("/api/config")
def get_config():
    return {
        "is_installed": IS_INSTALLED,
        "data_dir": str(DATA_ROOT) if IS_INSTALLED else "data",
    }


@app.get("/api/state")
def get_state():
    with job_lock:
        return {
            "running": job["running"],
            "status": job["status"],
            "logs": list(job["logs"]),
            "last_output": job["last_output"],
            "done": job["done"],
        }


@app.post("/api/logs/clear")
def clear_logs():
    with job_lock:
        job["logs"] = []
    return {"ok": True}


@app.get("/api/version")
def get_frontend_version():
    files = [STATIC / "index.html", STATIC / "style.css", STATIC / "app.js"]
    return {file.name: file.stat().st_mtime_ns for file in files}


@app.post("/api/save-dialog")
def choose_output_file(payload: dict):
    from tkinter import Tk, filedialog

    current = resolve_output_path(str(payload.get("current", "")).strip() or "data/accounts/tweets.jsonl")
    initial_dir = current.parent
    if not initial_dir.is_dir():
        try:
            initial_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            initial_dir = ROOT
    initial_name = current.name if current.name else "tweets.jsonl"
    root = Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    root.update()
    try:
        selected = filedialog.asksaveasfilename(
            parent=root,
            title="保存先を選択",
            initialdir=str(initial_dir),
            initialfile=initial_name,
            defaultextension=".jsonl",
            filetypes=[("JSON Lines", "*.jsonl"), ("すべてのファイル", "*.*")],
        )
        return {"path": selected}
    finally:
        root.destroy()


@app.get("/api/output-info")
def get_output_info(path: str = ""):
    path_text = path.strip()
    if not path_text:
        return {"exists": False, "count": 0, "has_state": False, "has_recheck_state": False}
    output = resolve_output_path(path_text)
    state_path = output.with_suffix(output.suffix + ".state.json")
    recheck_path = output.with_suffix(output.suffix + ".recheck.json")
    exists = output.is_file()
    count = 0
    if exists:
        try:
            with output.open("rb") as file:
                for chunk in iter(lambda: file.read(1024 * 1024), b""):
                    count += chunk.count(b"\n")
        except OSError:
            pass
    return {
        "exists": exists,
        "count": count,
        "has_state": state_path.is_file(),
        "has_recheck_state": recheck_path.is_file(),
    }


@app.get("/api/output-file")
def get_output_file(path: str = ""):
    path_text = path.strip()
    if not path_text:
        raise HTTPException(400, "ファイルパスが指定されていません")
    output = resolve_output_path(path_text).resolve()
    if output.suffix.lower() != ".jsonl":
        raise HTTPException(403, "JSONLファイル以外は読み込めません")
    data_root = DATA_ROOT.resolve()
    with job_lock:
        last_output_text = job["last_output"]
    last_output = resolve_output_path(last_output_text).resolve() if last_output_text else None
    in_data_root = output == data_root or data_root in output.parents
    is_last_output = last_output is not None and output == last_output
    if not in_data_root and not is_last_output:
        raise HTTPException(403, "許可されていないファイルパスです")
    if not output.is_file():
        raise HTTPException(404, "ファイルが見つかりません")
    return FileResponse(output, media_type="application/x-ndjson; charset=utf-8", filename=output.name)


@app.post("/api/reset-state")
def reset_output_state(payload: dict):
    path_text = str(payload.get("path", "")).strip()
    if not path_text:
        raise HTTPException(400, "保存先が指定されていません")
    output = resolve_output_path(path_text)
    removed = []
    for suffix in (".state.json", ".recheck.json"):
        state_path = output.with_suffix(output.suffix + suffix)
        if state_path.is_file():
            try:
                state_path.unlink()
                removed.append(state_path.name)
            except OSError as error:
                raise HTTPException(400, translate_error(error)) from error
    return {"ok": True, "removed": removed}


@app.get("/api/history")
def get_history():
    with job_lock:
        return load_history()


@app.post("/api/history/clear")
def clear_history():
    with job_lock:
        save_history([])
    return {"ok": True}


@app.delete("/api/history/{entry_id}")
def delete_history_entry(entry_id: str):
    with job_lock:
        items = load_history()
        filtered = [item for item in items if item.get("id") != entry_id]
        save_history(filtered)
    return {"ok": True}


@app.post("/api/open-folder")
def open_output_folder(payload: dict):
    target_text = str(payload.get("path", "")).strip()
    target = resolve_output_path(target_text) if target_text else DATA_ROOT
    folder = target if target.is_dir() else target.parent
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    if not folder.exists():
        folder = DATA_ROOT
    try:
        if os.name == "nt":
            if target.is_file():
                subprocess.Popen(["explorer", f"/select,{target}"])
            else:
                os.startfile(str(folder))
        else:
            subprocess.Popen(["xdg-open", str(folder)])
    except Exception as error:
        raise HTTPException(400, translate_error(error)) from error
    return {"ok": True, "folder": str(folder)}


@app.post("/api/stop")
def stop_job():
    with job_lock:
        if not job["running"]:
            return {"ok": False, "message": "実行中の処理はありません"}
        stop_event.set()
        job["status"] = "中止しています…"
    return {"ok": True}


def run_cancellable(coro, cancel_event: threading.Event):
    async def runner():
        task = asyncio.create_task(coro)
        while not task.done():
            if cancel_event.is_set():
                task.cancel()
                break
            await asyncio.sleep(0.25)
        await task

    asyncio.run(runner())


def run_fetch_worker(mode, value, output_text, start_text, end_text, recheck, relation="following", limit=0):
    output = resolve_output_path(output_text)
    effective_limit = limit if limit and limit > 0 else 1000
    log_writer = LogWriter()
    sink_id = twscrape_logger.add(lambda msg: log_writer.write(str(msg)), format="{level}: {message}")
    try:
        with contextlib.redirect_stdout(log_writer), contextlib.redirect_stderr(log_writer):
            if mode == "follow":
                run_cancellable(fetch_follows(value, relation, output, effective_limit, stop_event=stop_event), stop_event)
                return
            post_limit = effective_limit
            is_search = mode == "search"
            username = normalize_username(value) if not is_search else None
            query = None
            author_filter = None
            start_day = end_day = None
            if start_text and end_text:
                start_day = date.fromisoformat(start_text)
                end_day = date.fromisoformat(end_text)
                if end_day < start_day:
                    raise ValueError("終了日は開始日以降にしてください")
            if is_search:
                query = value
            elif start_day:
                query = f"from:{username} since:{start_day.isoformat()} until:{(end_day + timedelta(days=1)).isoformat()}"
                author_filter = username

            if query is not None:
                if is_search and start_day:
                    query += f" since:{start_day.isoformat()} until:{(end_day + timedelta(days=1)).isoformat()}"
                run_cancellable(fetch_search_results(query, post_limit, output, author_filter, stop_event=stop_event), stop_event)
            else:
                run_cancellable(fetch_posts(username, post_limit, output, recheck, stop_event=stop_event), stop_event)
    finally:
        try:
            twscrape_logger.remove(sink_id)
        except ValueError:
            pass


@app.post("/api/start")
async def start_job(payload: dict):
    mode = payload.get("mode", "account")
    value = str(payload.get("value", "")).strip()
    output = str(payload.get("output", "")).strip()
    start_text = str(payload.get("start", "")).strip()
    end_text = str(payload.get("end", "")).strip()
    recheck = bool(payload.get("recheck"))
    relation = str(payload.get("relation", "following")).strip()
    try:
        limit = int(payload.get("limit") or 0)
    except (TypeError, ValueError):
        raise HTTPException(400, "取得上限は数値で指定してください")
    if not value:
        raise HTTPException(400, "ユーザー名または検索語を入力してください")
    if not output:
        raise HTTPException(400, "保存先を入力してください")
    if mode != "follow" and bool(start_text) != bool(end_text):
        raise HTTPException(400, "期間を指定する場合は開始日と終了日の両方を選んでください")
    if mode == "search" and recheck:
        raise HTTPException(400, "検索モードでは全期間再確認を使えません")
    if mode == "account" and recheck:
        target = resolve_output_path(output)
        if not target.is_file() or target.stat().st_size == 0:
            raise HTTPException(400, "保存済みデータがないため、先に投稿を取得してから再確認してください")
    if mode == "follow" and relation not in {"following", "followers"}:
        raise HTTPException(400, "取得対象はフォロー中またはフォロワーを選んでください")
    with job_lock:
        if job["running"]:
            raise HTTPException(409, "すでに取得処理を実行中です")
        stop_event.clear()
        job["running"] = True
        job["done"] = False
        job["last_output"] = output
        job["status"] = "取得を開始しました"
        job["logs"] = []

    async def work():
        history_status = "done"
        history_message = "処理が完了しました。"
        try:
            await asyncio.to_thread(run_fetch_worker, mode, value, output, start_text, end_text, recheck, relation, limit)
            with job_lock:
                if stop_event.is_set():
                    history_status = "cancelled"
                    history_message = "取得を中止しました。保存済みデータは残っています。"
                    job["status"] = history_message
                else:
                    history_status = "done"
                    history_message = "処理が完了しました。"
                    job["status"] = history_message
                job["done"] = True
        except asyncio.CancelledError:
            history_status = "cancelled"
            history_message = "取得を中止しました。保存済みデータは残っています。"
            with job_lock:
                job["status"] = history_message
                job["logs"].append("[中止] 取得処理を中止しました。")
                job["done"] = True
        except Exception as error:
            message = translate_error(error)
            history_status = "error"
            history_message = message
            with job_lock:
                job["status"] = f"エラー: {message}"
                job["logs"].append(f"[エラー] {message}")
                job["logs"].append(f"[詳細] {type(error).__name__}: {error}")
        finally:
            append_history(
                mode,
                relation,
                value,
                output,
                start_text,
                end_text,
                history_status,
                history_message,
                limit=limit,
                recheck=recheck,
            )
            with job_lock:
                job["running"] = False

    asyncio.create_task(work())
    return {"ok": True}


@app.get("/api/accounts")
async def list_accounts():
    return await API().pool.accounts_info()


@app.post("/api/accounts")
async def add_account(payload: dict):
    alias = str(payload.get("alias", "")).strip()
    cookies = str(payload.get("cookies", "")).strip()
    if not alias or not cookies:
        raise HTTPException(400, "登録名とCookieを入力してください")
    try:
        await API().pool.add_account_cookies(alias, cookies)
    except Exception as error:
        raise HTTPException(400, translate_error(error)) from error
    return {"ok": True}


@app.post("/api/accounts/{alias}/reactivate")
async def reactivate_account(alias: str):
    try:
        await API().pool.reactivate(alias)
    except Exception as error:
        raise HTTPException(400, translate_error(error)) from error
    return {"ok": True}


@app.delete("/api/accounts/{alias}")
async def remove_account(alias: str):
    try:
        await API().pool.delete_accounts([alias])
    except Exception as error:
        raise HTTPException(400, translate_error(error)) from error
    return {"ok": True}


def start_app():
    os.chdir(ROOT)
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    import webview

    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("tsuitoru.app")
        except Exception:
            pass

    def run_server():
        uvicorn.run(app, host="127.0.0.1", port=8092, reload=False, log_config=None)

    threading.Thread(target=run_server, daemon=True).start()
    for _ in range(80):
        try:
            import urllib.request

            urllib.request.urlopen("http://127.0.0.1:8092/", timeout=0.25).close()
            break
        except Exception:
            time.sleep(0.25)
    win_w, win_h = 1080, 820
    win_x = win_y = None
    primary_screen = None
    if webview.screens:
        primary_screen = webview.screens[0]
        win_w = min(win_w, max(760, primary_screen.width - 40))
        win_h = min(win_h, max(640, primary_screen.height - 60))
        win_x = max(0, (primary_screen.width - win_w) // 2)
        win_y = max(0, (primary_screen.height - win_h) // 2)
    webview.create_window(
        "ついとる",
        "http://127.0.0.1:8092",
        width=win_w,
        height=win_h,
        x=win_x,
        y=win_y,
        screen=primary_screen,
        min_size=(760, 640),
    )
    icon_path = BUNDLE_ROOT / "public" / "assets" / "logo" / "favicon" / "favicon.ico"
    webview.start(debug=False, icon=str(icon_path) if icon_path.is_file() else None)


if __name__ == "__main__":
    start_app()
