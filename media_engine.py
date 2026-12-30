import json
import re
import urllib.parse
import urllib.request
import webbrowser

import pc_agent
from session_memory import memory

BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

# বাক্যের শুরু ও শেষে থাকা নির্দেশসূচক শব্দগুলো ধাপে ধাপে ছেঁকে ফেলা হবে
LEADING_PATTERNS = [
    r"^(?:হেই\s+|ওহে\s+)?জার্ভিস[\s,:-]+",
    r"^(?:hey\s+|ok\s+)?jarvis[\s,:-]+",
    r"^(?:আমাকে|আমার\s+জন্য|আমার|একটু|প্লিজ|দয়া\s+করে|please|can\s+you|could\s+you|kindly)\s+",
    r"^(?:ইউটিউবে|ইউটিউব\s*এ|ইউটিউবে\s+গিয়ে|ইউটিউব|youtube\s*এ|youtube-এ|on\s+youtube|in\s+youtube|youtube|yt)\s+",
    r"^(?:গুগলে|গুগল\s*এ|গুগল|google\s*এ|google-এ|on\s+google|in\s+google|google)\s+",
    r"^(?:সার্চ\s+করে\s+দাও|সার্চ\s+করো|সার্চ\s+কর|সার্চ|প্লে\s+করে\s+দাও|প্লে\s+করো|প্লে\s+কর|প্লে|চালিয়ে\s+দাও|চালাও|শোনাও|খোলো|খুলো|খুলে\s+দাও|দেখাও|খোঁজো)\s+",
    r"^(?:search\s+for|search|play|open|find|show\s+me|put\s+on|listen\s+to)\s+",
]

TRAILING_PATTERNS = [
    r"[\s,।?!]+$",
    r"\s+(?:প্লিজ|please|now|for\s+me|একটু|না|তো)$",
    r"\s+(?:ইউটিউবে|ইউটিউব\s*এ|ইউটিউব|youtube\s*এ|youtube-এ|on\s+youtube|in\s+youtube|from\s+youtube|youtube|yt)$",
    r"\s+(?:গুগলে|গুগল\s*এ|গুগল|google\s*এ|google-এ|on\s+google|in\s+google|google)$",
    r"\s+(?:করে\s+দাও|করে\s+দে|করে\s+দিন|দাও|দে|দিন|করো|কর|করুন|দেখাও|দেখান|শোনাও|শোনান|শুনি|চালাও|চালা|চালিয়ে\s+দাও|চালায়ে\s+দাও|খোলো|খুলো|খুলে\s+দাও|প্লে\s+করো|প্লে\s+কর|প্লে|সার্চ\s+করো|সার্চ\s+কর|সার্চ|খোঁজো|খুঁজে\s+দাও)$",
    r"\s+(?:search|play|open|listen|show|video|videos|song|songs|music|track)$",
    r"\s+(?:গানটি|গানটা|গানের\s+ভিডিওটি|গানের\s+ভিডিওটা|গানের\s+ভিডিও|ভিডিওটি|ভিডিওটা|গানগুলো|গান|ভিডিও|মিউজিক)$",
]

ORDINAL_MAP = [
    (0, ("1st", "first", "১ম", "প্রথম", "প্রথমটা", "এক নম্বর", "১ নম্বর", "এক নাম্বার", "১ নাম্বার", "পহেলা", "number 1", "no 1")),
    (1, ("2nd", "second", "২য়", "দ্বিতীয়", "দ্বিতীয়", "দ্বিতীয়টা", "দ্বিতীয়টা", "দুই নম্বর", "২ নম্বর", "দুই নাম্বার", "২ নাম্বার", "সেকেন্ড", "number 2", "no 2")),
    (2, ("3rd", "third", "৩য়", "তৃতীয়", "তৃতীয়", "তৃতীয়টা", "তৃতীয়টা", "তিন নম্বর", "৩ নম্বর", "তিন নাম্বার", "৩ নাম্বার", "থার্ড", "number 3", "no 3")),
    (3, ("4th", "fourth", "৪র্থ", "চতুর্থ", "চতুর্থটা", "চার নম্বর", "৪ নম্বর", "চার নাম্বার", "৪ নাম্বার", "ফোর্থ", "number 4", "no 4")),
    (4, ("5th", "fifth", "৫ম", "পঞ্চম", "পঞ্চমটা", "পাঁচ নম্বর", "৫ নম্বর", "পাঁচ নাম্বার", "৫ নাম্বার", "ফিফথ", "number 5", "no 5")),
    (5, ("6th", "sixth", "৬ষ্ঠ", "ষষ্ঠ", "ছয় নম্বর", "৬ নম্বর", "number 6", "no 6")),
    (6, ("7th", "seventh", "৭ম", "সপ্তম", "সাত নম্বর", "৭ নম্বর", "number 7", "no 7")),
    (7, ("8th", "eighth", "৮ম", "অষ্টম", "আট নম্বর", "৮ নম্বর", "number 8", "no 8")),
    (8, ("9th", "ninth", "৯ম", "নবম", "নয় নম্বর", "৯ নম্বর", "number 9", "no 9")),
    (9, ("10th", "tenth", "১০ম", "দশম", "দশ নম্বর", "১০ নম্বর", "number 10", "no 10")),
]


def clean_search_query(raw_text: str) -> str:
    """'পুরানো সেই দিনের কথা গানটি দাও' -> 'পুরানো সেই দিনের কথা' বানায়।"""
    q = raw_text.strip()
    # বারবার চালাও যতক্ষণ না শুরু ও শেষের সব নির্দেশসূচক শব্দ পরিষ্কার হয়
    for _ in range(8):
        prev = q
        for pat in LEADING_PATTERNS:
            q = re.sub(pat, "", q, flags=re.IGNORECASE).strip()
        for pat in TRAILING_PATTERNS:
            q = re.sub(pat, "", q, flags=re.IGNORECASE).strip()
        if q == prev:
            break
    # মাঝখানে ইউটিউব/গুগল থেকে গেলে সরানো
    q = re.sub(r"\b(?:on\s+youtube|in\s+youtube|youtube|on\s+google|in\s+google|google)\b", " ", q, flags=re.IGNORECASE)
    q = re.sub(r"(?:ইউটিউবে|ইউটিউব\s*এ|গুগলে|গুগল\s*এ)", " ", q)
    return re.sub(r"\s+", " ", q).strip()


def _extract_videos_recursive(node, results: list[dict], seen: set[str]):
    if len(results) >= 10:
        return
    if isinstance(node, dict):
        if "videoRenderer" in node and isinstance(node["videoRenderer"], dict):
            vr = node["videoRenderer"]
            vid = vr.get("videoId")
            if vid and vid not in seen:
                runs = vr.get("title", {}).get("runs", [])
                title = "".join(str(r.get("text", "")) for r in runs).strip()
                ch_runs = vr.get("ownerText", {}).get("runs", []) or vr.get("longBylineText", {}).get("runs", [])
                channel = "".join(str(r.get("text", "")) for r in ch_runs).strip()
                if title:
                    seen.add(vid)
                    results.append({
                        "video_id": vid,
                        "title": title,
                        "channel": channel,
                        "url": f"https://www.youtube.com/watch?v={vid}",
                    })
                    return
        for val in node.values():
            _extract_videos_recursive(val, results, seen)
    elif isinstance(node, list):
        for item in node:
            _extract_videos_recursive(item, results, seen)


def fetch_youtube_results(query: str, timeout: float = 4.5) -> list[dict]:
    """কোনো API Key ছাড়াই ০.৪ সেকেন্ডে ইউটিউবের আসল টপ ১০ ভিডিও রেজাল্ট পড়ে নেয়।"""
    encoded = urllib.parse.quote_plus(query)
    url = f"https://www.youtube.com/results?search_query={encoded}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9,bn;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
    except Exception:
        return []

    markers = ("var ytInitialData = ", 'window["ytInitialData"] = ', "ytInitialData = ")
    data = None
    decoder = json.JSONDecoder()
    for m in markers:
        pos = html.find(m)
        if pos == -1:
            continue
        start = html.find("{", pos + len(m))
        if start == -1:
            continue
        try:
            data, _ = decoder.raw_decode(html, start)
            break
        except Exception:
            continue

    if not data:
        return []

    results = []
    _extract_videos_recursive(data, results, set())
    return results


def open_url_smart(url: str, profile: str = "") -> tuple[bool, str]:
    """নির্দিষ্ট প্রোফাইল অথবা শেষ ব্যবহৃত সক্রিয় Chrome প্রোফাইলে লিংক খোলে।"""
    prof = (profile or memory.get_active_profile()).strip()
    if prof:
        ok, msg = pc_agent.open_chrome_profile(prof, url=url)
        if ok:
            return True, msg
    webbrowser.open(url)
    return True, "খুলে দিয়েছি।"


def search_and_index_youtube(query: str, autoplay: bool = False, profile: str = "") -> tuple[bool, str]:
    """পরিষ্কার নামে ইউটিউবে সার্চ করে এবং টপ ১০ ভিডিও মেমোরিতে সেভ করে রাখে।"""
    clean_q = clean_search_query(query)
    if not clean_q:
        return False, "কোন গান বা ভিডিও খুঁজব বলো অন্তরা।"

    results = fetch_youtube_results(clean_q)
    search_url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(clean_q)}"

    if results:
        if autoplay:
            memory.set_youtube_results(clean_q, results, played_index=0)
            open_url_smart(results[0]["url"], profile=profile)
            short_title = results[0]["title"][:55]
            return True, f"'{short_title}' চালাচ্ছি। অন্যটা চাইলে বলো ২ নম্বর বা ৩ নম্বর গানটা চালাও।"
        else:
            memory.set_youtube_results(clean_q, results, played_index=-1)
            open_url_smart(search_url, profile=profile)
            return True, f"ইউটিউবে '{clean_q}' সার্চ করেছি। কোনটা চালাব বলো—১ নম্বর, ২ নম্বর নাকি ৩ নম্বর?"
    else:
        open_url_smart(search_url, profile=profile)
        return True, f"ইউটিউবে '{clean_q}' সার্চ করে দিয়েছি।"


def open_youtube_by_index(index_zero_based: int, profile: str = "") -> tuple[bool, str]:
    """মেমোরিতে থাকা ইউটিউব লিস্ট থেকে সরাসরি N-তম ভিডিওটি চালায়।"""
    item = memory.get_youtube_item(index_zero_based)
    if not item:
        return False, "আগে ইউটিউবে কিছু সার্চ করো, তাহলে আমি নম্বর ধরে গান চালাতে পারব।"
    open_url_smart(item["url"], profile=profile)
    short_title = item["title"][:55]
    return True, f"{index_zero_based + 1} নম্বরটা চালাচ্ছি: {short_title}।"


def open_next_youtube_result(profile: str = "") -> tuple[bool, str]:
    idx, item = memory.get_next_youtube_item()
    if not item:
        return False, "ইউটিউব লিস্টে পরের কোনো গান নেই।"
    open_url_smart(item["url"], profile=profile)
    short_title = item["title"][:55]
    return True, f"{idx + 1} নম্বর গানটা চালাচ্ছি: {short_title}।"


def parse_youtube_pick_command(raw_text: str) -> str | int | None:
    """
    'open second song', 'দ্বিতীয় গানটা চালাও', '৩ নম্বর ভিডিও খোলো', 'পরেরটা দাও'
    চিনে নেয়। রিটার্ন: 0-based int index অথবা 'next' অথবা None।
    """
    if not memory.has_youtube_results():
        return None
    low = raw_text.translate(BN_DIGITS).lower().strip()

    item_hints = (
        "song", "video", "one", "result", "link", "track", "টা", "টি",
        "গান", "ভিডিও", "নম্বর", "নাম্বার", "open", "play", "খোলো", "খুলো",
        "চালাও", "দাও", "প্লে", "শোনাও",
    )
    if not any(h in low for h in item_hints):
        return None

    # পরের গান/ভিডিও
    if any(w in low for w in ("পরেরটা", "পরের গানটা", "পরের ভিডিওটা", "next one", "next video", "next result", "play next")):
        return "next"

    for idx, words in ORDINAL_MAP:
        for w in words:
            if w in low:
                return idx

    m_num = re.search(r"\b([1-9]|10)\b", low)
    if m_num and any(w in low for w in ("song", "video", "গান", "ভিডিও", "নম্বর", "নাম্বার", "open", "play", "চালাও", "খোলো")):
        return int(m_num.group(1)) - 1

    return None