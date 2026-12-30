import ctypes
import ctypes.wintypes as wintypes
import time
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import pyautogui

import media_engine
import pc_agent
import workspace_engine
from cdp_engine import cdp
from session_memory import memory

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32

_ORIG_OPEN_URL_SMART = None
_ORIG_OPEN_YOUTUBE_BY_INDEX = None
_VISUAL_CLICK_CALLBACK = None

BROWSER_NAMES = ("chrome", "edge", "brave", "firefox", "opera")
PLAYER_HINTS = (
    "youtube", "vlc", "netflix", "prime video", "hotstar", "spotify",
    "media player", "potplayer", "mpv", "twitch", "udemy", "coursera",
    "vimeo", "facebook", "chrome", "edge", "brave",
)

DOMAIN_TITLE_HINTS = {
    "youtube.com": ("youtube",),
    "youtu.be": ("youtube",),
    "music.youtube.com": ("youtube music", "youtube"),
    "facebook.com": ("facebook",),
    "chatgpt.com": ("chatgpt",),
    "gemini.google.com": ("gemini",),
    "google.com": ("google",),
    "web.whatsapp.com": ("whatsapp",),
    "github.com": ("github",),
    "mail.google.com": ("gmail",),
}

CF_UNICODETEXT = 13
_user32.OpenClipboard.argtypes = [wintypes.HWND]
_user32.OpenClipboard.restype = wintypes.BOOL
_user32.CloseClipboard.argtypes = []
_user32.CloseClipboard.restype = wintypes.BOOL
_user32.GetClipboardData.argtypes = [wintypes.UINT]
_user32.GetClipboardData.restype = wintypes.HANDLE
_kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalLock.restype = ctypes.c_void_p
_kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalUnlock.restype = wintypes.BOOL


def get_windows_clipboard() -> str:
    text = ""
    for _ in range(3):
        if _user32.OpenClipboard(None):
            try:
                h_data = _user32.GetClipboardData(CF_UNICODETEXT)
                if h_data:
                    ptr = _kernel32.GlobalLock(h_data)
                    if ptr:
                        try:
                            text = ctypes.wstring_at(ptr)
                        finally:
                            _kernel32.GlobalUnlock(h_data)
            finally:
                _user32.CloseClipboard()
            break
        time.sleep(0.03)
    return text or ""


def register_visual_click_callback(fn):
    global _VISUAL_CLICK_CALLBACK
    _VISUAL_CLICK_CALLBACK = fn


def force_foreground_window(hwnd: int) -> bool:
    if not hwnd or not _user32.IsWindow(hwnd):
        return False

    try:
        if _user32.IsIconic(hwnd):
            _user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            time.sleep(0.08)

        fg_hwnd = _user32.GetForegroundWindow()
        if fg_hwnd == hwnd:
            return True

        cur_tid = _kernel32.GetCurrentThreadId()
        fg_tid = _user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
        tgt_tid = _user32.GetWindowThreadProcessId(hwnd, None)

        attached_fg = False
        attached_tgt = False
        try:
            if fg_tid and fg_tid != cur_tid:
                attached_fg = bool(_user32.AttachThreadInput(cur_tid, fg_tid, True))
            if tgt_tid and tgt_tid != cur_tid:
                attached_tgt = bool(_user32.AttachThreadInput(cur_tid, tgt_tid, True))

            _user32.BringWindowToTop(hwnd)
            _user32.SetForegroundWindow(hwnd)
        finally:
            if attached_tgt:
                _user32.AttachThreadInput(cur_tid, tgt_tid, False)
            if attached_fg:
                _user32.AttachThreadInput(cur_tid, fg_tid, False)

        time.sleep(0.10)
        if _user32.GetForegroundWindow() == hwnd:
            return True

        _user32.keybd_event(0x12, 0, 0, 0)
        _user32.keybd_event(0x12, 0, 2, 0)
        time.sleep(0.03)
        _user32.SetForegroundWindow(hwnd)
        time.sleep(0.12)
        return _user32.GetForegroundWindow() == hwnd
    except Exception as e:
        print("[FOCUS FORCE ERR]", e)
        return False


def _extract_domain_hints(url: str) -> tuple[str, ...]:
    try:
        host = (urlparse(url).netloc or "").lower().replace("www.", "")
    except Exception:
        host = ""
    for dom, hints in DOMAIN_TITLE_HINTS.items():
        if host == dom or host.endswith("." + dom):
            return hints
    if host:
        root = host.split(".")[0]
        if len(root) >= 3:
            return (root,)
    return ()


def _is_browser_title(title: str) -> bool:
    low = (title or "").lower()
    return any(b in low for b in BROWSER_NAMES)


def _find_matching_browser_window(domain_hints: tuple[str, ...], any_browser: bool = False) -> dict | None:
    wins = workspace_engine.list_open_windows()
    browser_wins = [w for w in wins if _is_browser_title(w["title"])]
    if not browser_wins:
        return None

    if domain_hints:
        for w in browser_wins:
            low = w["title"].lower()
            if any(h in low for h in domain_hints):
                return w

    if any_browser:
        return browser_wins[0]
    return None


def _find_active_media_window() -> dict | None:
    wins = workspace_engine.list_open_windows()
    last_hwnd = getattr(pc_agent.focus_tracker, "last_hwnd", 0)
    for w in wins:
        if w["hwnd"] == last_hwnd:
            if any(h in w["title"].lower() for h in PLAYER_HINTS):
                return w
    for priority in ("youtube", "vlc", "netflix", "prime video", "hotstar", "potplayer", "media player"):
        for w in wins:
            if priority in w["title"].lower():
                return w
    for w in wins:
        if _is_browser_title(w["title"]):
            return w
    return wins[0] if wins else None


def _detect_player_kind(title: str) -> str:
    low = (title or "").lower()
    if "youtube" in low:
        return "youtube"
    if "vlc" in low:
        return "vlc"
    if "netflix" in low or "prime video" in low or "hotstar" in low:
        return "ott"
    if _is_browser_title(low):
        return "web"
    return "generic"


def navigate_in_window(hwnd: int, url: str, new_tab: bool = False) -> bool:
    if not force_foreground_window(hwnd):
        return False

    try:
        if new_tab:
            pyautogui.hotkey("ctrl", "t")
            time.sleep(0.14)
        else:
            pyautogui.hotkey("ctrl", "l")
            time.sleep(0.12)

        pc_agent.set_windows_clipboard(url)
        time.sleep(0.08)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.08)
        pyautogui.press("enter")
        print(f"[BROWSER ENGINE] Navigated in same tab -> {url[:75]}")
        return True
    except Exception as e:
        print("[BROWSER ENGINE] Navigate error:", e)
        return False


def open_url_smart_reusing_tab(
    url: str,
    profile: str = "",
    reuse_same_site: bool = True,
    force_same_tab: bool = False,
) -> tuple[bool, str]:
    clean_url = (url or "").strip()
    if not clean_url:
        return False, "সঠিক URL পাওয়া যায়নি।"

    req_prof = (profile or "").strip().lower()
    active_prof = (memory.get_active_profile() or "").strip().lower()

    if not (req_prof and req_prof != active_prof):
        # ১. Chrome CDP চালু থাকলে সরাসরি DOM/Protocol দিয়ে সেম-ট্যাবে লোড (কোনো ক্লিপবোর্ড/হটকি লাগবে না)
        if cdp.is_available():
            if force_same_tab:
                ok_cdp, msg_cdp = cdp.navigate(clean_url, match_domain=False)
                if ok_cdp:
                    return True, msg_cdp
            elif reuse_same_site:
                ok_cdp, msg_cdp = cdp.navigate(clean_url, match_domain=True)
                if ok_cdp:
                    return True, msg_cdp

        # ২. নাহলে সাধারণ ব্রাউজার উইন্ডোতে সেম-ট্যাব রিইউজ
        if force_same_tab:
            win = _find_matching_browser_window((), any_browser=True)
            if win and navigate_in_window(win["hwnd"], clean_url, new_tab=False):
                return True, "এই ট্যাবেই পেজটি লোড করে দিয়েছি।"

        elif reuse_same_site:
            hints = _extract_domain_hints(clean_url)
            win = _find_matching_browser_window(hints, any_browser=False)
            if win and navigate_in_window(win["hwnd"], clean_url, new_tab=False):
                return True, "আগের ট্যাবেই নতুন লিংকটি চালিয়ে দিয়েছি।"

    if _ORIG_OPEN_URL_SMART is not None:
        return _ORIG_OPEN_URL_SMART(clean_url, profile=profile)
    return media_engine.open_url_smart(clean_url, profile=profile)


def control_video_player(cmd: str, seconds: int = 5, percent: int | None = None) -> tuple[bool, str]:
    """
    Universal Media Control:
    ১) Chrome CDP চালু থাকলে যেকোনো ওয়েবসাইটের HTML5 <video> সরাসরি কন্ট্রোল করে।
    ২) নাহলে VLC / YouTube / Netflix / Prime / যেকোনো প্লেয়ারে ইউনিভার্সাল কী-বোর্ড কন্ট্রোল চালায়।
    """
    win = _find_active_media_window()
    if not win:
        return False, "কোনো চালু ভিডিও বা ব্রাউজার উইন্ডো খুঁজে পাইনি।"

    if _is_browser_title(win["title"]) and cdp.is_available():
        ok_cdp, msg_cdp = cdp.control_html5_media(cmd=cmd, seconds=seconds, percent=percent)
        if ok_cdp:
            return True, msg_cdp

    if not force_foreground_window(win["hwnd"]):
        return False, "ভিডিও উইন্ডোটিকে সামনে আনা যায়নি।"

    time.sleep(0.08)
    kind = _detect_player_kind(win["title"])
    c = (cmd or "").strip().lower()

    if c in ("forward", "backward"):
        sec = max(1, min(600, int(seconds or 5)))
        is_fwd = c == "forward"

        if kind == "youtube":
            if sec <= 7:
                pyautogui.press("right" if is_fwd else "left")
            else:
                tens = sec // 10
                rem = sec % 10
                fives = 1 if rem >= 3 else 0
                key10 = "l" if is_fwd else "j"
                key5 = "right" if is_fwd else "left"
                for _ in range(min(tens, 18)):
                    pyautogui.press(key10)
                    time.sleep(0.04)
                for _ in range(fives):
                    pyautogui.press(key5)
                    time.sleep(0.04)
        elif kind == "vlc":
            arrow = "right" if is_fwd else "left"
            mins = sec // 60
            rem = sec % 60
            tens = rem // 10
            threes = max(1, round((rem % 10) / 3)) if (mins == 0 and tens == 0) else (rem % 10) // 3
            for _ in range(min(mins, 10)):
                pyautogui.hotkey("ctrl", arrow)
                time.sleep(0.04)
            for _ in range(min(tens, 6)):
                pyautogui.hotkey("alt", arrow)
                time.sleep(0.04)
            for _ in range(min(threes, 4)):
                pyautogui.hotkey("shift", arrow)
                time.sleep(0.04)
        else:
            arrow = "right" if is_fwd else "left"
            step = 10 if kind == "ott" else 5
            presses = max(1, min(15, round(sec / step)))
            for _ in range(presses):
                pyautogui.press(arrow)
                time.sleep(0.05)

        dir_bn = "সামনে" if is_fwd else "পেছনে"
        return True, f"ভিডিও {sec} সেকেন্ড {dir_bn} নিয়ে গেছি।"

    if c == "play_pause":
        pyautogui.press("k" if kind == "youtube" else "space")
        return True, "প্লে/পজ করে দিয়েছি।"

    if c == "fullscreen":
        pyautogui.press("f")
        return True, "ফুলস্ক্রিন টগল করে দিয়েছি।"

    if c == "theater":
        pyautogui.press("t")
        return True, "থিয়েটার মোড বদলে দিয়েছি।"

    if c == "miniplayer":
        pyautogui.press("i")
        return True, "মিনিপ্লেয়ার টগল করেছি।"

    if c == "captions":
        pyautogui.press("c" if kind != "vlc" else "v")
        return True, "সাবটাইটেল টগল করে দিয়েছি।"

    if c == "mute":
        pyautogui.press("m")
        return True, "সাউন্ড মিউট/আনমিউট করেছি।"

    if c == "speed_up":
        if kind == "vlc":
            pyautogui.press("]")
        else:
            pyautogui.hotkey("shift", ".")
        return True, "প্লেব্যাক স্পিড বাড়িয়ে দিয়েছি।"

    if c == "speed_down":
        if kind == "vlc":
            pyautogui.press("[")
        else:
            pyautogui.hotkey("shift", ",")
        return True, "প্লেব্যাক স্পিড কমিয়ে দিয়েছি।"

    if c == "next_video":
        if kind == "vlc":
            pyautogui.press("n")
        else:
            pyautogui.hotkey("shift", "n")
        return True, "পরের ভিডিওতে চলে গেছি।"

    if c == "prev_video":
        if kind == "vlc":
            pyautogui.press("p")
        else:
            pyautogui.hotkey("shift", "p")
        return True, "আগের ভিডিওতে ফিরে গেছি।"

    if c == "next_chapter":
        pyautogui.hotkey("ctrl", "right")
        return True, "পরের চ্যাপ্টারে গেছি।"

    if c == "prev_chapter":
        pyautogui.hotkey("ctrl", "left")
        return True, "আগের চ্যাপ্টারে গেছি।"

    if c == "restart":
        pyautogui.press("0" if kind == "youtube" else "home")
        return True, "ভিডিওর একদম শুরুতে নিয়ে গেছি।"

    if c == "percent" and percent is not None:
        p = max(0, min(90, int(percent)))
        digit = str(min(9, max(0, round(p / 10))))
        pyautogui.press(digit)
        return True, f"ভিডিওর প্রায় {int(digit)*10}% জায়গায় চলে গেছি।"

    return False, f"অজানা ভিডিও কন্ট্রোল '{c}'।"


def seek_to_timestamp(hours: int = 0, minutes: int = 0, seconds: int = 0) -> tuple[bool, str]:
    """
    যেকোনো ওয়েবসাইটে Chrome CDP থাকলে পেজ রিলোড না করেই ঠিক hh:mm:ss-এ চলে যায়!
    CDP না থাকলে VLC বা YouTube URL ব্যাকআপ ব্যবহার করে।
    """
    total_sec = max(0, int(hours or 0) * 3600 + int(minutes or 0) * 60 + int(seconds or 0))
    win = _find_active_media_window()
    if not win:
        return False, "কোনো চালু ভিডিও উইন্ডো খুঁজে পাইনি।"

    if _is_browser_title(win["title"]) and cdp.is_available():
        ok_cdp, msg_cdp = cdp.control_html5_media(cmd="seek_abs", timestamp_sec=total_sec)
        if ok_cdp:
            return True, msg_cdp

    if not force_foreground_window(win["hwnd"]):
        return False, "ভিডিও উইন্ডোটিকে সামনে আনা যায়নি।"

    kind = _detect_player_kind(win["title"])
    hh, rem = divmod(total_sec, 3600)
    mm, ss = divmod(rem, 60)
    time_label = f"{hh}:{mm:02d}:{ss:02d}" if hh else f"{mm}:{ss:02d}"

    if kind == "vlc":
        pyautogui.hotkey("ctrl", "t")
        time.sleep(0.18)
        pyautogui.typewrite(f"{hh:02d}{mm:02d}{ss:02d}", interval=0.03)
        time.sleep(0.06)
        pyautogui.press("enter")
        return True, f"VLC ভিডিও {time_label}-এ নিয়ে গেছি।"

    if _is_browser_title(win["title"]):
        old_clip = get_windows_clipboard()
        try:
            pc_agent.set_windows_clipboard("")
            time.sleep(0.04)
            pyautogui.hotkey("ctrl", "l")
            time.sleep(0.12)
            pyautogui.hotkey("ctrl", "c")
            time.sleep(0.12)
            cur_url = get_windows_clipboard().strip()

            parsed = urlparse(cur_url)
            host = (parsed.netloc or "").lower()
            if ("youtube.com" in host or "youtu.be" in host) and ("/shorts/" not in parsed.path.lower()):
                q_params = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k.lower() != "t"]
                q_params.append(("t", f"{total_sec}s"))
                new_url = urlunparse(parsed._replace(query=urlencode(q_params)))
                pc_agent.set_windows_clipboard(new_url)
                time.sleep(0.06)
                pyautogui.hotkey("ctrl", "v")
                time.sleep(0.06)
                pyautogui.press("enter")
                print(f"[BROWSER SEEK] YouTube URL jump -> {time_label}")
                return True, f"ভিডিওটা ঠিক {time_label}-এ নিয়ে গেছি।"
            else:
                pyautogui.press("escape")
                return False, "এই ওয়েবসাইটে নির্দিষ্ট মিনিটে জাম্প করতে 'CDP মোডে Chrome খোলো' বলো—তাহলে যেকোনো সাইটের ভিডিওতে রিলোড ছাড়াই জাম্প করা যাবে।"
        finally:
            if old_clip:
                time.sleep(0.18)
                pc_agent.set_windows_clipboard(old_clip)

    return False, "এই প্লেয়ারে সরাসরি নির্দিষ্ট টাইমস্ট্যাম্প জাম্প সাপোর্ট পাওয়া যায়নি।"


def _ordinal_en(n: int) -> str:
    if 10 <= (n % 100) <= 20:
        return f"{n}th"
    return f"{n}{({1: 'st', 2: 'nd', 3: 'rd'}).get(n % 10, 'th')}"


def open_youtube_index_smart(idx: int) -> tuple[bool, str]:
    n = max(1, int(idx) + 1)
    if callable(_VISUAL_CLICK_CALLBACK):
        desc = f"{_ordinal_en(n)} video thumbnail in the main content grid (Row 1 left-to-right, then Row 2)"
        return _VISUAL_CLICK_CALLBACK(desc, "left")
    if _ORIG_OPEN_YOUTUBE_BY_INDEX is not None:
        return _ORIG_OPEN_YOUTUBE_BY_INDEX(idx)
    return False, "স্ক্রিনে ওই নম্বরের ভিডিওটি খুঁজে পাইনি।"


def install_smart_tab_hook():
    global _ORIG_OPEN_URL_SMART, _ORIG_OPEN_YOUTUBE_BY_INDEX
    if _ORIG_OPEN_URL_SMART is not None:
        return

    _ORIG_OPEN_URL_SMART = media_engine.open_url_smart
    _ORIG_OPEN_YOUTUBE_BY_INDEX = getattr(media_engine, "open_youtube_by_index", None)

    def _hooked_open_url(url: str, profile: str = "", *args, **kwargs):
        return open_url_smart_reusing_tab(url, profile=profile, reuse_same_site=True, force_same_tab=False)

    media_engine.open_url_smart = _hooked_open_url
    if _ORIG_OPEN_YOUTUBE_BY_INDEX is not None:
        media_engine.open_youtube_by_index = open_youtube_index_smart

    orig_focus = getattr(pc_agent.focus_tracker, "focus_last_window", None)

    def _strong_focus_last_window():
        hwnd = getattr(pc_agent.focus_tracker, "last_hwnd", 0)
        if hwnd and force_foreground_window(hwnd):
            return True
        if callable(orig_focus):
            return orig_focus()
        return False

    pc_agent.focus_tracker.focus_last_window = _strong_focus_last_window
    print("[JARVIS BROWSER] Universal CDP + Same-Tab + Media Engine ONLINE.")