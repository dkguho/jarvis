import ctypes
import ctypes.wintypes as wintypes
import datetime
import json
import os
import subprocess
import time
import urllib.parse
import webbrowser
from pathlib import Path

import psutil
import pyautogui
from rapidfuzz import fuzz

pyautogui.FAILSAFE = False

BASE_DIR = Path(__file__).resolve().parent
ALIASES_FILE = BASE_DIR / "profile_aliases.json"

try:
    import pynvml
    pynvml.nvmlInit()
    GPU_HANDLE = pynvml.nvmlDeviceGetHandleByIndex(0)
    HAS_GPU = True
except Exception:
    GPU_HANDLE = None
    HAS_GPU = False


def set_dpi_awareness():
    """Windows 11-এর ১২৫%/১৫০% ডিসপ্লে স্কেলিংয়ে ক্লিক ও স্ক্রিনশট যেন নিখুঁত থাকে।"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


# ---- Windows Unicode Clipboard (বাংলা ইউনিকোড ১০০% নির্ভুল) ----
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32
_kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
_kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
_kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalLock.restype = ctypes.c_void_p
_kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
_user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
_user32.SetClipboardData.restype = wintypes.HANDLE
_user32.GetClipboardData.argtypes = [wintypes.UINT]
_user32.GetClipboardData.restype = wintypes.HANDLE


def set_windows_clipboard(text: str) -> bool:
    if not text:
        return False
    encoded = text.encode("utf-16-le") + b"\x00\x00"
    for _ in range(3):
        if _user32.OpenClipboard(None):
            try:
                _user32.EmptyClipboard()
                h_mem = _kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
                if not h_mem:
                    return False
                ptr = _kernel32.GlobalLock(h_mem)
                if not ptr:
                    return False
                ctypes.memmove(ptr, encoded, len(encoded))
                _kernel32.GlobalUnlock(h_mem)
                _user32.SetClipboardData(CF_UNICODETEXT, h_mem)
                return True
            finally:
                _user32.CloseClipboard()
        time.sleep(0.05)
    return False


def get_windows_clipboard(max_chars: int = 400) -> str:
    if not _user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return ""
    if not _user32.OpenClipboard(None):
        return ""
    try:
        handle = _user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = _kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            text = ctypes.wstring_at(ptr)
            return text[:max_chars].strip()
        finally:
            _kernel32.GlobalUnlock(handle)
    except Exception:
        return ""
    finally:
        _user32.CloseClipboard()


# ---- অ্যাক্টিভ উইন্ডো ট্র্যাকার (HUD-এ ক্লিক করলেও আগের অ্যাপ মনে রাখবে) ----
class WindowFocusTracker:
    def __init__(self):
        self.own_hwnd = 0
        self.last_hwnd = 0
        self.last_title = ""

    def set_own_hwnd(self, hwnd: int):
        self.own_hwnd = int(hwnd or 0)

    def _get_title(self, hwnd: int) -> str:
        if not hwnd:
            return ""
        length = _user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value.strip()

    def poll(self):
        hwnd = _user32.GetForegroundWindow()
        if not hwnd or hwnd == self.own_hwnd:
            return
        title = self._get_title(hwnd)
        if not title or "JARVIS" in title.upper():
            return
        if _user32.IsWindowVisible(hwnd):
            self.last_hwnd = hwnd
            self.last_title = title

    def focus_last_window(self) -> bool:
        if self.last_hwnd and _user32.IsWindow(self.last_hwnd):
            try:
                if _user32.IsIconic(self.last_hwnd):
                    _user32.ShowWindow(self.last_hwnd, 9)  # SW_RESTORE
                _user32.SetForegroundWindow(self.last_hwnd)
                time.sleep(0.14)
                return True
            except Exception:
                return False
        return False

    def get_active_title(self) -> str:
        self.poll()
        return self.last_title or "Desktop"


focus_tracker = WindowFocusTracker()


# ---- ডাইনামিক Chrome Profile স্ক্যানার (যেকোনো ৭–৮+ প্রোফাইল নিজেই চিনবে) ----
def load_profile_aliases() -> dict:
    if ALIASES_FILE.exists():
        try:
            return json.loads(ALIASES_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_profile_alias(alias: str, profile_dir: str):
    data = load_profile_aliases()
    data[alias.strip().lower()] = profile_dir
    ALIASES_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def find_chrome_exe() -> str:
    candidates = [
        Path(os.environ.get("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
    ]
    for p in candidates:
        if p.exists():
            return str(p)
    return "chrome"


def discover_chrome_profiles() -> list[dict]:
    local_state = (
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Google/Chrome/User Data/Local State"
    )
    if not local_state.exists():
        return []
    try:
        data = json.loads(local_state.read_text(encoding="utf-8"))
        info_cache = data.get("profile", {}).get("info_cache", {})
    except Exception:
        return []

    aliases = load_profile_aliases()
    reverse_aliases = {}
    for al, pdir in aliases.items():
        reverse_aliases.setdefault(pdir, []).append(al)

    profiles = []
    for pdir, meta in info_cache.items():
        name = str(meta.get("name", "")).strip()
        gaia = str(meta.get("gaia_name", "")).strip()
        email = str(meta.get("user_name", "")).strip()
        email_prefix = email.split("@")[0] if "@" in email else email
        my_aliases = reverse_aliases.get(pdir, [])
        display = name or gaia or email_prefix or pdir
        search_terms = [
            t.lower()
            for t in [name, gaia, email, email_prefix, pdir, *my_aliases]
            if t
        ]
        profiles.append({
            "dir": pdir,
            "display": display,
            "name": name,
            "gaia": gaia,
            "email": email,
            "aliases": my_aliases,
            "search_terms": search_terms,
        })
    return profiles


def match_chrome_profile(query: str) -> dict | None:
    q = query.strip().lower()
    if not q:
        return None
    profiles = discover_chrome_profiles()
    if not profiles:
        return None

    # ১) সরাসরি বা সাবস্ট্রিং ম্যাচ
    for prof in profiles:
        for term in prof["search_terms"]:
            if q == term or (len(q) >= 2 and q in term):
                return prof

    # ২) Fuzzy ম্যাচ (ভয়েসে সামান্য বানান এদিক-ওদিক হলে)
    best_prof = None
    best_score = 0.0
    for prof in profiles:
        for term in prof["search_terms"]:
            score = max(fuzz.ratio(q, term), fuzz.partial_ratio(q, term))
            if score > best_score:
                best_score = score
                best_prof = prof
    return best_prof if best_score >= 68 else None


def open_chrome_profile(profile_query: str, url: str = "") -> tuple[bool, str]:
    prof = match_chrome_profile(profile_query)
    if not prof:
        profs = discover_chrome_profiles()
        names = ", ".join(p["display"] for p in profs[:8]) if profs else "কোনো প্রোফাইল পাওয়া যায়নি"
        return False, f"'{profile_query}' নামে কোনো Chrome প্রোফাইল পাইনি। পাওয়া প্রোফাইলগুলো হলো: {names}।"

    chrome_exe = find_chrome_exe()
    cmd = [chrome_exe, f'--profile-directory={prof["dir"]}']
    if url:
        cmd.append(url)
    try:
        if chrome_exe == "chrome":
            shell_cmd = ["cmd", "/c", "start", "", "chrome", f'--profile-directory={prof["dir"]}']
            if url:
                shell_cmd.append(url)
            subprocess.Popen(shell_cmd, shell=False)
        else:
            subprocess.Popen(cmd, shell=False)
        if url:
            return True, f"{prof['display']} প্রোফাইলে সাইটটি খুলে দিয়েছি।"
        return True, f"{prof['display']} প্রোফাইলে Chrome খুলে দিয়েছি।"
    except Exception as e:
        return False, f"Chrome খুলতে সমস্যা হয়েছে: {e}"


# ---- ডাইনামিক ওয়েবসাইট ও Start Menu অ্যাপ স্ক্যানার ----
SITE_SHORTCUTS = {
    "facebook": "https://www.facebook.com",
    "ফেসবুক": "https://www.facebook.com",
    "fb": "https://www.facebook.com",
    "youtube": "https://www.youtube.com",
    "ইউটিউব": "https://www.youtube.com",
    "yt": "https://www.youtube.com",
    "chatgpt": "https://chatgpt.com",
    "চ্যাটজিপিটি": "https://chatgpt.com",
    "gpt": "https://chatgpt.com",
    "gemini": "https://gemini.google.com",
    "জেমিনি": "https://gemini.google.com",
    "google": "https://www.google.com",
    "গুগল": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "জিমেইল": "https://mail.google.com",
    "mail": "https://mail.google.com",
    "whatsapp": "https://web.whatsapp.com",
    "হোয়াটসঅ্যাপ": "https://web.whatsapp.com",
    "instagram": "https://www.instagram.com",
    "ইনস্টাগ্রাম": "https://www.instagram.com",
    "github": "https://github.com",
    "গিটহাব": "https://github.com",
    "linkedin": "https://www.linkedin.com",
    "netflix": "https://www.netflix.com",
    "drive": "https://drive.google.com",
    "গুগল ড্রাইভ": "https://drive.google.com",
    "canva": "https://www.canva.com",
    "ক্যানভা": "https://www.canva.com",
    "wikipedia": "https://bn.wikipedia.org",
}

BUILTIN_APPS = {
    "chrome": ("start", "chrome"),
    "ক্রোম": ("start", "chrome"),
    "google chrome": ("start", "chrome"),
    "edge": ("start", "msedge"),
    "notepad": ("exe", "notepad.exe"),
    "নোটপ্যাড": ("exe", "notepad.exe"),
    "calculator": ("exe", "calc.exe"),
    "ক্যালকুলেটর": ("exe", "calc.exe"),
    "calc": ("exe", "calc.exe"),
    "explorer": ("exe", "explorer.exe"),
    "file explorer": ("exe", "explorer.exe"),
    "ফাইল এক্সপ্লোরার": ("exe", "explorer.exe"),
    "vscode": ("start", "code"),
    "vs code": ("start", "code"),
    "paint": ("exe", "mspaint.exe"),
    "settings": ("uri", "ms-settings:"),
    "সেটিংস": ("uri", "ms-settings:"),
    "task manager": ("exe", "taskmgr.exe"),
    "cmd": ("exe", "cmd.exe"),
    "powershell": ("exe", "powershell.exe"),
    "snipping tool": ("uri", "ms-screenclip:"),
    "camera": ("uri", "microsoft.windows.camera:"),
    "ক্যামেরা": ("uri", "microsoft.windows.camera:"),
    "clock": ("uri", "ms-clock:"),
    "calendar": ("uri", "outlookcal:"),
    "spotify": ("uri", "spotify:"),
    "word": ("start", "winword"),
    "excel": ("start", "excel"),
    "powerpoint": ("start", "powerpnt"),
}

_START_MENU_CACHE: dict[str, str] | None = None


def get_installed_start_apps() -> dict[str, str]:
    global _START_MENU_CACHE
    if _START_MENU_CACHE is not None:
        return _START_MENU_CACHE
    found = {}
    roots = [
        Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
        Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
    ]
    for root in roots:
        if not root.exists():
            continue
        for lnk in root.rglob("*.lnk"):
            name = lnk.stem.strip().lower()
            if "uninstall" in name or "readme" in name or "help" in name:
                continue
            found.setdefault(name, str(lnk))
    _START_MENU_CACHE = found
    return found


def resolve_site_url(site: str) -> str | None:
    low = site.strip().lower()
    if low in SITE_SHORTCUTS:
        return SITE_SHORTCUTS[low]
    for k, v in SITE_SHORTCUTS.items():
        if fuzz.ratio(low, k) >= 84:
            return v
    if low.startswith("http://") or low.startswith("https://"):
        return site.strip()
    if "." in low and " " not in low and len(low) >= 4:
        return "https://" + low
    return None


def open_website(site: str, profile_query: str = "") -> tuple[bool, str]:
    url = resolve_site_url(site)
    if not url:
        clean = site.strip().replace(" ", "")
        url = f"https://{clean}.com"
    if profile_query:
        return open_chrome_profile(profile_query, url=url)
    webbrowser.open(url)
    return True, f"{site} খুলে দিয়েছি।"


def search_web(query: str, platform: str = "google", profile_query: str = "") -> tuple[bool, str]:
    q = query.strip()
    if not q:
        return False, "কী সার্চ করতে হবে বলো অন্তরা।"
    encoded = urllib.parse.quote_plus(q)
    if platform == "youtube":
        url = f"https://www.youtube.com/results?search_query={encoded}"
        label = "ইউটিউবে"
    else:
        url = f"https://www.google.com/search?q={encoded}"
        label = "গুগলে"
    if profile_query:
        ok, msg = open_chrome_profile(profile_query, url=url)
        return ok, msg if not ok else f"{label} '{q}' সার্চ করে দিয়েছি।"
    webbrowser.open(url)
    return True, f"{label} '{q}' সার্চ করে দিয়েছি।"


def open_any_application(app_query: str) -> tuple[bool, str]:
    q = app_query.strip().lower()
    if not q:
        return False, "কোন অ্যাপ খুলব বলো।"

    # ১) আগে জনপ্রিয় ওয়েবসাইট হলে সরাসরি সাইট খুলবে
    site_url = resolve_site_url(q)
    if site_url:
        webbrowser.open(site_url)
        return True, f"{app_query} খুলে দিয়েছি।"

    # ২) বিল্ট-ইন Windows অ্যাপ চেক
    entry = BUILTIN_APPS.get(q)
    if not entry:
        best_k, best_s = None, 0.0
        for k in BUILTIN_APPS:
            s = fuzz.ratio(q, k)
            if s > best_s:
                best_s, best_k = s, k
        if best_k and best_s >= 80:
            entry = BUILTIN_APPS[best_k]

    if entry:
        kind, target = entry
        try:
            if kind == "uri":
                os.startfile(target)
            elif kind == "exe":
                subprocess.Popen([target], shell=False)
            else:
                subprocess.Popen(["cmd", "/c", "start", "", target], shell=False)
            return True, f"{app_query} খুলে দিয়েছি।"
        except Exception as e:
            return False, f"{app_query} খুলতে সমস্যা হয়েছে: {e}"

    # ৩) ডাইনামিক Start Menu স্ক্যান (ল্যাপটপের যেকোনো ইনস্টল্ড অ্যাপ)
    installed = get_installed_start_apps()
    best_name, best_path, best_score = None, None, 0.0
    for name, path in installed.items():
        score = max(fuzz.ratio(q, name), fuzz.partial_ratio(q, name) if len(q) >= 4 else 0)
        if score > best_score:
            best_score, best_name, best_path = score, name, path

    if best_path and best_score >= 76:
        try:
            os.startfile(best_path)
            return True, f"{best_name.title()} খুলে দিয়েছি।"
        except Exception as e:
            return False, f"{best_name} খুলতে সমস্যা হয়েছে: {e}"

    return False, f"'{app_query}' নামের কোনো অ্যাপ ল্যাপটপে খুঁজে পাইনি।"


def open_user_folder(folder_key: str) -> tuple[bool, str]:
    home = Path.home()
    folder_map = {
        "downloads": home / "Downloads",
        "desktop": home / "Desktop",
        "documents": home / "Documents",
        "pictures": home / "Pictures",
        "music": home / "Music",
        "videos": home / "Videos",
    }
    target = folder_map.get(folder_key.lower())
    if target and target.exists():
        os.startfile(str(target))
        return True, f"{folder_key.title()} ফোল্ডার খুলে দিয়েছি।"
    return False, "ফোল্ডারটি খুঁজে পাওয়া যায়নি।"


# ---- সঠিক ভলিউম (%) ও ব্রাইটনেস (%) ----
def set_exact_volume(percent: int) -> tuple[bool, str]:
    percent = max(0, min(100, int(percent)))
    try:
        import comtypes
        from ctypes import POINTER, cast
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

        comtypes.CoInitialize()
        try:
            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = cast(interface, POINTER(IAudioEndpointVolume))
            volume.SetMasterVolumeLevelScalar(percent / 100.0, None)
            return True, f"ভলিউম {percent} পার্সেন্ট করে দিয়েছি।"
        finally:
            comtypes.CoUninitialize()
    except Exception:
        # ফলব্যাক: কী-প্রেস
        steps = percent // 2
        for _ in range(50):
            pyautogui.press("volumedown")
        for _ in range(steps):
            pyautogui.press("volumeup")
        return True, f"ভলিউম প্রায় {percent} পার্সেন্ট করে দিয়েছি।"


def media_or_volume_action(action: str, steps: int = 5) -> tuple[bool, str]:
    steps = max(1, min(int(steps or 5), 15))
    key_map = {
        "volume_up": ("volumeup", steps, "ভলিউম বাড়িয়ে দিয়েছি।"),
        "volume_down": ("volumedown", steps, "ভলিউম কমিয়ে দিয়েছি।"),
        "mute": ("volumemute", 1, "সাউন্ড মিউট টগল করেছি।"),
        "play_pause": ("playpause", 1, "মিডিয়া প্লে পজ করেছি।"),
        "next_track": ("nexttrack", 1, "পরের ট্র্যাকে গেছি।"),
        "prev_track": ("prevtrack", 1, "আগের ট্র্যাকে ফিরেছি।"),
    }
    if action not in key_map:
        return False, "অজানা মিডিয়া কমান্ড।"
    key, count, msg = key_map[action]
    for _ in range(count):
        pyautogui.press(key)
    return True, msg


def set_brightness(value: int, relative: bool = False) -> tuple[bool, str]:
    try:
        import screen_brightness_control as sbc
        if relative:
            cur_list = sbc.get_brightness(display=0)
            cur = cur_list[0] if isinstance(cur_list, list) and cur_list else 50
            target = max(5, min(100, int(cur) + int(value)))
        else:
            target = max(5, min(100, int(value)))
        sbc.set_brightness(target, display=0)
        return True, f"ব্রাইটনেস {target} পার্সেন্ট করে দিয়েছি।"
    except Exception as e:
        return False, f"ব্রাইটনেস বদলানো যায়নি: {e}"


# ---- বাংলা/ইংরেজি ভয়েস টাইপিং ও শর্টকাট (আগের উইন্ডোতে ফোকাস করে) ----
def send_hotkey_to_target(*keys) -> bool:
    focus_tracker.focus_last_window()
    pyautogui.hotkey(*keys)
    return True


def press_key_on_target(key: str) -> bool:
    focus_tracker.focus_last_window()
    pyautogui.press(key)
    return True


def scroll_target(amount: int) -> bool:
    focus_tracker.focus_last_window()
    pyautogui.scroll(amount)
    return True


def type_unicode_into_target(text: str) -> tuple[bool, str]:
    if not text.strip():
        return False, "কী টাইপ করব বলো।"
    focus_tracker.focus_last_window()
    if set_windows_clipboard(text):
        time.sleep(0.06)
        pyautogui.hotkey("ctrl", "v")
        return True, "টাইপ করে দিয়েছি।"
    return False, "ক্লিপবোর্ড অ্যাক্সেস করতে সমস্যা হয়েছে।"


# ---- Windows UI Automation (অ্যাক্টিভ উইন্ডোর বাটন দেখা ও ক্লিক করা) ----
def inspect_active_window_controls(max_items: int = 35) -> str:
    focus_tracker.focus_last_window()
    try:
        import uiautomation as uia
    except Exception:
        return "uiautomation ইনস্টল করা নেই।"

    valid_types = {
        "ButtonControl",
        "TabItemControl",
        "MenuItemControl",
        "HyperlinkControl",
        "EditControl",
        "ListItemControl",
        "CheckBoxControl",
    }
    found = []
    seen = set()
    try:
        with uia.UIAutomationInitializerInThread():
            root = uia.GetForegroundControl()
            if not root:
                return "কোনো অ্যাক্টিভ উইন্ডো পাওয়া যায়নি।"
            win_title = root.Name or focus_tracker.get_active_title()
            for ctrl, depth in uia.WalkControl(root, maxDepth=6):
                if len(found) >= max_items:
                    break
                ctype = ctrl.ControlTypeName
                if ctype not in valid_types:
                    continue
                name = (ctrl.Name or "").strip()
                if not name or len(name) > 80:
                    continue
                key = (ctype, name.lower())
                if key in seen:
                    continue
                seen.add(key)
                found.append(f"[{ctype.replace('Control', '')}] {name}")
        if not found:
            return f"উইন্ডো '{win_title}'-এ কোনো স্পষ্ট বাটন পাওয়া যায়নি।"
        return f"অ্যাক্টিভ উইন্ডো: {win_title}\nদৃশ্যমান বাটন/অংশ:\n" + "\n".join(found)
    except Exception as e:
        return f"উইন্ডো স্ক্যানে সমস্যা: {e}"


def click_ui_element(target_name: str) -> tuple[bool, str]:
    q = target_name.strip().lower()
    if not q:
        return False, "কোন বাটনে ক্লিক করব বলো।"
    focus_tracker.focus_last_window()
    try:
        import uiautomation as uia
    except Exception:
        return False, "uiautomation ইনস্টল করা নেই।"

    valid_types = {
        "ButtonControl",
        "TabItemControl",
        "MenuItemControl",
        "HyperlinkControl",
        "EditControl",
        "ListItemControl",
        "CheckBoxControl",
        "TextControl",
    }
    best_ctrl = None
    best_name = ""
    best_score = 0.0
    try:
        with uia.UIAutomationInitializerInThread():
            root = uia.GetForegroundControl()
            if not root:
                return False, "কোনো অ্যাক্টিভ উইন্ডো পাওয়া যায়নি।"
            for ctrl, depth in uia.WalkControl(root, maxDepth=7):
                if ctrl.ControlTypeName not in valid_types:
                    continue
                name = (ctrl.Name or "").strip()
                if not name:
                    continue
                low = name.lower()
                if q == low:
                    score = 100.0
                elif q in low:
                    score = 92.0
                else:
                    score = fuzz.partial_ratio(q, low)
                if score > best_score:
                    rect = ctrl.BoundingRectangle
                    if rect and rect.width() > 2 and rect.height() > 2:
                        best_score = score
                        best_ctrl = ctrl
                        best_name = name
                if best_score >= 99.0:
                    break

            if best_ctrl is not None and best_score >= 72.0:
                rect = best_ctrl.BoundingRectangle
                cx = int((rect.left + rect.right) / 2)
                cy = int((rect.top + rect.bottom) / 2)
                pyautogui.click(cx, cy)
                return True, f"'{best_name}'-এ ক্লিক করেছি।"
        return False, f"স্ক্রিনে '{target_name}' নামের কোনো বাটন খুঁজে পাইনি।"
    except Exception as e:
        return False, f"ক্লিক করতে সমস্যা হয়েছে: {e}"


# ---- সিস্টেম ইনফো ও সাইলেন্ট কনটেক্সট ----
def get_system_info_text() -> str:
    now_str = datetime.datetime.now().strftime("%I:%M %p, %d %B %Y")
    cpu = int(psutil.cpu_percent(interval=0.15))
    ram = int(psutil.virtual_memory().percent)
    batt = psutil.sensors_battery()
    if batt:
        plug = "চার্জে লাগানো" if batt.power_plugged else "ব্যাটারিতে চলছে"
        batt_str = f"{int(batt.percent)}% ({plug})"
    else:
        batt_str = "পাওয়া যায়নি"
    gpu_str = "তথ্য নেই"
    if HAS_GPU and GPU_HANDLE is not None:
        try:
            temp = pynvml.nvmlDeviceGetTemperature(GPU_HANDLE, pynvml.NVML_TEMPERATURE_GPU)
            mem = pynvml.nvmlDeviceGetMemoryInfo(GPU_HANDLE)
            gpu_str = f"RTX 4050 তাপমাত্রা {temp}°C, VRAM {mem.used / (1024**3):.1f}/{mem.total / (1024**3):.1f} GB"
        except Exception:
            pass
    return f"সময়: {now_str} | ব্যাটারি: {batt_str} | CPU: {cpu}% | RAM: {ram}% | {gpu_str}"


def get_live_context_summary() -> str:
    """API-তে পাঠানোর আগে ০.০৫ সেকেন্ডে ল্যাপটপের বর্তমান অবস্থা সংগ্রহ করে।"""
    now_str = datetime.datetime.now().strftime("%I:%M %p, %d %B %Y")
    active_win = focus_tracker.get_active_title()
    profiles = discover_chrome_profiles()
    prof_list = ", ".join(
        f"{p['display']} ({p['email']})" if p["email"] else p["display"]
        for p in profiles[:12]
    ) or "কোনো প্রোফাইল পাওয়া যায়নি"
    clip = get_windows_clipboard(max_chars=260).replace("\n", " ")
    clip_line = f"\n- ক্লিপবোর্ডে কপি করা লেখা: \"{clip}\"" if clip else ""
    return (
        f"[লাইভ ল্যাপটপ কনটেক্সট]\n"
        f"- বর্তমান সময়: {now_str}\n"
        f"- অ্যাক্টিভ উইন্ডো: {active_win}\n"
        f"- পাওয়া Chrome প্রোফাইলসমূহ: {prof_list}{clip_line}"
    )