import ctypes
import ctypes.wintypes as wintypes
import os
import time
import urllib.parse
from pathlib import Path

import pyautogui
from rapidfuzz import fuzz

import media_engine
import pc_agent
from session_memory import memory

_user32 = ctypes.windll.user32
_WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

IGNORED_WINDOW_TITLES = {
    "program manager",
    "windows input experience",
    "microsoft text input application",
    "settings",
}

FILE_EXT_GROUPS = {
    "pdf": {".pdf"},
    "image": {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"},
    "video": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
    "doc": {".docx", ".doc", ".txt", ".xlsx", ".xls", ".pptx", ".ppt", ".csv"},
    "audio": {".mp3", ".wav", ".m4a", ".flac"},
    "zip": {".zip", ".rar", ".7z"},
}


# ---- ১. ডাইরেক্ট ওপেন উইন্ডো ডিসকভারি ও সুইচার ----
def list_open_windows() -> list[dict]:
    """ল্যাপটপে বর্তমানে খোলা থাকা সব দৃশ্যমান উইন্ডোর তালিকা দেয়।"""
    windows = []
    own_hwnd = pc_agent.focus_tracker.own_hwnd

    def _callback(hwnd, lparam):
        if hwnd == own_hwnd or not _user32.IsWindowVisible(hwnd):
            return True
        length = _user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        low = title.lower()
        if not title or "jarvis" in low or low in IGNORED_WINDOW_TITLES:
            return True
        windows.append({"hwnd": int(hwnd), "title": title})
        return True

    try:
        _user32.EnumWindows(_WNDENUMPROC(_callback), 0)
    except Exception:
        pass
    return windows


def switch_to_window_by_name(query: str) -> tuple[bool, str]:
    q = query.strip().lower()
    if not q:
        return False, "কোন উইন্ডোতে যাব বলো অন্তরা।"

    alias_map = {
        "ক্রোম": "chrome",
        "ভিএস কোড": "visual studio code",
        "vscode": "visual studio code",
        "vs code": "visual studio code",
        "নোটপ্যাড": "notepad",
        "ওয়ার্ড": "word",
        "এক্সেল": "excel",
        "ফাইল": "file explorer",
        "হোয়াটসঅ্যাপ": "whatsapp",
        "ফেসবুক": "facebook",
        "ইউটিউব": "youtube",
        "চ্যাটজিপিটি": "chatgpt",
        "জেমিনি": "gemini",
    }
    q = alias_map.get(q, q)

    wins = list_open_windows()
    best_win = None
    best_score = 0.0
    for w in wins:
        t = w["title"].lower()
        if q in t:
            score = 96.0
        else:
            score = max(fuzz.partial_ratio(q, t), fuzz.ratio(q, t))
        if score > best_score:
            best_score = score
            best_win = w

    if best_win and best_score >= 68.0:
        hwnd = best_win["hwnd"]
        try:
            if _user32.IsIconic(hwnd):
                _user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            _user32.SetForegroundWindow(hwnd)
            pc_agent.focus_tracker.last_hwnd = hwnd
            pc_agent.focus_tracker.last_title = best_win["title"]
            time.sleep(0.12)
            short = best_win["title"][:45]
            return True, f"'{short}' সামনে এনেছি।"
        except Exception as e:
            return False, f"উইন্ডো সামনে আনতে সমস্যা হয়েছে: {e}"

    return False, f"খোলা উইন্ডোগুলোর মধ্যে '{query}' খুঁজে পাইনি।"


# ---- ২. স্মার্ট ফাইল হান্টার (Downloads, Desktop, Documents, Pictures) ----
def _iter_user_files(max_depth: int = 2) -> list[Path]:
    home = Path.home()
    roots = [home / "Downloads", home / "Desktop", home / "Documents", home / "Pictures"]
    skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv"}
    found: list[Path] = []

    def _walk(folder: Path, depth: int):
        if depth > max_depth or not folder.exists():
            return
        try:
            with os.scandir(folder) as it:
                for entry in it:
                    name = entry.name
                    if name.startswith(".") or name.lower() in ("desktop.ini", "thumbs.db"):
                        continue
                    if entry.is_file(follow_symlinks=False):
                        if not name.lower().endswith((".tmp", ".crdownload", ".part")):
                            found.append(Path(entry.path))
                    elif entry.is_dir(follow_symlinks=False) and depth < max_depth:
                        if name.lower() not in skip_dirs:
                            _walk(Path(entry.path), depth + 1)
        except Exception:
            pass

    for r in roots:
        _walk(r, 0)
    return found


def open_latest_download(file_type: str = "") -> tuple[bool, str]:
    dl_dir = Path.home() / "Downloads"
    if not dl_dir.exists():
        return False, "Downloads ফোল্ডার খুঁজে পাইনি।"

    allowed_exts = FILE_EXT_GROUPS.get(file_type.lower(), None)
    candidates = []
    try:
        for entry in os.scandir(dl_dir):
            if not entry.is_file():
                continue
            name = entry.name
            low = name.lower()
            if name.startswith(".") or low in ("desktop.ini",) or low.endswith((".crdownload", ".tmp", ".part")):
                continue
            if allowed_exts and Path(name).suffix.lower() not in allowed_exts:
                continue
            candidates.append((entry.stat().st_mtime, Path(entry.path)))
    except Exception as e:
        return False, f"ডাউনলোড ফোল্ডার পড়তে সমস্যা: {e}"

    if not candidates:
        return False, "ডাউনলোড ফোল্ডারে এরকম কোনো ফাইল পাইনি।"

    candidates.sort(key=lambda x: x[0], reverse=True)
    top_files = [{"name": p.name, "path": str(p), "folder": "Downloads"} for _, p in candidates[:8]]
    memory.set_file_results(file_type or "latest downloads", top_files)

    newest = top_files[0]
    try:
        os.startfile(newest["path"])
        return True, f"সর্বশেষ ডাউনলোড করা ফাইল '{newest['name'][:45]}' খুলে দিয়েছি।"
    except Exception as e:
        return False, f"ফাইলটি খুলতে সমস্যা হয়েছে: {e}"


def find_and_open_file(query: str, auto_open: bool = True) -> tuple[bool, str]:
    q = query.strip().lower()
    if not q:
        return False, "কোন ফাইলটা খুঁজব বলো অন্তরা।"

    files = _iter_user_files(max_depth=2)
    scored = []
    for p in files:
        stem = p.stem.lower()
        full = p.name.lower()
        if q in full:
            score = 96.0 if q == stem else 90.0
        else:
            score = max(fuzz.partial_ratio(q, stem), fuzz.ratio(q, full))
        if score >= 66.0:
            try:
                mtime = p.stat().st_mtime
            except Exception:
                mtime = 0.0
            scored.append((score, mtime, p))

    if not scored:
        return False, f"'{query}' নামে কোনো ফাইল Desktop, Downloads বা Documents-এ পাইনি।"

    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    results = [
        {"name": p.name, "path": str(p), "folder": p.parent.name}
        for _, _, p in scored[:8]
    ]
    memory.set_file_results(query, results)

    if auto_open and (len(results) == 1 or scored[0][0] >= 84.0):
        try:
            os.startfile(results[0]["path"])
            extra = " অন্য ফাইল চাইলে বলো ২ নম্বর ফাইলটা খোলো।" if len(results) > 1 else ""
            return True, f"'{results[0]['name'][:45]}' খুলে দিয়েছি।{extra}"
        except Exception as e:
            return False, f"ফাইলটি খুলতে সমস্যা হয়েছে: {e}"

    names = ", ".join(f"{i+1}. {r['name'][:30]}" for i, r in enumerate(results[:4]))
    return True, f"{len(results)}টি ফাইল পেয়েছি: {names}। কোন নম্বরটা খুলব বলো।"


def open_file_by_index(index_zero_based: int) -> tuple[bool, str]:
    item = memory.get_file_item(index_zero_based)
    if not item:
        return False, "মেমোরিতে ওই নম্বরের কোনো ফাইল নেই।"
    try:
        os.startfile(item["path"])
        return True, f"{index_zero_based + 1} নম্বর ফাইল '{item['name'][:45]}' খুলে দিয়েছি।"
    except Exception as e:
        return False, f"ফাইল খুলতে সমস্যা হয়েছে: {e}"


# ---- ৩. লাইভ UI X-Ray স্ক্যানার (সর্বোচ্চ ০.৫৫ সেকেন্ডের টাইম-বাজেটসহ) ----
def scan_active_ui_map(max_items: int = 32, time_budget: float = 0.55) -> str:
    """অ্যাক্টিভ উইন্ডোর বাটন/বক্স/ট্যাব স্ক্যান করে ID ও (x, y) মেমোরিতে সেভ করে।"""
    pc_agent.focus_tracker.focus_last_window()
    try:
        import uiautomation as uia
    except Exception:
        return ""

    valid_types = {
        "ButtonControl": "Btn",
        "TabItemControl": "Tab",
        "MenuItemControl": "Menu",
        "HyperlinkControl": "Link",
        "EditControl": "Input",
        "ListItemControl": "Item",
        "CheckBoxControl": "Check",
    }

    items = []
    seen = set()
    t0 = time.monotonic()
    win_title = pc_agent.focus_tracker.get_active_title()

    try:
        with uia.UIAutomationInitializerInThread():
            root = uia.GetForegroundControl()
            if not root:
                return ""
            win_title = (root.Name or win_title).strip()
            for ctrl, depth in uia.WalkControl(root, maxDepth=7):
                if len(items) >= max_items or (time.monotonic() - t0) > time_budget:
                    break
                ctype = ctrl.ControlTypeName
                if ctype not in valid_types:
                    continue
                name = (ctrl.Name or "").strip()
                if not name or len(name) > 65:
                    continue
                rect = ctrl.BoundingRectangle
                if not rect or rect.width() < 4 or rect.height() < 4:
                    continue
                key = (valid_types[ctype], name.lower())
                if key in seen:
                    continue
                seen.add(key)
                cx = int((rect.left + rect.right) / 2)
                cy = int((rect.top + rect.bottom) / 2)
                items.append({
                    "id": len(items) + 1,
                    "type": valid_types[ctype],
                    "name": name,
                    "x": cx,
                    "y": cy,
                })
    except Exception:
        return ""

    memory.set_ui_map(win_title, items)
    if not items:
        return ""
    compact = " | ".join(f"[{it['id']}:{it['type']}] {it['name']}" for it in items)
    return f"- অ্যাক্টিভ উইন্ডোর ক্লিকেবল UI ম্যাপ ({win_title[:40]}): {compact}"


def click_ui_by_id(elem_id: int) -> tuple[bool, str]:
    el = memory.get_ui_element(elem_id)
    if not el:
        return False, f"UI লিস্টে {elem_id} নম্বর বাটনটি পাওয়া যায়নি।"
    pc_agent.focus_tracker.focus_last_window()
    pyautogui.click(el["x"], el["y"])
    return True, f"'{el['name']}'-এ ক্লিক করেছি।"


# ---- ৪. সিলেক্টেড টেক্সট ক্যাপচার ও ডাইরেক্ট ওয়েব/AI পাইপলাইন ----
def grab_selected_text() -> str:
    """বর্তমান উইন্ডোতে সিলেক্ট করা লেখা চুপচাপ কপি করে পড়ে নেয়।"""
    pc_agent.focus_tracker.focus_last_window()
    pyautogui.hotkey("ctrl", "c")
    time.sleep(0.14)
    return pc_agent.get_windows_clipboard(max_chars=1200)


def open_chatgpt_with_prompt(prompt: str, profile: str = "") -> tuple[bool, str]:
    q = prompt.strip()
    if not q:
        return media_engine.open_url_smart("https://chatgpt.com", profile=profile)
    url = f"https://chatgpt.com/?q={urllib.parse.quote_plus(q)}"
    media_engine.open_url_smart(url, profile=profile)
    return True, "ChatGPT-তে প্রশ্নটি পাঠিয়ে দিয়েছি।"


def search_facebook(query: str, profile: str = "") -> tuple[bool, str]:
    q = query.strip()
    if not q:
        return media_engine.open_url_smart("https://www.facebook.com", profile=profile)
    url = f"https://www.facebook.com/search/top?q={urllib.parse.quote_plus(q)}"
    media_engine.open_url_smart(url, profile=profile)
    return True, f"ফেসবুকে '{q}' সার্চ করেছি।"