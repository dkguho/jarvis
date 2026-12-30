import ctypes
import datetime
import re
import threading

import media_engine
import pc_agent
import workspace_engine
from session_memory import memory

BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

# প্রশ্ন, AI বিশ্লেষণ, ওয়েব/অ্যাপ মাল্টি-স্টেপ কাজ বা মিডিয়া সিক — সব সরাসরি AI Brain-এ যাবে
QUESTION_BLOCKERS = (
    "কেন", "কীভাবে", "কিভাবে", "ব্যাখ্যা", "পার্থক্য", "অনুবাদ", "ট্রান্সলেট",
    "সামারি", "সংক্ষেপ", "সারাংশ", "মূল কথা", "পড়ে বলো", "পড়ে শোনাও", "পড়ে দাও", "ভেতরে কী",
    "ইমেইল লেখ", "রিপ্লাই লেখ", "রিপ্লাই দাও", "কোড লেখ",
    "মানে কী", "মানে কি", "লিরিক্স", "lyrics", "কে লিখেছে", "কে গেয়েছে", "ইতিহাস",
    "সিলেক্ট করা", "selected text",
    "আবহাওয়া", "ওয়েদার", "বৃষ্টি", "তাপমাত্রা", "গরম কেমন", "ঠান্ডা কেমন", "weather", "rain", "temperature",
    "খবর", "নিউজ", "news", "স্কোর", "score", "ডলার", "রেট", "দাম কত", "লাইভ",
    "মনে রাখো", "মনে রেখো", "ভুলে যাও", "আমার সম্পর্কে", "কী কী জানো", "remember", "forget",
    "চোখে লাগছে", "চোখ জ্বলছে", "কান ঝালাপালা", "ভালো লাগছে না", "মন খারাপ", "বোর লাগছে", "ক্লান্ত",
    "why ", "how to", "how do", "explain", "translate", "summarize", "summary", "read the",
    "write a", "difference", "what is", "who is", "who sang",
)

# এই শব্দগুলো থাকলে সাধারণ 'খোলো/চালু করো' দিয়ে লোকাল অ্যাপ লঞ্চার চালানো যাবে না—AI/Vision এজেন্ট হ্যান্ডল করবে
COMPLEX_INTENT_BLOCKERS = (
    "ভিডিও", "গান", "থাম্বনেইল", "বাটন", "আইকন", "চ্যাট", "মেইল", "ইমেইল", "পোস্ট", "কমেন্ট",
    "সার্চ", "খোঁজ", "খুঁজ", "লিখে", "টাইপ", "ক্লিক", "চাপো", "সিলেক্ট", "বক্স", "পপআপ",
    "সেকেন্ড", "মিনিট", "ঘণ্টা", "স্পিড", "সাবটাইটেল", "ফুলস্ক্রিন", "থিয়েটার",
    "প্রথম", "দ্বিতীয়", "তৃতীয়", "চতুর্থ", "পঞ্চম", "নম্বর", "নাম্বার", "বাম", "ডান", "ওপরের", "নিচের",
    "video", "song", "search", "find", "click", "type", "mail", "chat", "button", "second", "minute",
    "1st", "2nd", "3rd", "4th", "first", "second", "third",
)

OPEN_VERBS = (
    "খোলো", "খুলো", "খুলে দাও", "খুল", "চালু করো", "চালু কর", "ওপেন করো", "ওপেন কর",
    "ওপেন", "open", "launch",
)


def normalize_numbers(text: str) -> str:
    return text.translate(BN_DIGITS)


def extract_number(text: str) -> int | None:
    t = normalize_numbers(text)
    m = re.search(r"\b(\d{1,3})\b", t)
    return int(m.group(1)) if m else None


def has_any(text: str, words: tuple[str, ...]) -> bool:
    return any(w in text for w in words)


def route_local_command(
    raw_text: str,
    on_timer_done=None,
    ask_confirm=None,
    take_screenshot_cb=None,
) -> tuple[bool, str]:
    """
    শুধু ১০০% নিশ্চিত, তাৎক্ষণিক OS-লেভেল কমান্ড হ্যান্ডল করে।
    যেকোনো ওয়েবসাইট, ভিডিও, সার্চ, ক্লিক, টাইপিং বা বহু-ধাপের কাজ সরাসরি Universal AI Brain-এ পাঠায়।
    """
    text = raw_text.strip()
    if not text:
        return False, ""
    low = normalize_numbers(text).lower().strip()

    # ---- ১. তাৎক্ষণিক OS তথ্য ----
    if has_any(low, ("কয়টা বাজে", "কটা বাজে", "সময় কত", "এখন সময়", "what time", "current time")):
        return True, f"এখন বাজে {datetime.datetime.now().strftime('%I:%M %p')}।"

    if has_any(low, ("আজকের তারিখ", "আজ কত তারিখ", "কী বার", "কি বার", "today's date", "what date")):
        return True, f"আজ {datetime.datetime.now().strftime('%A, %d %B %Y')}।"

    if has_any(low, ("ব্যাটারি কত", "চার্জ কত", "ল্যাপটপের অবস্থা", "সিস্টেম স্ট্যাটাস", "battery status", "gpu temp")):
        return True, pc_agent.get_system_info_text()

    if has_any(low, ("প্রোফাইলগুলো", "প্রোফাইল লিস্ট", "কোন কোন প্রোফাইল", "কী কী প্রোফাইল", "list profiles", "chrome profiles")):
        profs = pc_agent.discover_chrome_profiles()
        if not profs:
            return True, "কোনো Chrome প্রোফাইল খুঁজে পাইনি।"
        names = ", ".join(p["display"] for p in profs)
        return True, f"আমি মোট {len(profs)}টি Chrome প্রোফাইল পেয়েছি: {names}।"

    if has_any(low, ("কী কী খোলা", "কোন কোন অ্যাপ খোলা", "open windows", "running apps")):
        wins = workspace_engine.list_open_windows()
        if not wins:
            return True, "এই মুহূর্তে কোনো আলাদা উইন্ডো খোলা নেই।"
        names = ", ".join(w["title"][:28] for w in wins[:6])
        return True, f"এখন খোলা আছে: {names}।"

    # ---- ২. Smart Gatekeeper: প্রশ্ন বা জটিল কাজ হলে সরাসরি Universal AI Brain-এ ----
    if "?" in low or len(low) > 75:
        return False, ""
    if has_any(low, QUESTION_BLOCKERS):
        return False, ""

    # ---- ৩. কুইক টাইমার, নোট ও ম্যাথ ----
    m_timer = re.search(r"(\d+)\s*(মিনিট|মিনিটের|সেকেন্ড|সেকেন্ডের|minute|minutes|min|sec|second|seconds).*?(টাইমার|অ্যালার্ম|timer|alarm)", low)
    if not m_timer:
        m_timer = re.search(r"(টাইমার|timer).*?(\d+)\s*(মিনিট|সেকেন্ড|minute|minutes|min|sec|second|seconds)", low)
    if m_timer:
        groups = m_timer.groups()
        num = int(groups[0]) if groups[0].isdigit() else int(groups[1])
        unit = groups[1] if groups[0].isdigit() else groups[2]
        seconds = max(1, min(num * 60 if ("মিনিট" in unit or "min" in unit) else num, 7200))
        label = f"{num} মিনিটের" if ("মিনিট" in unit or "min" in unit) else f"{num} সেকেন্ডের"

        def _fire():
            if on_timer_done:
                on_timer_done(f"অন্তরা, তোমার {label} টাইমার শেষ হয়েছে!")

        threading.Timer(seconds, _fire).start()
        return True, f"ঠিক আছে, {label} টাইমার সেট করে দিয়েছি।"

    m_note = re.match(r"^(?:নোট রাখো|নোট কর|নোট সেভ করো|save note|take note)\s*[:：-]?\s*(.+)$", text, re.IGNORECASE)
    if m_note:
        memory.save_note(m_note.group(1))
        return True, "নোটটি সেভ করে রেখেছি।"

    if has_any(low, ("আমার নোট", "নোটগুলো দেখাও", "নোট পড়ো", "read notes", "show notes")):
        return True, memory.read_notes()

    m_math = re.match(r"^(\d+(?:\.\d+)?)\s*([+\-*/x×÷]|যোগ|বিয়োগ|গুণ|ভাগ)\s*(\d+(?:\.\d+)?)$", low)
    if m_math:
        a, op, b = float(m_math.group(1)), m_math.group(2), float(m_math.group(3))
        if op in ("+", "যোগ"):
            res = a + b
        elif op in ("-", "বিয়োগ"):
            res = a - b
        elif op in ("*", "x", "×", "গুণ"):
            res = a * b
        else:
            if b == 0:
                return True, "শূন্য দিয়ে ভাগ করা যায় না।"
            res = a / b
        pretty = int(res) if res.is_integer() else round(res, 2)
        return True, f"উত্তর হলো {pretty}।"

    # ---- ৪. ভলিউম (%) ও ব্রাইটনেস (%) ----
    if has_any(low, ("ভলিউম", "সাউন্ড", "আওয়াজ", "volume", "sound")):
        num = extract_number(low)
        if num is not None and has_any(low, ("পার্সেন্ট", "%", "করো", "সেট", "set", "to")):
            return pc_agent.set_exact_volume(num)
        if has_any(low, ("বাড়াও", "বাড়া", "বেশি", "up", "increase", "raise")):
            return pc_agent.media_or_volume_action("volume_up", steps=5)
        if has_any(low, ("কমাও", "কমা", "কম", "down", "decrease", "lower")):
            return pc_agent.media_or_volume_action("volume_down", steps=5)
        if has_any(low, ("মিউট", "বন্ধ", "চুপ", "mute", "unmute")):
            return pc_agent.media_or_volume_action("mute")

    if has_any(low, ("মিউট করো", "আনমিউট", "mute", "unmute")) and len(low) <= 18:
        return pc_agent.media_or_volume_action("mute")

    if has_any(low, ("ব্রাইটনেস", "আলো", "brightness")):
        num = extract_number(low)
        if num is not None:
            return pc_agent.set_brightness(num, relative=False)
        if has_any(low, ("বাড়াও", "বাড়া", "বেশি", "up", "increase")):
            return pc_agent.set_brightness(20, relative=True)
        if has_any(low, ("কমাও", "কমা", "কম", "down", "decrease")):
            return pc_agent.set_brightness(-20, relative=True)

    # ---- ৫. ব্রাউজার ট্যাব, স্ক্রল, জুম (নিরাপদ শর্টকাট) ----
    if has_any(low, ("নতুন ট্যাব", "new tab")) and len(low) <= 24:
        pc_agent.send_hotkey_to_target("ctrl", "t")
        return True, "নতুন ট্যাব খুলেছি।"
    if has_any(low, ("ট্যাব বন্ধ", "এই ট্যাব কাটো", "close tab")) and len(low) <= 26:
        pc_agent.send_hotkey_to_target("ctrl", "w")
        return True, "ট্যাবটি বন্ধ করেছি।"
    if has_any(low, ("আগের ট্যাব ফেরত", "বন্ধ ট্যাব", "reopen tab")):
        pc_agent.send_hotkey_to_target("ctrl", "shift", "t")
        return True, "আগের ট্যাব ফেরত এনেছি।"
    if has_any(low, ("পরের ট্যাব", "নেক্সট ট্যাব", "next tab")) and len(low) <= 24:
        pc_agent.send_hotkey_to_target("ctrl", "tab")
        return True, "পরের ট্যাবে গেছি।"
    if has_any(low, ("আগের ট্যাব", "প্রিভিয়াস ট্যাব", "previous tab")) and len(low) <= 24:
        pc_agent.send_hotkey_to_target("ctrl", "shift", "tab")
        return True, "আগের ট্যাবে ফিরেছি।"
    if has_any(low, ("রিলোড", "রিফ্রেশ", "reload", "refresh")) and len(low) <= 24:
        pc_agent.press_key_on_target("f5")
        return True, "পেজ রিলোড করেছি।"
    if has_any(low, ("নিচে স্ক্রল", "স্ক্রল ডাউন", "scroll down", "নিচে নামো")) and len(low) <= 28:
        pc_agent.scroll_target(-650)
        return True, "নিচে স্ক্রল করেছি।"
    if has_any(low, ("উপরে স্ক্রল", "ওপরে স্ক্রল", "স্ক্রল আপ", "scroll up", "উপরে ওঠো")) and len(low) <= 28:
        pc_agent.scroll_target(650)
        return True, "উপরে স্ক্রল করেছি।"
    if has_any(low, ("জুম বাড়াও", "জুম ইন", "zoom in")):
        pc_agent.send_hotkey_to_target("ctrl", "+")
        return True, "জুম বাড়িয়েছি।"
    if has_any(low, ("জুম কমাও", "জুম আউট", "zoom out")):
        pc_agent.send_hotkey_to_target("ctrl", "-")
        return True, "জুম কমিয়েছি।"

    # "পেছনে যাও" শুধু পেজ ব্যাক বললে কাজ করবে—ভিডিওর সেকেন্ড/মিনিট বললে নয়!
    if has_any(low, ("আগের পেজে যাও", "ব্যাক যাও", "go back")) and not has_any(low, ("সেকেন্ড", "মিনিট", "ভিডিও", "sec", "min", "video")):
        pc_agent.send_hotkey_to_target("alt", "left")
        return True, "আগের পেজে ফিরেছি।"

    # ---- ৬. উইন্ডো, ফোল্ডার, স্ক্রিনশট, লক ----
    if has_any(low, ("ডেস্কটপ দেখাও", "সব মিনিমাইজ", "show desktop")):
        pc_agent.send_hotkey_to_target("win", "d")
        return True, "ডেস্কটপ দেখিয়েছি।"
    if has_any(low, ("উইন্ডো বামে", "snap left")):
        pc_agent.send_hotkey_to_target("win", "left")
        return True, "উইন্ডো বাম পাশে বসিয়েছি।"
    if has_any(low, ("উইন্ডো ডানে", "snap right")):
        pc_agent.send_hotkey_to_target("win", "right")
        return True, "উইন্ডো ডান পাশে বসিয়েছি।"
    if has_any(low, ("অন্য উইন্ডো", "অ্যাপ বদলাও", "switch window")):
        pc_agent.send_hotkey_to_target("alt", "tab")
        return True, "অন্য উইন্ডোতে গেছি।"
    if has_any(low, ("স্ক্রিনশট নাও", "স্ক্রিনশট তোলো", "take screenshot", "screenshot")) and len(low) <= 28:
        if take_screenshot_cb:
            return True, take_screenshot_cb()

    for f_key, f_words in (
        ("downloads", ("ডাউনলোড ফোল্ডার", "downloads folder", "open downloads")),
        ("desktop", ("ডেস্কটপ ফোল্ডার", "desktop folder", "open desktop")),
        ("documents", ("ডকুমেন্ট ফোল্ডার", "documents folder", "open documents")),
        ("pictures", ("পিকচার ফোল্ডার", "pictures folder", "open pictures")),
    ):
        if has_any(low, f_words):
            return pc_agent.open_user_folder(f_key)

    if has_any(low, ("ল্যাপটপ লক", "পিসি লক", "স্ক্রিন লক", "lock screen", "lock pc")):
        if ask_confirm and not ask_confirm("ল্যাপটপ লক করব?"):
            return True, "ঠিক আছে, ল্যাপটপ লক করিনি।"
        ctypes.windll.user32.LockWorkStation()
        return True, "ল্যাপটপ লক করেছি।"

    # ---- ৭. সরল ১-২ শব্দের অ্যাপ/ওয়েবসাইট খোলা (জটিল বা ইন-অ্যাপ নির্দেশ হলে AI-তে যাবে) ----
    if has_any(low, OPEN_VERBS) and not has_any(low, COMPLEX_INTENT_BLOCKERS) and len(low.split()) <= 4:
        target = low
        for w in (*OPEN_VERBS, "আমার", "প্লিজ", "please", "একটু", "এটা", "করে দাও", "দাও"):
            target = target.replace(w, " ")
        target = re.sub(r"\s+", " ", target).strip()
        if target and len(target) <= 28:
            site_url = pc_agent.resolve_site_url(target)
            if site_url:
                media_engine.open_url_smart(site_url)
                return True, f"{target} খুলে দিয়েছি।"
            ok, msg = pc_agent.open_any_application(target)
            if ok:
                return True, msg

    # বাকি সবকিছু (যেকোনো সাইট, ভিডিও, সার্চ, ক্লিক, মাল্টি-স্টেপ ওয়ার্কফ্লো) সরাসরি Universal AI Brain-এ!
    return False, ""