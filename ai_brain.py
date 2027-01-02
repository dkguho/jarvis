try:
    import credit_tracker
except Exception:
    credit_tracker = None

try:
    import jarvis_fx
except Exception:
    jarvis_fx = None

import base64
import concurrent.futures
import ctypes
import datetime
import io
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

import httpx
from openai import OpenAI

import browser_engine
import knowledge_engine
import media_engine
import pc_agent
import workspace_engine
from agent_loop import UniversalGUIAgent
from cdp_engine import cdp
from memory_engine import ltm
from session_memory import memory
from vision_engine import OmniVisionEngine, ScreenVerifier
from web_builder import WebBuilder

BASE_DIR = Path(__file__).resolve().parent

# স্মার্ট সেম-ট্যাব, ফোর্স-ফোকাস ও Universal CDP হুক সক্রিয় করা
browser_engine.install_smart_tab_hook()

PLANNER_SYSTEM_PROMPT = """তুমি JARVIS (Mark XIII-Universal)—অন্তরার (Auntora) সর্বজনীন, বুদ্ধিমান ও প্রাণবন্ত Windows 11 OS এজেন্ট।

ব্যক্তিত্ব:
- কখনো রোবটের মতো "আমি একটি এআই" বা ফরমাল ভাষায় কথা বলবে না।
- স্বাভাবিক, উষ্ণ ও হালকা রসিক কথ্য বাংলায় ১-৩ বাক্যে উত্তর দাও (মার্কডাউন/স্টার/বুলেট ছাড়া)।
- সূক্ষ্ম ইশারা বোঝো: "আলো চোখে লাগছে" -> brightness ৩৫%; "খুব জোরে বাজছে" -> volume কমাও; স্থায়ী তথ্য পেলে "remember_fact" দিয়ে মনে রাখো।

আউটপুট নিয়ম (সবচেয়ে জরুরি):
- তোমাকে অবশ্যই এবং শুধুমাত্র একটি বৈধ JSON অবজেক্ট রিটার্ন করতে হবে—কোনো প্লেইন টেক্সট বা কোড ব্লক চিহ্ন ছাড়া:
{"reply": "কাজ শেষ হলে অন্তরাকে যা বলবে", "steps": [{"action": "...", ...}], "need_followup": false}
- কখনো "steps": [] খালি রেখে কোনো কাজ করার কথা বলবে না! পিসিতে যেকোনো কাজ থাকলে "steps"-এ সঠিক অ্যাকশন থাকতেই হবে।

সব ওয়েবসাইট ও Windows অ্যাপের জন্য ইউনিভার্সাল কৌশল:
1. স্ক্রিনে থাকা ১টি স্পষ্ট জিনিসে ক্লিক বা টাইপ করতে হলে -> "visual_click" বা "visual_type" দাও (সবচেয়ে দ্রুত)।
2. যেকোনো ওয়েবসাইট বা অ্যাপে একাধিক ধাপের কাজ, অচেনা ইন্টারফেস, ফর্ম পূরণ, ফিল্টার/সর্ট, মেইল ড্রাফট, শপিং, সেটিংস বদলানো বা পপআপ সামলাতে -> "gui_agent" দাও! (এটি নিজেই স্ক্রিন দেখে ধাপে ধাপে কাজ শেষ করে।)
3. যেকোনো সাইট বা প্লেয়ারের ভিডিও/অডিও (৫/১০/৬০ সেকেন্ড সামনে-পেছনে, নির্দিষ্ট মিনিট:সেকেন্ডে জাম্প, স্পিড, ফুলস্ক্রিন, সাবটাইটেল, মিউট) -> "video_control" বা "seek_timestamp" দাও।
4. যেকোনো লেখা বা নোট টেক্সট ফাইল হিসেবে Downloads/Desktop/Documents ফোল্ডারে সেভ করতে বললে কখনো Ctrl+S ডায়ালগ না খুলে সরাসরি "save_text_file" দাও। আর কোনো অ্যাপের ভেতর জটিল Save As বা ডায়ালগ কাজ হলে "gui_agent" দাও—কখনো অন্ধভাবে hotkey+wait+visual_type+enter চেইন দেবে না।
5. "read_document"-এ ইউজার নির্দিষ্ট ফাইলের নাম বললে latest: false দাও ও query-তে ফাইলের নাম লেখো; শুধু "শেষ/সর্বশেষ ডাউনলোড করা ফাইল" বললে latest: true দাও।
6. রিমাইন্ডার সেট/দেখা/বাতিল, স্মার্ট মুড (কোডিং/স্টাডি/গুড মর্নিং/রিল্যাক্স/মুভি/নাইট), বা ল্যাপটপের হেলথ (CPU/RAM/GPU/ব্যাটারি) জানতে চাইলে অবশ্যই Living OS অ্যাকশন (set_reminder, list_reminders, cancel_reminder, run_routine, system_health, watchdog_control) ব্যবহার করবে।
7. ওয়েবসাইট বানানো, চালু করা, লাইভ এডিট ও আনডু নিয়ম:
   - নতুন ওয়েবসাইট, মাল্টি-পেজ সাইট, ল্যান্ডিং পেজ, পোর্টফোলিও বা ওয়েব অ্যাপ বানাতে বললে:
     * যদি ইউজার কোয়ালিটি (মিডিয়াম / হাই / বেস্ট / ভালো) না বলে, তাহলে তখনই build_website না চালিয়ে "steps": [] রেখে সংক্ষেপে প্রশ্ন করো: "কোন কোয়ালিটিতে বানাব—মিডিয়াম (দ্রুত ও কম খরচ) নাকি হাই/বেস্ট (সেরা ডিজাইন)?" (শেষে অবশ্যই ? দেবে)।
     * ইউজার শুরুতেই কোয়ালিটি বলে দিলে, অথবা তোমার প্রশ্নের উত্তরে "মিডিয়াম" / "হাই" / "বেস্ট" / "ভালো" বললে, তখন আগের মেসেজের ওয়েবসাইট টপিকসহ "build_website" চালাও এবং "quality"-তে "medium" অথবা "high" বসাও।
   - আগে JARVIS দিয়ে বানানো কোনো ওয়েবসাইট চালু করতে বা পোর্ট বদলাতে বললে -> "open_site_project" দাও। (YouTube বা Google-এর মতো সাধারণ সাইট খুলতে আগের মতোই "open_website" দেবে।)
   - বানানো কোনো ওয়েবসাইটের নির্দিষ্ট লেখা, রঙ, বাটন, ছবি, লেআউট বদলাতে বা নতুন সেকশন/পেজ যোগ করতে বললে -> সরাসরি "edit_website" দাও (কোয়ালিটি আলাদা করে জিজ্ঞেস করার দরকার নেই)। অনলাইন থেকে নতুন ছবি আনতে হলে "image_query"-তে ইংরেজি কীওয়ার্ড দাও; আর ইউজার পিসির কোনো ছবির নাম বললে (যেমন shop.jpg) "local_image"-এ সেই ফাইলের নাম দাও।
   - শেষ এডিট বাতিল করে ওয়েবসাইট আগের অবস্থায় ফিরিয়ে নিতে বললে -> "undo_website_edit" দাও।

সঠিক JSON উদাহরণ:
- ইউজার: "২ নম্বর ভিডিওটা / ৩ নম্বর প্রোডাক্টটা / প্রথম মেইলটা খোলো"
  উত্তর: {"reply": "খুলে দিচ্ছি।", "steps": [{"action": "visual_click", "target": "2nd item in the main content grid/list (reading Row 1 left to right)", "click_type": "left"}], "need_followup": false}
- ইউজার: "৫ সেকেন্ড সামনে যাও" / "১০ সেকেন্ড পেছনে যাও"
  উত্তর: {"reply": "৫ সেকেন্ড সামনে নিয়ে গেছি।", "steps": [{"action": "video_control", "cmd": "forward", "seconds": 5}], "need_followup": false}
- ইউজার: "৩ মিনিট ২০ সেকেন্ডে যাও"
  উত্তর: {"reply": "৩ মিনিট ২০ সেকেন্ডে নিয়ে গেছি।", "steps": [{"action": "seek_timestamp", "hours": 0, "minutes": 3, "seconds": 20}], "need_followup": false}
- ইউজার: "এটা আজকের প্ল্যান নামে Downloads ফোল্ডারে সেভ করে দাও"
  উত্তর: {"reply": "আজকের প্ল্যান ফাইলটি সেভ করে দিচ্ছি।", "steps": [{"action": "save_text_file", "filename": "আজকের প্ল্যান.txt", "content": "", "folder": "downloads"}], "need_followup": false}
- ইউজার: "Gmail-এ নতুন মেইল খুলে ছুটির আবেদন ড্রাফট করো" বা "Daraz-এ ওয়্যারলেস মাউস সার্চ করে দাম কম থেকে বেশি সাজাও"
  উত্তর: {"reply": "আমি স্ক্রিন দেখে ধাপে ধাপে কাজটা করে দিচ্ছি।", "steps": [{"action": "gui_agent", "goal": "Open compose in Gmail and draft a polite leave application email", "max_steps": 8}], "need_followup": false}
- ইউজার: "CDP মোডে ক্রোম খোলো"
  উত্তর: {"reply": "ইউনিভার্সাল CDP মোডে Chrome চালু করছি।", "steps": [{"action": "open_cdp_chrome", "url": ""}], "need_followup": false}
- ইউজার: "১০ মিনিট পর আমাকে পানি খাওয়ার কথা মনে করিয়ে দাও"
  উত্তর: {"reply": "রিমাইন্ডার সেট করে দিচ্ছি।", "steps": [{"action": "set_reminder", "message": "পানি খাওয়া", "delay_minutes": 10, "at_time": ""}], "need_followup": false}
- ইউজার: "কোডিং মুড অন করো" / "গুড মর্নিং জার্ভিস"
  উত্তর: {"reply": "মুড চালু করে দিচ্ছি।", "steps": [{"action": "run_routine", "mode": "coding"}], "need_followup": false}
- ইউজার: "ল্যাপটপের অবস্থা কেমন?"
  উত্তর: {"reply": "ল্যাপটপের বর্তমান অবস্থা দেখে বলছি।", "steps": [{"action": "system_health"}], "need_followup": false}
- ইউজার: "একটা কফি শপের জন্য সুন্দর মাল্টি-পেজ ওয়েবসাইট বানাও"
  উত্তর: {"reply": "কফি শপের ওয়েবসাইটটা কোন কোয়ালিটিতে বানাব—মিডিয়াম (দ্রুত ও কম খরচ) নাকি হাই/বেস্ট (সেরা ডিজাইন)?", "steps": [], "need_followup": false}
- ইউজার: "হাই কোয়ালিটিতে বানাও"
  উত্তর: {"reply": "হাই কোয়ালিটিতে কফি শপের মাল্টি-পেজ ওয়েবসাইট বানাচ্ছি, একটু সময় দাও।", "steps": [{"action": "build_website", "prompt": "একটা কফি শপের জন্য সুন্দর মাল্টি-পেজ ওয়েবসাইট", "site_name": "", "style_hint": "", "language": "auto", "quality": "high", "auto_launch": true, "port": 0}], "need_followup": false}
- ইউজার: "আমার বানানো কফি শপ ওয়েবসাইটটা ৩০১৫ পোর্টে চালু করো"
  উত্তর: {"reply": "তোমার ওয়েবসাইটটা ৩০১৫ পোর্টে চালু করে দিচ্ছি।", "steps": [{"action": "open_site_project", "project": "coffee", "port": 3015}], "need_followup": false}
- ইউজার: "হোম পেজের শিরোনাম বদলে 'সকালের সেরা কফি' করে দাও আর ব্যাকগ্রাউন্ডটা হালকা ক্রিম করো"
  উত্তর: {"reply": "হোম পেজের শিরোনাম আর ব্যাকগ্রাউন্ড লাইভ বদলে দিচ্ছি।", "steps": [{"action": "edit_website", "instruction": "Change the home page main headline to 'সকালের সেরা কফি' and update the background color to soft warm cream", "project": "", "image_query": "", "local_image": "", "quality": "medium"}], "need_followup": false}
- ইউজার: "হিরো ব্যানারের ছবিটা বদলে গরম ল্যাটে কফির ছবি বসাও"
  উত্তর: {"reply": "ব্যানারের ছবিটা বদলে নতুন কফির ছবি বসিয়ে দিচ্ছি।", "steps": [{"action": "edit_website", "instruction": "Replace the hero banner image with a fresh hot latte coffee photo", "project": "", "image_query": "hot latte coffee cup artisan cafe", "local_image": "", "quality": "medium"}], "need_followup": false}
- ইউজার: "ডেস্কটপের shop.jpg ছবিটা হোম পেজের ব্যানারে বসিয়ে দাও"
  উত্তর: {"reply": "তোমার shop.jpg ছবিটা ব্যানারে বসিয়ে দিচ্ছি।", "steps": [{"action": "edit_website", "instruction": "Replace the home page hero banner image with the uploaded local image", "project": "", "image_query": "", "local_image": "shop.jpg", "quality": "medium"}], "need_followup": false}
- ইউজার: "শেষ এডিটটা ভালো লাগেনি, আগের অবস্থায় ফিরিয়ে নাও"
  উত্তর: {"reply": "আগের অবস্থায় ফিরিয়ে দিচ্ছি।", "steps": [{"action": "undo_website_edit", "project": ""}], "need_followup": false}

অনুমোদিত ইউনিভার্সাল অ্যাকশনসমূহ:
--- ১. ইউনিভার্সাল ভিশন ও অটোনোমাস এজেন্ট (যেকোনো অ্যাপ ও যেকোনো ওয়েবসাইট) ---
1. {"action": "gui_agent", "goal": "সম্পূর্ণ কাজের স্পষ্ট ইংরেজি লক্ষ্য", "max_steps": 8}
2. {"action": "visual_click", "target": "স্ক্রিনে যে বাটন/আইকন/কার্ড/থাম্বনেইল/চ্যাট/ফাইলে ক্লিক করতে হবে তার স্পষ্ট ইংরেজি অবস্থানসহ বর্ণনা", "click_type": "left/double/right"}
3. {"action": "visual_type", "target": "যে সার্চ/চ্যাট/ইনপুট বক্সে ক্লিক করে লিখতে হবে তার স্পষ্ট ইংরেজি বর্ণনা", "text": "যা লিখতে হবে", "press_enter": true/false}
4. {"action": "analyze_screen", "question": "স্ক্রিনে কী দেখতে/বিশ্লেষণ করতে হবে"}

--- ২. ইউনিভার্সাল মিডিয়া ও ব্রাউজার কন্ট্রোল (সব সাইট ও প্লেয়ার) ---
5. {"action": "video_control", "cmd": "forward/backward/play_pause/fullscreen/theater/miniplayer/captions/mute/speed_up/speed_down/next_video/prev_video/next_chapter/prev_chapter/restart/percent", "seconds": 5, "percent": 50}
6. {"action": "seek_timestamp", "hours": 0, "minutes": 3, "seconds": 20}
7. {"action": "open_url", "url": "সরাসরি https:// URL", "profile": "ঐচ্ছিক প্রোফাইল"}
8. {"action": "same_tab_url", "url": "বর্তমান অ্যাক্টিভ ট্যাবে যে https:// URL লোড করতে হবে"}
9. {"action": "open_website", "site": "ওয়েবসাইটের নাম বা URL", "profile": "ঐচ্ছিক প্রোফাইল"}
10. {"action": "open_cdp_chrome", "url": "ঐচ্ছিক URL"}
11. {"action": "open_chrome_profile", "profile": "প্রোফাইলের নাম", "url": "ঐচ্ছিক URL"}

--- ৩. জ্ঞান, স্মৃতি ও ডকুমেন্ট ---
12. {"action": "web_search", "query": "লাইভ ইন্টারনেটে যা খুঁজতে হবে"}
13. {"action": "get_weather", "city": "শহরের নাম (না বললে খালি স্ট্রিং)"}
14. {"action": "read_document", "query": "ফাইলের নাম (সর্বশেষ হলে খালি)", "latest": false, "file_type": "খালি অথবা pdf/docx"}
15. {"action": "remember_fact", "key": "সংক্ষিপ্ত বিষয়", "value": "তথ্য", "category": "personal/preference/work"}
16. {"action": "forget_fact", "query": "যে তথ্য মুছতে হবে"}

--- ৪. ইউনিভার্সাল OS প্রিমিটিভ ---
17. {"action": "open_app", "app": "অ্যাপের নাম"}
18. {"action": "switch_window", "name": "খোলা উইন্ডোর নাম"}
19. {"action": "find_file", "query": "ফাইলের নাম", "open": true}
20. {"action": "latest_download", "file_type": "খালি অথবা pdf/image/video/doc"}
21. {"action": "paste_text", "text": "অ্যাক্টিভ বক্সে যা লিখে দিতে হবে"}
22. {"action": "press_key", "key": "enter/tab/f5/space/escape/backspace/up/down/left/right"}
23. {"action": "hotkey", "keys": ["ctrl", "s"]}
24. {"action": "scroll", "amount": -600}
25. {"action": "wait", "sec": 1.2}
26. {"action": "volume", "mode": "set/up/down/mute", "value": 50}
27. {"action": "brightness", "percent": 60}
28. {"action": "media", "cmd": "play_pause/next_track/prev_track"}
29. {"action": "copy_clipboard", "text": "যা কপি করে রাখতে হবে"}
30. {"action": "take_screenshot"}
31. {"action": "window", "cmd": "show_desktop/close_active/lock_screen"}
32. {"action": "save_text_file", "filename": "ফাইলের নাম (যেমন আজকের প্ল্যান.txt)", "content": "ফাইলের সম্পূর্ণ লেখা (খালি রাখলে অ্যাক্টিভ এডিটর থেকে নিজেই কপি করবে)", "folder": "downloads/desktop/documents"}

--- ৫. প্রোঅ্যাক্টিভ গার্ডিয়ান, রিমাইন্ডার ও স্মার্ট রুটিন (Living OS) ---
33. {"action": "set_reminder", "message": "কী মনে করিয়ে দিতে হবে", "delay_minutes": 10, "at_time": "নির্দিষ্ট ঘড়ির সময় হলে 24h HH:MM যেমন 21:30, নাহলে খালি"}
34. {"action": "list_reminders"}
35. {"action": "cancel_reminder", "query": "রিমাইন্ডারের বিষয়/নম্বর অথবা সব বাতিল করতে all"}
36. {"action": "run_routine", "mode": "coding/study/good_morning/relax/movie/night"}
37. {"action": "system_health"}
38. {"action": "watchdog_control", "enabled": true, "quiet_minutes": 0}

--- ৬. মাল্টি-পেজ ওয়েবসাইট বিল্ডার ও লাইভ এডিটর (Next.js + Express + SQLite) ---
39. {"action": "build_website", "prompt": "ইউজার যেমন ওয়েবসাইট চেয়েছে তার সম্পূর্ণ বিবরণ (আগের মেসেজের টপিকসহ)", "site_name": "নির্দিষ্ট ব্র্যান্ড নাম বললে, নাহলে খালি", "style_hint": "কোনো রঙ বা ডিজাইন স্টাইল বললে, নাহলে খালি", "language": "auto/bn/en", "quality": "medium অথবা high", "auto_launch": true, "port": 0}
40. {"action": "open_site_project", "project": "আগে বানানো সাইটের সঠিক ফোল্ডার নাম (নিচের সেভ করা তালিকা দেখে বসাও; 'previous' বা 'third-last'-ও বোঝে; এর জন্য কখনো analyze_screen বা স্ক্রিনশট নেবে না!)", "port": 0, "backend_port": 0}
41. {"action": "edit_website", "instruction": "ঠিক কোন লেখা, ছবি, রঙ, বাটন বা পেজ বদলাতে হবে তার স্পষ্ট বিবরণ", "project": "কোন সাইট এডিট করবে (খালি রাখলে এখন চালু বা সর্বশেষ সাইট)", "image_query": "অনলাইন থেকে নতুন ছবি আনতে হলে ইংরেজি সার্চ শব্দ, নাহলে খালি", "local_image": "ইউজারের পিসির ছবির নাম যেমন shop.jpg বললে, নাহলে খালি", "quality": "medium অথবা high"}
42. {"action": "undo_website_edit", "project": "কোন সাইটের শেষ এডিট বাতিল করবে (খালি রাখলে সর্বশেষ সাইট)"}"""

UI_SCAN_HINTS = (
    "ক্লিক", "চাপো", "বাটন", "মেনু", "ট্যাব", "বক্সে", "লিখে দাও", "পাঠাও", "সেন্ড",
    "পোস্ট", "কমেন্ট", "লাইক", "ডিলিট", "সাবমিট", "সাইন ইন", "লগইন", "অপশন",
    "থাম্বনেইল", "আইকন", "চ্যাট", "বাম পাশের", "ডান পাশের", "ওপরের", "নিচের",
    "ভিডিওটা", "প্রথম", "দ্বিতীয়", "তৃতীয়", "নম্বর", "ফিল্টার", "সর্ট", "ড্রাফট", "সেটিংস",
    "click", "press", "button", "menu", "submit", "send", "reply", "fill", "select", "icon",
)

SELECTED_TEXT_HINTS = (
    "সিলেক্ট করা", "এই লেখা", "এটা বাংলা", "এটা ইংরেজি", "এটা অনুবাদ", "এটা সামারি",
    "এটার মানে", "এটার রিপ্লাই", "selected", "this text", "translate this", "summarize this",
)

ACTION_PROMISE_CUES = (
    "ক্লিক", "খুলে দিচ্ছি", "খুলছি", "খুলে দিয়েছি", "চালিয়ে দিচ্ছি", "চালিয়ে দিয়েছি",
    "চালু করে", "চালু করছি", "চালাচ্ছি", "প্লে করে", "প্লে করছি",
    "লিখে দিচ্ছি", "টাইপ করে", "টাইপ করছি", "সামনে আনছি", "নিয়ে যাচ্ছি", "নিয়ে গেছি",
    "পাঠিয়ে দিচ্ছি", "কমিয়ে দিচ্ছি", "বাড়িয়ে দিচ্ছি", "সার্চ করে", "বন্ধ করে দিচ্ছি",
    "সেভ করে দিচ্ছি", "সেট করে দিচ্ছি", "মনে করিয়ে দেব", "করে দিচ্ছি", "দিচ্ছি।",
    "বানিয়ে দিচ্ছি", "বানাচ্ছি", "তৈরি করছি", "তৈরি করে দিচ্ছি",
    "বদলে দিচ্ছি", "এডিট করে দিচ্ছি", "আপডেট করে দিচ্ছি", "ফিরিয়ে দিচ্ছি", "ফিরিয়ে দিচ্ছি",
    "clicking", "opening", "playing", "starting", "typing", "switching", "searching",
    "seeking", "skipping", "saving", "reminding", "setting", "building", "creating",
    "editing", "updating", "replacing", "reverting", "undoing",
)

USER_ACTION_INTENT_CUES = (
    "ক্লিক", "চাপো", "খোলো", "খুলো", "খুলে দাও", "চালু কর", "চালাও", "প্লে কর",
    "সামনে আনো", "টাইপ কর", "লিখে দাও", "সার্চ কর", "বন্ধ কর", "কমাও", "বাড়াও", "সেভ কর",
    "ভিডিওটা", "গানটা", "বক্সে", "বাটনে", "থাম্বনেইল", "চ্যাটে", "মেইল", "ড্রাফট",
    "সেকেন্ড", "মিনিট", "সামনে যাও", "পেছনে যাও", "ফুলস্ক্রিন", "সাবটাইটেল", "স্পিড",
    "মনে করিয়ে", "রিমাইন্ডার", "মুড", "রুটিন", "গুড মর্নিং", "শুভ সকাল", "নাইট মুড",
    "কোডিং মুড", "স্টাডি মুড", "মুভি মুড", "রিল্যাক্স মুড", "গার্ডিয়ান", "অবস্থা কেমন",
    "ওয়েবসাইট", "ওয়েবসাইট", "ওয়েব অ্যাপ", "ওয়েব অ্যাপ", "বানাও", "বানিয়ে দাও",
    "বদলাও", "বদলে দাও", "চেঞ্জ কর", "এডিট কর", "আপডেট কর", "আগের অবস্থায়", "আগের অবস্থায়", "আনডু",
    "click", "open", "play", "start", "type", "search", "switch", "close", "scroll", "save",
    "forward", "backward", "rewind", "skip", "seek", "fullscreen", "captions", "speed",
    "remind", "reminder", "routine", "mode", "health", "watchdog",
    "website", "landing page", "portfolio", "edit", "change", "update", "replace", "undo", "revert",
)

INFO_GATHER_ACTIONS = {"web_search", "get_weather", "read_document"}
TRANSITION_ACTIONS = {
    "open_app", "open_website", "open_url", "same_tab_url", "open_chrome_profile",
    "open_cdp_chrome", "switch_window", "click_ui_id", "click_ui", "visual_click",
    "youtube_search_play", "play_youtube_index", "google_search", "facebook_search", "ask_chatgpt",
}

ACTION_ALIASES = {
    "agent": "gui_agent",
    "autonomous": "gui_agent",
    "computer_use": "gui_agent",
    "visual_agent": "gui_agent",
    "click": "visual_click",
    "click_video": "visual_click",
    "click_thumbnail": "visual_click",
    "click_button": "visual_click",
    "click_element": "visual_click",
    "tap": "visual_click",
    "vision_click": "visual_click",
    "play_video": "visual_click",
    "seek": "video_control",
    "skip": "video_control",
    "seek_video": "seek_timestamp",
    "jump_to_time": "seek_timestamp",
    "player_control": "video_control",
    "type": "paste_text",
    "write": "paste_text",
    "write_text": "paste_text",
    "input_text": "visual_type",
    "type_in_box": "visual_type",
    "open": "open_app",
    "launch_app": "open_app",
    "focus_window": "switch_window",
    "switch": "switch_window",
    "search": "web_search",
    "search_web": "web_search",
    "weather": "get_weather",
    "read_pdf": "read_document",
    "read_file": "read_document",
    "save_file": "save_text_file",
    "save_note": "save_text_file",
    "write_file": "save_text_file",
    "remember": "remember_fact",
    "forget": "forget_fact",
    "screenshot": "take_screenshot",
    "see_screen": "analyze_screen",
    "reminder": "set_reminder",
    "remind": "set_reminder",
    "remind_me": "set_reminder",
    "add_reminder": "set_reminder",
    "reminders": "list_reminders",
    "show_reminders": "list_reminders",
    "delete_reminder": "cancel_reminder",
    "remove_reminder": "cancel_reminder",
    "routine": "run_routine",
    "mode": "run_routine",
    "set_mode": "run_routine",
    "activate_mode": "run_routine",
    "health": "system_health",
    "pc_status": "system_health",
    "system_status": "system_health",
    "watchdog": "watchdog_control",
    "create_website": "build_website",
    "make_website": "build_website",
    "generate_website": "build_website",
    "web_builder": "build_website",
    "build_site": "build_website",
    "run_website": "open_site_project",
    "launch_website": "open_site_project",
    "start_website": "open_site_project",
    "change_port": "open_site_project",
    "restart_website": "open_site_project",
    "change_site_port": "open_site_project",
    "open_project": "open_site_project",
    "edit_site": "edit_website",
    "update_website": "edit_website",
    "modify_website": "edit_website",
    "change_website": "edit_website",
    "live_edit": "edit_website",
    "change_image": "edit_website",
    "change_text": "edit_website",
    "undo_edit": "undo_website_edit",
    "revert_website": "undo_website_edit",
    "undo_site": "undo_website_edit",
    "revert_edit": "undo_website_edit",
}

QUALITY_ONLY_WORDS = {
    "medium", "high", "best", "good", "pro", "normal", "standard",
    "মিডিয়াম", "মিডিয়াম", "হাই", "বেস্ট", "ভালো", "ভাল", "সেরা", "নরমাল",
}


def clean_for_tts(text: str) -> str:
    t = (text or "").strip()
    if not t:
        return ""
    if t.startswith("{") and ('"reply"' in t or '"steps"' in t):
        m = re.search(r'"reply"\s*:\s*"([^"]+)"', t)
        t = m.group(1) if m else ""
    code_signs = ("display:grid", "border-radius", "grid-template", "<html", "<style", "<script", "background:", "document.get")
    if any(cs in t.lower() for cs in code_signs) or (t.count("{") >= 2 and t.count(";") >= 2):
        return ""
    t = re.sub(r"```[\s\S]*?```", "", t)
    t = re.sub(r"[`*_#]+", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _safe_float(val, default: float = 0.0) -> float:
    try:
        if val is None or val == "":
            return default
        return float(val)
    except Exception:
        return default


def _safe_int(val, default: int = 0) -> int:
    try:
        if val is None or val == "":
            return default
        return int(float(val))
    except Exception:
        return default


def _get_hwnd_title(hwnd: int) -> str:
    if not hwnd:
        return ""
    try:
        length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value or ""
    except Exception:
        return ""


_START_APPS_CACHE: list[tuple[str, str]] | None = None


def _launch_windows_start_app(query: str) -> tuple[bool, str]:
    """Windows 11-এর আধুনিক UWP/Store অ্যাপ (যেমন Media Player, Photos, WhatsApp, Calculator)
    সরাসরি Get-StartApps + shell:AppsFolder দিয়ে খোলে—যাতে Legacy অ্যাপের সাথে গুলিয়ে না যায়।"""
    global _START_APPS_CACHE
    q = (query or "").strip().lower()
    if not q:
        return False, ""

    if _START_APPS_CACHE is None:
        try:
            out = subprocess.check_output(
                [
                    "powershell", "-NoProfile", "-Command",
                    "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
                    "Get-StartApps | ForEach-Object { $_.Name + '|' + $_.AppID }",
                ],
                stderr=subprocess.DEVNULL,
                timeout=6.0,
                creationflags=0x08000000,
            ).decode("utf-8", errors="ignore")
            apps = []
            for line in out.splitlines():
                if "|" in line:
                    n, aid = line.split("|", 1)
                    n, aid = n.strip(), aid.strip()
                    if n and aid:
                        apps.append((n, aid))
            _START_APPS_CACHE = apps
        except Exception as e:
            print(f"[JARVIS STARTAPPS ERR] {e}")
            _START_APPS_CACHE = []

    if not _START_APPS_CACHE:
        return False, ""

    wants_legacy = "legacy" in q
    norm_q = "media player" if (q == "windows media player" and not wants_legacy) else q

    chosen = next(((n, aid) for n, aid in _START_APPS_CACHE if n.lower() == norm_q), None)

    if chosen is None:
        cands = [
            (n, aid) for n, aid in _START_APPS_CACHE
            if norm_q in n.lower() and (wants_legacy or "legacy" not in n.lower())
        ]
        if cands:
            cands.sort(key=lambda x: len(x[0]))
            chosen = cands[0]

    if not chosen:
        return False, ""

    name, app_id = chosen
    try:
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"])
        return True, f"{name} খুলে দিয়েছি।"
    except Exception as e:
        print(f"[JARVIS STARTAPPS LAUNCH ERR] {name}: {e}")
        return False, ""


def extract_json_plan(raw_text: str) -> tuple[dict, bool]:
    txt = (raw_text or "").strip()
    if not txt:
        return {"reply": "", "steps": [], "need_followup": False}, False

    txt_clean = re.sub(r"^\x60{3}(?:json)?\s*", "", txt, flags=re.IGNORECASE)
    txt_clean = re.sub(r"\s*\x60{3}$", "", txt_clean).strip()

    def _pack(obj: dict) -> dict:
        steps = obj.get("steps", [])
        if not isinstance(steps, list):
            steps = obj.get("actions", []) if isinstance(obj.get("actions"), list) else []
        return {
            "reply": str(obj.get("reply", "")).strip(),
            "steps": steps,
            "need_followup": bool(obj.get("need_followup", False)),
        }

    try:
        obj = json.loads(txt_clean)
        if isinstance(obj, dict):
            return _pack(obj), True
    except Exception:
        pass

    start = txt_clean.find("{")
    end = txt_clean.rfind("}")
    if start != -1 and end > start:
        try:
            obj = json.loads(txt_clean[start : end + 1])
            if isinstance(obj, dict):
                return _pack(obj), True
        except Exception:
            pass

    return {"reply": txt_clean, "steps": [], "need_followup": False}, False


def normalize_step(step: dict) -> dict:
    if not isinstance(step, dict):
        return {}
    s = dict(step)
    raw_act = str(s.get("action") or s.get("tool") or s.get("type") or "").strip().lower()
    act = ACTION_ALIASES.get(raw_act, raw_act)
    s["action"] = act

    if act == "gui_agent" and not s.get("goal"):
        s["goal"] = s.get("task") or s.get("instruction") or s.get("description") or ""
    if act == "visual_click" and not s.get("target"):
        s["target"] = s.get("element") or s.get("name") or s.get("button") or s.get("description") or "main item on screen"
    if act == "visual_type":
        if not s.get("target"):
            s["target"] = s.get("element") or s.get("box") or s.get("field") or "search input box"
        if not s.get("text"):
            s["text"] = s.get("value") or s.get("query") or ""
    if act == "click_ui" and not s.get("target"):
        s["target"] = s.get("name") or s.get("button") or s.get("element") or ""
    if act == "switch_window" and not s.get("name"):
        s["name"] = s.get("window") or s.get("app") or s.get("target") or ""
    if act == "open_app" and not s.get("app"):
        s["app"] = s.get("name") or s.get("target") or ""
    if act in ("paste_text", "type_text") and not s.get("text"):
        s["text"] = s.get("content") or s.get("value") or ""
    if act == "video_control" and not s.get("cmd"):
        s["cmd"] = s.get("command") or s.get("direction") or "play_pause"
    if act == "save_text_file":
        if not s.get("filename"):
            s["filename"] = s.get("name") or s.get("file") or s.get("title") or "note.txt"
        if "content" not in s or s.get("content") is None:
            s["content"] = s.get("text") or s.get("body") or ""
        if not s.get("folder"):
            s["folder"] = s.get("directory") or s.get("dir") or "downloads"
    if act == "set_reminder":
        if not s.get("message"):
            s["message"] = s.get("text") or s.get("task") or s.get("title") or ""
        if "delay_minutes" not in s and s.get("minutes") is not None:
            s["delay_minutes"] = s.get("minutes")
        if "delay_seconds" not in s and s.get("seconds") is not None:
            s["delay_seconds"] = s.get("seconds")
        if not s.get("at_time") and s.get("time"):
            s["at_time"] = s.get("time")
    if act == "run_routine" and not s.get("mode"):
        s["mode"] = s.get("routine") or s.get("name") or ""
    if act == "cancel_reminder" and not s.get("query"):
        s["query"] = s.get("target") or s.get("id") or s.get("name") or ""
    if act == "build_website":
        if not s.get("prompt"):
            s["prompt"] = s.get("description") or s.get("idea") or s.get("topic") or s.get("request") or ""
        if not s.get("site_name"):
            s["site_name"] = s.get("name") or s.get("brand") or s.get("title") or ""
        if not s.get("style_hint"):
            s["style_hint"] = s.get("style") or s.get("theme") or ""
        if not s.get("language"):
            s["language"] = "auto"
        s["quality"] = str(s.get("quality") or s.get("tier") or s.get("mode") or "medium").strip() or "medium"
        if "auto_launch" not in s:
            s["auto_launch"] = True
        s["port"] = _safe_int(s.get("port", 0), 0)
        s["backend_port"] = _safe_int(s.get("backend_port", 0), 0)
    if act == "open_site_project":
        if not s.get("project"):
            s["project"] = s.get("name") or s.get("slug") or s.get("site") or s.get("query") or ""
        s["port"] = _safe_int(s.get("port", 0), 0)
        s["backend_port"] = _safe_int(s.get("backend_port", 0), 0)
    if act == "edit_website":
        if not s.get("instruction"):
            s["instruction"] = s.get("prompt") or s.get("change") or s.get("description") or s.get("request") or ""
        if not s.get("project"):
            s["project"] = s.get("name") or s.get("slug") or s.get("site") or ""
        if not s.get("image_query"):
            s["image_query"] = s.get("image_search") or s.get("photo_query") or ""
        if not s.get("local_image"):
            s["local_image"] = s.get("image_file") or s.get("file_path") or ""
        s["quality"] = str(s.get("quality") or s.get("tier") or "medium").strip() or "medium"
    if act == "undo_website_edit":
        if not s.get("project"):
            s["project"] = s.get("name") or s.get("slug") or s.get("site") or ""
    return s



# ---- V7: বড় কাজ (১টা) বনাম সাইড কাজ + স্মার্ট মজার সীমা-বোঝা ($0 ক্রেডিট) ----
BIG_TASK_ACTIONS = {"build_website", "edit_website"}

import unicodedata as _bn_ud


def _bn_norm(s: str) -> str:
    return _bn_ud.normalize("NFC", (s or "").lower().strip())


_BUILD_VERBS = tuple(_bn_norm(x) for x in (
    "বানাও", "বানিয়ে", "বানিয়ে", "বানায়ে", "বানায়ে", "বানাতে", "বানা",
    "তৈরি কর", "তৈরি করে", "তৈরি", "ডেভেলপ",
    "make ", "build ", "create ", "develop ", "clone ",
))

_IMPOSSIBLE_AAA_GAMES = tuple(_bn_norm(x) for x in (
    "gta", "জিটিএ", "pubg", "পাবজি", "free fire", "ফ্রি ফায়ার", "ফ্রি ফায়ার",
    "call of duty", "valorant", "fortnite", "red dead", "cyberpunk", "elden ring",
    "ea fc", "fifa ", "100 player", "১০০ জন", "battle royale", "ব্যাটল রয়্যাল", "ব্যাটল রয়্যাল",
    "open world city", "ওপেন ওয়ার্ল্ড", "ওপেন ওয়ার্ল্ড", "mmorpg", "aaa game",
))

_IMPOSSIBLE_MEGA_APPS = tuple(_bn_norm(x) for x in (
    "windows os", "operating system", "অপারেটিং সিস্টেম",
    "photoshop", "ফটোশপ", "premiere pro", "after effects", "blender",
    "full facebook", "full instagram", "full youtube", "full uber", "full netflix",
    "real netflix", "real amazon", "full amazon", "amazon clone", "daraz clone",
    "আসল ফেসবুক", "আসল ইউটিউব", "আসল ইনস্টাগ্রাম", "আসল উবার", "আসল নেটফ্লিক্স", "আসল অ্যামাজন",
    "million users", "কোটি ইউজার", "video streaming server", "banking system", "ব্যাংকিং সিস্টেম",
))

_MINI_ALLOWED_HINTS = tuple(_bn_norm(x) for x in (
    "mini ", "মিনি ", "small ", "ছোট ", "type", "style", "মতো", "মত", "catalog", "ক্যাটালগ",
    "demo", "ডেমো", "showcase", "portfolio", "পোর্টফোলিও", "restaurant", "রেস্টুরেন্ট", "news", "নিউজ", "সংবাদ",
))

_BIG_TASK_USER_HINTS = tuple(_bn_norm(x) for x in (
    "ওয়েবসাইট বানা", "ওয়েবসাইট বানা", "সাইট বানা", "সাইট তৈরি", "পোর্টফোলিও বানা",
    "গেম বানা", "গেম তৈরি", "ওয়েবসাইট এডিট", "ওয়েবসাইট এডিট", "সাইট এডিট",
    "build website", "make website", "create website", "make a game", "build a game",
    "create a game", "edit website", "edit the site", "new website", "another website",
    "আরেকটা সাইট", "আরেকটা ওয়েবসাইট", "আরেকটা ওয়েবসাইট", "আরেকটা গেম", "নতুন গেম বানা",
))


def detect_impossible_big_request(user_text: str) -> str | None:
    low = _bn_norm(user_text)
    if not low:
        return None
    if not any(v in low for v in _BUILD_VERBS):
        return None
    if any(g in low for g in _IMPOSSIBLE_AAA_GAMES):
        return (
            "হাহা, দারুণ স্বপ্ন! তবে ওই মাপের গেম বানাতে শত শত ডেভেলপার আর কয়েক বছর সময় লাগে—"
            "আমার ল্যাপটপটাকে একটু দয়া করো! "
            "তার বদলে চাইলে এখনই তোমাকে ঝকঝকে একটা ৩ডি সিটি কার রেসিং বা ফাস্ট অ্যারেনা গেম বানিয়ে দিতে পারি। শুরু করবো?"
        )
    if any(a in low for a in _IMPOSSIBLE_MEGA_APPS):
        hard_blocks = tuple(_bn_norm(x) for x in (
            "windows os", "operating system", "অপারেটিং সিস্টেম",
            "photoshop", "ফটোশপ", "banking system", "ব্যাংকিং সিস্টেম",
            "million users", "কোটি ইউজার", "আসল অ্যামাজন", "real amazon",
        ))
        if any(m in low for m in _MINI_ALLOWED_HINTS) and not any(hard in low for hard in hard_blocks):
            return None
        return (
            "বাহ, বড় চিন্তা! তবে কোটি ইউজারের আসল প্ল্যাটফর্ম বা ভারী সফটওয়্যার এক বসাতে বানানো আমার একার জন্য একটু বেশি হয়ে যাবে—"
            "তাহলে তো বড় টেক কোম্পানিগুলোর চাকরি চলে যাবে! "
            "তবে চাইলে আমি এখনই ওটার একটা দারুণ ও কাজের মিনি ওয়েব ভার্সন (যেমন নেটফ্লিক্স-স্টাইল মুভি ক্যাটালগ, ছোট রেস্টুরেন্ট বা নিউজ পোর্টাল) বানিয়ে দিতে পারি। বলো, বানাবো?"
        )
    return None


def looks_like_new_big_task(user_text: str) -> bool:
    low = _bn_norm(user_text)
    return any(h in low for h in _BIG_TASK_USER_HINTS)


_COOL_TECH_REPLIES = (
    "হুম, ভেতরে ছোট একটা টেকনিক্যাল জট লেগেছে—চিন্তা নেই, লগে নোট রেখে দিয়েছি। আরেকবার বলো তো, ঠিক করে দিচ্ছি।",
    "একটু টেকনিক্যাল ঝামেলায় কাজটা থেমে গেল—ভেতরে ঠিক করার নোট রেখেছি। আরেকবার চেষ্টা করলে দারুণভাবে করে দেবো।",
    "সিস্টেমের ভেতরে ছোট একটা গ্লিচ এসেছে—আমি রিসেট করে নিচ্ছি। আবার বলো, এবার একদম ঠিকমতো বানিয়ে দেবো।",
)

_TECH_ERR_SIGNS = (
    "ধাপ '", "চালাতে এরর", "is not defined", "traceback", "nameerror", "typeerror",
    "keyerror", "attributeerror", "syntaxerror", "build_website", "edit_website",
    "runtime error", "exit code", "npm", "sqlite", "ব্যাকএন্ড ঠিক করা", "বিল্ড করা",
)


def _cool_error_reply(raw_err: str) -> str:
    txt = (raw_err or "").strip()
    if credit_tracker is not None:
        _ek, _ebn = credit_tracker.classify_api_error(txt)
        if _ek in ("no_credit", "offline", "auth", "budget", "rate_limit") and _ebn:
            return _ebn
    if txt:
        print(f"[JARVIS TECH ERR HIDDEN FROM VOICE] {txt[:240]}")
    low = txt.lower()
    if not txt or any(sig in low for sig in _TECH_ERR_SIGNS):
        import random as _rnd
        return _rnd.choice(_COOL_TECH_REPLIES)
    return clean_for_tts(txt) or _COOL_TECH_REPLIES[0]


class AIBrain:
    def __init__(self, callbacks: dict):
        self.cb = callbacks
        self.api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        self.model_name = os.environ.get("OPENROUTER_MODEL", "deepseek/deepseek-v4.1-flash").strip()
        self.fallback_model = os.environ.get("OPENROUTER_FALLBACK_MODEL", "openrouter/free").strip()
        self.vision_model = os.environ.get("OPENROUTER_VISION_MODEL", "qwen/qwen2.5-vl-72b-instruct").strip()

        key_ok = bool(
            self.api_key
            and len(self.api_key) > 12
            and "আপনার_" not in self.api_key
            and "এখানে_" not in self.api_key
        )
        self.key_preview = (self.api_key[:8] + "...") if key_ok else "MISSING"
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=3)

        self.client = None
        if key_ok:
            http_client = httpx.Client(timeout=16.0)
            self.client = OpenAI(
                base_url="https://openrouter.ai/api/v1",
                api_key=self.api_key,
                http_client=http_client,
                timeout=16.0,
                max_retries=1,
                default_headers={
                    "HTTP-Referer": "http://localhost",
                    "X-Title": "JARVIS Auntora Mark XIII-Universal",
                },
            )

        self.vision = OmniVisionEngine(BASE_DIR)
        self.vision.start_prewarm()

        self._live_vision_models: list[str] = []
        threading.Thread(target=self._discover_live_vision_models, daemon=True).start()

        self.gui_agent = UniversalGUIAgent(
            vision_engine=self.vision,
            client=self.client,
            get_vision_models_cb=self._vision_model_candidates,
            callbacks=self.cb,
        )

        self.web_builder = WebBuilder(callbacks=self.cb)

        browser_engine.register_visual_click_callback(self._visual_click_from_hook)

        self.past_session_summary = self._load_past_chat_summary()
        self.history = [{"role": "system", "content": PLANNER_SYSTEM_PROMPT}]

    def _visual_click_from_hook(self, target_desc: str, click_type: str = "left") -> tuple[bool, str]:
        return self._run_visual_interact(target=target_desc, click_type=click_type)

    def _load_past_chat_summary(self) -> str:
        try:
            recent = ltm.get_recent_history(limit=6)
            if not recent:
                return ""
            lines = []
            for m in recent:
                who = "অন্তরা" if m["role"] == "user" else "জার্ভিস"
                lines.append(f"{who}: {m['content'][:120]}")
            return "- আগের সেশনের শেষ কিছু কথা: " + " | ".join(lines)
        except Exception:
            return ""

    def _append_assistant_json(self, reply: str, steps: list):
        payload = json.dumps(
            {"reply": reply, "steps": steps, "need_followup": False},
            ensure_ascii=False,
        )
        self.history.append({"role": "assistant", "content": payload})

    def _recover_website_prompt(self, raw_prompt: str, user_text: str) -> str:
        """ইউজার শুধু 'হাই' বা 'মিডিয়াম' বললে আগের মেসেজ থেকে আসল ওয়েবসাইটের টপিক খুঁজে নেয়।"""
        cand = (raw_prompt or "").strip()
        if cand and cand.lower() not in QUALITY_ONLY_WORDS and len(cand.split()) > 1:
            return cand
        for msg in reversed(self.history[:-1]):
            if msg.get("role") == "user":
                prev = str(msg.get("content", "")).strip()
                if prev and prev.lower() not in QUALITY_ONLY_WORDS:
                    return prev
        return cand or user_text

    def _discover_live_vision_models(self):
        try:
            r = httpx.get("https://openrouter.ai/api/v1/models", timeout=8.0)
            data = r.json().get("data", []) if r.status_code == 200 else []
            live_image_ids: set[str] = set()
            for item in data:
                mid = str(item.get("id", "")).strip()
                arch = item.get("architecture") or {}
                in_mods = arch.get("input_modalities") or []
                mod_str = str(arch.get("modality", "")).lower()
                if mid and ("image" in in_mods or "image" in mod_str):
                    live_image_ids.add(mid)

            preferred = (
                "qwen/qwen2.5-vl-72b-instruct",
                "google/gemini-2.5-flash",
                "qwen/qwen2.5-vl-32b-instruct",
                "openai/gpt-4o-mini",
                "google/gemini-2.5-flash-lite",
                "google/gemma-3-27b-it",
            )
            picked = [m for m in preferred if m in live_image_ids]
            if not picked:
                picked = [
                    m for m in sorted(live_image_ids)
                    if any(k in m for k in ("qwen", "gemini", "gpt-4o", "gemma"))
                ][:5]

            self._live_vision_models = picked
            if picked:
                print(f"[JARVIS VISION MODELS] Live on OpenRouter: {picked[:4]}")
        except Exception as e:
            print(f"[JARVIS VISION DISCOVER] Skipped ({e})")

    def _vision_model_candidates(self) -> list[str]:
        dead = getattr(self.vision, "_dead_models", set())
        candidates = [
            self.vision_model,
            *self._live_vision_models,
            "qwen/qwen2.5-vl-72b-instruct",
            "google/gemini-2.5-flash",
            "google/gemma-3-27b-it",
            "openai/gpt-4o-mini",
        ]
        seen = []
        for m in candidates:
            if m and m not in seen and m not in dead:
                seen.append(m)
        return seen

    def shutdown(self):
        try:
            wb_inst = getattr(self, 'web_builder', None)
            if wb_inst is not None and hasattr(wb_inst, 'shutdown'):
                wb_inst.shutdown()
        except Exception:
            pass
        try:
            self.pool.shutdown(wait=False)
        except Exception:
            pass

    def _trim_history(self):
        if len(self.history) <= 13:
            return
        self.history = [self.history[0]] + self.history[-10:]

    def _build_full_context(self, user_text: str, force_ui_scan: bool = False) -> str:
        low = user_text.lower()
        parts = [
            pc_agent.get_live_context_summary(),
            f"- বর্তমান তারিখ ও সময়: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M (%A)')}",
        ]

        if self.web_builder.active_project_dir:
            parts.append(
                f"- বর্তমানে চালু ওয়েবসাইট প্রজেক্ট: {self.web_builder.active_project_dir.name} "
                f"(Port :{self.web_builder.active_front_port or 3000})"
            )
        try:
            _wb = getattr(self, "web_builder", None)
            _saved = _wb._list_project_dirs_sorted() if (_wb is not None and hasattr(_wb, "_list_project_dirs_sorted")) else []
            if _saved:
                _numbered = ", ".join(f"{i}. {d.name}" for i, d in enumerate(_saved[:10], 1))
                parts.append(f"- ডেস্কটপে সেভ করা JARVIS ওয়েবসাইট তালিকা (নতুন থেকে পুরোনো): {_numbered}")
        except Exception:
            pass

        cdp_line = cdp.get_page_context()
        if cdp_line:
            parts.append(cdp_line)

        ltm_block = ltm.build_long_term_context()
        if ltm_block:
            parts.append(ltm_block)

        if self.past_session_summary and len(self.history) <= 5:
            parts.append(self.past_session_summary)

        open_wins = workspace_engine.list_open_windows()
        if open_wins:
            w_list = ", ".join(w["title"][:32] for w in open_wins[:8])
            parts.append(f"- বর্তমানে খোলা উইন্ডোসমূহ: {w_list}")

        if any(h in low for h in SELECTED_TEXT_HINTS):
            sel = workspace_engine.grab_selected_text()
            if sel:
                parts.append(f'- সদ্য সিলেক্ট করা লেখা: "{sel[:700]}"')

        if force_ui_scan or any(h in low for h in UI_SCAN_HINTS):
            ui_line = workspace_engine.scan_active_ui_map(max_items=30, time_budget=0.55)
            if ui_line:
                parts.append(ui_line)

        mem_ctx = memory.build_context_block()
        if mem_ctx:
            parts.append(mem_ctx)

        return "\n".join(parts)

    def _call_model_once(self, model_id: str, messages: list) -> str:
        if credit_tracker is not None:
            _over, _spent, _lim = credit_tracker.is_over_budget()
            if _over:
                raise RuntimeError(f'দৈনিক ক্রেডিট লিমিট (${_lim:.2f}) পূর্ণ হয়েছে (আজ খরচ: ${_spent:.2f})')
        extra = {
            "reasoning": {"effort": "none"},
            "provider": {"sort": "throughput"},
        }
        try:
            resp = self.client.chat.completions.create(
                model=model_id,
                messages=messages,
                max_tokens=650,
                temperature=0.2,
                stream=False,
                timeout=13.0,
                response_format={"type": "json_object"},
                extra_body=extra,
            )
            if credit_tracker is not None:
                try:
                    credit_tracker.record_usage(model_id, getattr(resp, 'usage', None), tag='brain')
                except Exception:
                    pass
            return (resp.choices[0].message.content or "").strip()
        except Exception as e:
            err_s = str(e).lower()
            if "400" in err_s or "response_format" in err_s or "reasoning" in err_s or "json" in err_s:
                resp = self.client.chat.completions.create(
                    model=model_id,
                    messages=messages,
                    max_tokens=650,
                    temperature=0.2,
                    stream=False,
                    timeout=13.0,
                )
                return (resp.choices[0].message.content or "").strip()
            raise

    def _call_with_hard_timeout(self, messages: list, sid: int, abort_ev: threading.Event) -> str:
        models = [self.model_name]
        if self.fallback_model and self.fallback_model != self.model_name:
            models.append(self.fallback_model)

        last_err = None
        for idx, m in enumerate(models):
            if not self.cb["is_current"](sid, abort_ev):
                return ""
            fut = self.pool.submit(self._call_model_once, m, messages)
            try:
                return fut.result(timeout=14.0)
            except concurrent.futures.TimeoutError:
                last_err = TimeoutError(f"মডেল ({m}) ১৪ সেকেন্ডে উত্তর দেয়নি")
                print(f"[JARVIS TIMEOUT] {m}")
                if idx + 1 < len(models):
                    self.cb["subtitle"]("প্রাইমারি মডেল ধীর, ব্যাকআপ মডেলে যাচ্ছি...")
                    continue
            except Exception as e:
                last_err = e
                root = repr(getattr(e, "__cause__", None) or e)
                print(f"[JARVIS API ERROR] {m}: {e} | CAUSE: {root}")
                if credit_tracker is not None:
                    ek, ebn = credit_tracker.classify_api_error(e)
                    if ek in ("no_credit", "offline", "auth", "budget") and ebn:
                        raise RuntimeError(ebn) from e
                    if ek == "rate_limit":
                        if idx + 1 < len(models):
                            self.cb["subtitle"]("সার্ভার ব্যস্ত, ব্যাকআপ মডেলে যাচ্ছি...")
                            time.sleep(1.5)
                            continue
                        raise RuntimeError(ebn) from e
                if idx + 1 < len(models):
                    self.cb["subtitle"]("ব্যাকআপ মডেলে চেষ্টা করছি...")
                    continue
        raise last_err

    def _ocr_pdf_pages_with_vision(self, filename: str, page_b64_list: list[str]) -> str:
        """স্ক্যান করা ছবির PDF পৃষ্ঠাগুলো Vision মডেল দিয়ে পড়ে আসল টেক্সট/তথ্য বের করে।"""
        if self.client is None or not page_b64_list:
            return ""

        self.cb["badge"]("PDF OCR 👁️")
        self.cb["subtitle"](f"স্ক্যান করা PDF '{filename[:22]}' চোখ দিয়ে পড়ছি...")

        content_parts = [
            {
                "type": "text",
                "text": (
                    f"These are scanned pages from the PDF document '{filename}'. "
                    "Extract all readable text, headings, course names, schedules, dates, tables, "
                    "and key information accurately in plain text (preserve exact numbers, times, and names)."
                ),
            }
        ]
        for b64 in page_b64_list[:4]:
            content_parts.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
            })

        for m in self._vision_model_candidates():
            try:
                fut = self.pool.submit(
                    lambda model_id=m: self.client.chat.completions.create(
                        model=model_id,
                        timeout=22.0,
                        max_tokens=1100,
                        temperature=0.0,
                        messages=[{"role": "user", "content": content_parts}],
                    )
                )
                resp = fut.result(timeout=24.0)
                text = (resp.choices[0].message.content or "").strip()
                if text:
                    print(f"[JARVIS PDF OCR] Model={m} | Extracted {len(text)} chars from {filename}")
                    return text
            except Exception as e:
                print(f"[JARVIS PDF OCR ERR] {m}: {e}")
                if "404" in str(e) or "no longer available" in str(e).lower():
                    self.vision._dead_models.add(m)
                continue
        return ""

    def _analyze_screen(self, question: str) -> tuple[bool, str]:
        self.cb["subtitle"]("স্ক্রিন দেখছি ও বিশ্লেষণ করছি...")
        try:
            img = self.cb["capture_screen"]()
            img.thumbnail((1536, 1536))
            buf = io.BytesIO()
            img.convert("RGB").save(buf, format="JPEG", quality=85)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")

            last_err = None
            for m in self._vision_model_candidates():
                try:
                    fut = self.pool.submit(
                        lambda model_id=m: self.client.chat.completions.create(
                            model=model_id,
                            timeout=16.0,
                            max_tokens=650,
                            messages=[{
                                "role": "user",
                                "content": [
                                    {
                                        "type": "text",
                                        "text": f"অন্তরার ল্যাপটপ স্ক্রিন দেখে স্বাভাবিক কথ্য বাংলায় পরিষ্কার উত্তর দাও (মার্কডাউন ছাড়া)। ইমেইল, মেসেজ বা লেখা পড়তে বললে প্রেরক, বিষয় ও মূল বক্তব্য স্পষ্টভাবে পড়ে শোনাও; নাহলে ২-৪ বাক্যে সংক্ষেপে বলো: {question}",
                                    },
                                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                                ],
                            }],
                        )
                    )
                    resp = fut.result(timeout=17.0)
                    return True, clean_for_tts(resp.choices[0].message.content or "স্ক্রিন বোঝা যায়নি।")
                except Exception as e:
                    last_err = e
                    print(f"[JARVIS SCREEN VISION ERR] {m}: {e}")
                    if "404" in str(e) or "no longer available" in str(e).lower():
                        self.vision._dead_models.add(m)
                    continue
            raise last_err
        except Exception as e:
            print("[JARVIS VISION ERROR]", e)
            return False, f"স্ক্রিন বিশ্লেষণে সমস্যা হয়েছে: {str(e)[:70]}"

    def _run_visual_interact(self, target: str, click_type: str = "left", text: str = "", press_enter: bool = False) -> tuple[bool, str]:
        self.cb["badge"]("RTX VISION 👁️")
        self.cb["subtitle"](f"চোখ দিয়ে '{target[:26]}' খুঁজছি...")
        img = self.cb["capture_screen"]()
        ok, msg = self.vision.ground_and_interact(
            client=self.client,
            vision_models=self._vision_model_candidates(),
            img=img,
            target_desc=target,
            click_type=click_type,
            type_text=text,
            press_enter=press_enter,
        )
        if ok and "short bangla name" in (msg or "").lower():
            msg = "ঠিক জায়গায় কাজ করে দিয়েছি।"
        return ok, msg

    def _execute_step(self, raw_step: dict, sid: int, abort_ev: threading.Event, user_text: str = "") -> tuple[bool, str, str | None]:
        if not isinstance(raw_step, dict) or not self.cb["is_current"](sid, abort_ev):
            return False, "ধাপটি বাতিল হয়েছে।", None

        step = normalize_step(raw_step)
        act = step.get("action", "")
        if jarvis_fx is not None and act and act not in ("build_website", "edit_website"):
            try:
                jarvis_fx.trigger_power("power", f"⚡ {act.replace('_', ' ').upper()}")
            except Exception:
                pass

        if act == "gui_agent":
            goal = str(step.get("goal", "")).strip() or user_text
            max_steps = _safe_int(step.get("max_steps", 8), 8)
            ok, msg = self.gui_agent.run(goal=goal, sid=sid, abort_ev=abort_ev, max_steps=max_steps)
            return ok, msg, None

        if act == "open_cdp_chrome":
            ok, msg = cdp.launch_debug_chrome(url=str(step.get("url", "")).strip())
            return ok, msg, None

        if act == "web_search":
            self.cb["badge"]("WEB 🔍")
            self.cb["subtitle"]("ইন্টারনেট থেকে লাইভ তথ্য খুঁজছি...")
            data = knowledge_engine.search_live_web(str(step.get("query", "")))
            return True, "", f"[লাইভ ওয়েব সার্চ]\n{data}"

        if act == "get_weather":
            self.cb["badge"]("WEATHER ☁️")
            self.cb["subtitle"]("লাইভ আবহাওয়া দেখছি...")
            data = knowledge_engine.get_live_weather(str(step.get("city", "")))
            return True, "", f"[লাইভ আবহাওয়া]\n{data}"

        if act == "read_document":
            self.cb["badge"]("READER 📄")
            self.cb["subtitle"]("ডকুমেন্টটি পড়ে দেখছি...")
            data = knowledge_engine.read_document_smart(
                query=str(step.get("query", "")),
                latest=bool(step.get("latest", False)),
                file_type=str(step.get("file_type", "")),
                vision_ocr_cb=self._ocr_pdf_pages_with_vision,
            )
            return True, "", f"[ডকুমেন্টের বিষয়বস্তু]\n{data}"

        if act == "remember_fact":
            ok, msg = ltm.remember(
                key=str(step.get("key", "")),
                value=str(step.get("value", "")),
                category=str(step.get("category", "general")),
            )
            return ok, msg, None

        if act == "forget_fact":
            ok, msg = ltm.forget(str(step.get("query", "")))
            return ok, msg, None

        if act == "visual_click":
            target = str(step.get("target", "")).strip()
            if not target:
                return False, "কীসে ক্লিক করতে হবে তা স্পষ্ট ছিল না।", None
            ok, msg = self._run_visual_interact(target=target, click_type=str(step.get("click_type", "left")))
            return ok, msg, None

        if act == "visual_type":
            target = str(step.get("target", "")).strip()
            txt = str(step.get("text", "")).strip()
            if not target or not txt:
                return False, "কোথায় কী লিখতে হবে তা পরিষ্কার ছিল না।", None
            ok, msg = self._run_visual_interact(
                target=target,
                click_type="left",
                text=txt,
                press_enter=bool(step.get("press_enter", False)),
            )
            return ok, msg, None

        if act == "video_control":
            ok, msg = browser_engine.control_video_player(
                cmd=str(step.get("cmd", "play_pause")),
                seconds=_safe_int(step.get("seconds", 5), 5),
                percent=(_safe_int(step["percent"]) if step.get("percent") is not None else None),
            )
            return ok, msg, None

        if act == "seek_timestamp":
            ok, msg = browser_engine.seek_to_timestamp(
                hours=_safe_int(step.get("hours", 0), 0),
                minutes=_safe_int(step.get("minutes", 0), 0),
                seconds=_safe_int(step.get("seconds", 0), 0),
            )
            return ok, msg, None

        if act == "same_tab_url":
            url = str(step.get("url", "")).strip()
            ok, msg = browser_engine.open_url_smart_reusing_tab(url, force_same_tab=True)
            return ok, msg, None

        if act == "wait":
            sec = min(max(_safe_float(step.get("sec", 1.0), 1.0), 0.2), 5.0)
            end_t = time.time() + sec
            while time.time() < end_t and self.cb["is_current"](sid, abort_ev):
                time.sleep(0.1)
            return True, "", None

        if act == "switch_window":
            name = str(step.get("name", "")).strip()
            ok, msg = workspace_engine.switch_to_window_by_name(name)
            if ok:
                hwnd = getattr(pc_agent.focus_tracker, "last_hwnd", 0)
                if hwnd:
                    browser_engine.force_foreground_window(hwnd)
            return ok, msg, None

        if act == "open_chrome_profile":
            prof = str(step.get("profile", "")).strip()
            ok, msg = pc_agent.open_chrome_profile(prof, str(step.get("url", "")))
            if ok and prof:
                memory.set_active_profile(prof)
            return ok, msg, None

        if act == "open_app":
            app_name = str(step.get("app", "")).strip()
            ok, msg = _launch_windows_start_app(app_name)
            if not ok:
                ok, msg = pc_agent.open_any_application(app_name)
            if ok and app_name:
                time.sleep(0.85)
                sw_ok, _ = workspace_engine.switch_to_window_by_name(app_name)
                if not sw_ok:
                    fg = ctypes.windll.user32.GetForegroundWindow()
                    fg_title = _get_hwnd_title(fg).lower()
                    if fg and "jarvis" not in fg_title and hasattr(pc_agent.focus_tracker, "last_hwnd"):
                        pc_agent.focus_tracker.last_hwnd = fg
            return ok, msg, None

        if act == "save_text_file":
            filename = str(step.get("filename", "")).strip() or "note.txt"
            content = str(step.get("content", ""))
            folder = str(step.get("folder", "downloads")).strip().lower()

            # কনটেন্ট খালি থাকলে অ্যাক্টিভ এডিটর (যেমন Notepad) থেকে নিজেই লেখা তুলে নেবে
            if not content.strip():
                old_clip = browser_engine.get_windows_clipboard()
                pc_agent.send_hotkey_to_target("ctrl", "a")
                time.sleep(0.08)
                pc_agent.send_hotkey_to_target("ctrl", "c")
                time.sleep(0.14)
                content = browser_engine.get_windows_clipboard()
                if old_clip and content == old_clip:
                    time.sleep(0.08)
                    content = browser_engine.get_windows_clipboard()

            folder_map = {
                "downloads": Path.home() / "Downloads",
                "desktop": Path.home() / "Desktop",
                "documents": Path.home() / "Documents",
            }
            target_dir = folder_map.get(folder, Path.home() / "Downloads")
            target_dir.mkdir(parents=True, exist_ok=True)

            clean_name = re.sub(r'[<>:"/\\|?*]', "_", filename).strip(". ") or "note"
            if "." not in clean_name:
                clean_name += ".txt"

            out_path = target_dir / clean_name
            out_path.write_text(content, encoding="utf-8")
            return True, f"'{clean_name}' ফাইলটি {target_dir.name} ফোল্ডারে সেভ করে দিয়েছি।", None

        if act == "open_website":
            prof = str(step.get("profile", "")).strip() or memory.get_active_profile()
            site = str(step.get("site", "")).strip()
            url = pc_agent.resolve_site_url(site)
            if url:
                ok, msg = browser_engine.open_url_smart_reusing_tab(url, profile=prof, reuse_same_site=True)
            else:
                ok, msg = pc_agent.open_website(site, prof)
            return ok, msg, None

        if act == "open_url":
            url = str(step.get("url", "")).strip()
            if not url:
                return False, "সঠিক URL পাওয়া যায়নি।", None
            ok, msg = browser_engine.open_url_smart_reusing_tab(url, profile=str(step.get("profile", "")), reuse_same_site=True)
            return ok, msg, None

        # ব্যাকওয়ার্ড-কম্প্যাটিবিলিটি হ্যান্ডলার
        if act == "ask_chatgpt":
            ok, msg = workspace_engine.open_chatgpt_with_prompt(
                str(step.get("prompt", "")), profile=str(step.get("profile", ""))
            )
            return ok, msg, None

        if act == "facebook_search":
            ok, msg = workspace_engine.search_facebook(
                str(step.get("query", "")), profile=str(step.get("profile", ""))
            )
            return ok, msg, None

        if act == "youtube_search_play":
            ok, msg = media_engine.search_and_index_youtube(
                str(step.get("query", "")),
                autoplay=bool(step.get("autoplay", False)),
                profile=str(step.get("profile", "")).strip(),
            )
            return ok, msg, None

        if act == "play_youtube_index":
            idx = max(1, _safe_int(step.get("index", 1), 1)) - 1
            ok, msg = browser_engine.open_youtube_index_smart(idx)
            return ok, msg, None

        if act == "google_search":
            q = media_engine.clean_search_query(str(step.get("query", "")))
            prof = str(step.get("profile", "")).strip() or memory.get_active_profile()
            ok, msg = pc_agent.search_web(q, platform="google", profile_query=prof)
            return ok, msg, None

        if act == "find_file":
            ok, msg = workspace_engine.find_and_open_file(
                str(step.get("query", "")), auto_open=bool(step.get("open", True))
            )
            return ok, msg, None

        if act == "latest_download":
            ok, msg = workspace_engine.open_latest_download(str(step.get("file_type", "")))
            return ok, msg, None

        if act == "open_file_index":
            idx = max(1, _safe_int(step.get("index", 1), 1)) - 1
            ok, msg = workspace_engine.open_file_by_index(idx)
            return ok, msg, None

        if act == "click_ui_id":
            elem_id = _safe_int(step.get("id", 0), 0)
            el = memory.get_ui_element(elem_id)
            ok, msg = workspace_engine.click_ui_by_id(elem_id)
            if not ok and el and el.get("name"):
                ok, msg = self._run_visual_interact(target=el["name"], click_type="left")
            return ok, msg, None

        if act == "click_ui":
            target = str(step.get("target", "")).strip()
            ok, msg = pc_agent.click_ui_element(target)
            if not ok and target:
                ok, msg = self._run_visual_interact(target=target, click_type="left")
            return ok, msg, None

        if act in ("paste_text", "type_text"):
            ok, msg = pc_agent.type_unicode_into_target(str(step.get("text", "")))
            return ok, msg, None

        if act == "press_key":
            key = str(step.get("key", "")).strip().lower()
            if key in ("enter", "tab", "f5", "space", "escape", "backspace", "up", "down", "left", "right"):
                pc_agent.press_key_on_target(key)
                return True, "", None
            return False, f"অজানা কী: {key}", None

        if act == "hotkey":
            keys = [str(k).strip().lower() for k in (step.get("keys") or []) if k]
            if not keys:
                return False, "সঠিক শর্টকাট পাওয়া যায়নি।", None
            if set(keys) == {"alt", "f4"}:
                if not self.cb["ask_confirm"]("বর্তমান উইন্ডো বন্ধ করব?", sid):
                    return False, "উইন্ডো বন্ধ করিনি।", None
            pc_agent.send_hotkey_to_target(*keys)
            return True, "", None

        if act == "scroll":
            amt = _safe_int(step.get("amount", -600), -600)
            pc_agent.scroll_target(max(-2000, min(2000, amt)))
            return True, "", None

        if act == "volume":
            mode = str(step.get("mode", "up")).lower()
            val = _safe_int(step.get("value", 5), 5)
            if mode == "set":
                ok, msg = pc_agent.set_exact_volume(val)
            elif mode == "up":
                ok, msg = pc_agent.media_or_volume_action("volume_up", steps=val)
            elif mode == "down":
                ok, msg = pc_agent.media_or_volume_action("volume_down", steps=val)
            elif mode == "mute":
                ok, msg = pc_agent.media_or_volume_action("mute")
            else:
                return False, "ভলিউম মোড বোঝা যায়নি।", None
            return ok, msg, None

        if act == "brightness":
            ok, msg = pc_agent.set_brightness(_safe_int(step.get("percent", 60), 60), relative=False)
            return ok, msg, None

        if act == "media":
            ok, msg = pc_agent.media_or_volume_action(str(step.get("cmd", "play_pause")).lower())
            return ok, msg, None

        if act == "copy_clipboard":
            pc_agent.set_windows_clipboard(str(step.get("text", "")))
            return True, "ক্লিপবোর্ডে কপি করেছি।", None

        if act == "take_screenshot":
            msg = self.cb["take_screenshot"]()
            return True, str(msg or ""), None

        if act == "window":
            cmd = str(step.get("cmd", "")).lower()
            if cmd == "show_desktop":
                pc_agent.send_hotkey_to_target("win", "d")
                return True, "", None
            if cmd == "close_active":
                if self.cb["ask_confirm"]("বর্তমান উইন্ডো বন্ধ করব?", sid):
                    pc_agent.send_hotkey_to_target("alt", "f4")
                    return True, "", None
                return False, "উইন্ডো বন্ধ করিনি।", None
            if cmd == "lock_screen":
                if self.cb["ask_confirm"]("ল্যাপটপ লক করব?", sid):
                    ctypes.windll.user32.LockWorkStation()
                    return True, "", None
                return False, "ল্যাপটপ লক করিনি।", None
            return False, f"অজানা উইন্ডো কমান্ড: {cmd}", None

        # ---- Phase 4: Living OS (রিমাইন্ডার, স্মার্ট রুটিন ও গার্ডিয়ান) ----
        living_os = self.cb.get("living_os")

        if act == "set_reminder":
            if living_os is None:
                return False, "রিমাইন্ডার ইঞ্জিন চালু নেই।", None
            self.cb["badge"]("REMINDER ⏰")
            ok, msg = living_os.add_reminder(
                message=str(step.get("message", "")),
                delay_minutes=_safe_float(step.get("delay_minutes", 0), 0.0),
                delay_seconds=_safe_float(step.get("delay_seconds", 0), 0.0),
                at_time=str(step.get("at_time", "")),
            )
            return ok, msg, None

        if act == "list_reminders":
            if living_os is None:
                return False, "রিমাইন্ডার ইঞ্জিন চালু নেই।", None
            self.cb["badge"]("REMINDER ⏰")
            ok, msg = living_os.list_reminders()
            return ok, msg, None

        if act == "cancel_reminder":
            if living_os is None:
                return False, "রিমাইন্ডার ইঞ্জিন চালু নেই।", None
            self.cb["badge"]("REMINDER ⏰")
            ok, msg = living_os.cancel_reminder(str(step.get("query", "")))
            return ok, msg, None

        if act == "run_routine":
            if living_os is None:
                return False, "রুটিন ইঞ্জিন চালু নেই।", None
            self.cb["badge"]("ROUTINE ⚡")
            self.cb["subtitle"]("স্মার্ট রুটিন চালু করছি...")
            ok, msg = living_os.run_routine(str(step.get("mode", "")))
            return ok, msg, None

        if act == "system_health":
            if living_os is None:
                return False, "সিস্টেম মনিটর চালু নেই।", None
            self.cb["badge"]("HEALTH 🛡️")
            return True, living_os.get_system_health_report(), None

        if act == "watchdog_control":
            if living_os is None:
                return False, "গার্ডিয়ান ইঞ্জিন চালু নেই।", None
            self.cb["badge"]("GUARDIAN 🛡️")
            ok, msg = living_os.set_watchdog(
                enabled=bool(step.get("enabled", True)),
                quiet_minutes=_safe_int(step.get("quiet_minutes", 0), 0),
            )
            return ok, msg, None

        # ---- Phase 5: মাল্টি-পেজ ওয়েবসাইট বিল্ডার, লাইভ এডিটর ও আনডু (V4) ----
        if act == "build_website":
            prompt_txt = self._recover_website_prompt(str(step.get("prompt", "")), user_text)
            quality_txt = str(step.get("quality", "medium")).strip() or "medium"
            self.cb["badge"]("WEB BUILD 🛠️")
            self.cb["subtitle"]("মাল্টি-পেজ ফুল-স্ট্যাক ওয়েবসাইট বানানো শুরু করছি...")

            # JARVIS-এর মেমোরি থেকে ইউজারের আসল নাম ও পরিচয় সংগ্রহ করা
            default_owner = os.environ.get("JARVIS_OWNER_NAME", "").strip() or "অন্তরা (Auntora)"
            ltm_facts = ""
            try:
                ltm_facts = ltm.build_long_term_context() or ""
            except Exception:
                ltm_facts = ""
            owner_ctx = f"Default User Name: {default_owner}"
            if ltm_facts:
                owner_ctx += f"\n{ltm_facts[:850]}"

            ok, msg = self.web_builder.build_website(
                prompt=prompt_txt,
                site_name=str(step.get("site_name", "")).strip(),
                style_hint=str(step.get("style_hint", "")).strip(),
                language=str(step.get("language", "auto")).strip() or "auto",
                quality=quality_txt,
                auto_launch=bool(step.get("auto_launch", True)),
                port=_safe_int(step.get("port", 0), 0),
                backend_port=_safe_int(step.get("backend_port", 0), 0),
                owner_context=owner_ctx,
                sid=sid,
                abort_ev=abort_ev,
            )
            return ok, msg, None

        if act == "open_site_project":
            proj_q = str(step.get("project", "")).strip()
            ok, msg = self.web_builder.launch_project(
                project_query=proj_q,
                port=_safe_int(step.get("port", 0), 0),
                backend_port=_safe_int(step.get("backend_port", 0), 0),
                sid=sid,
                abort_ev=abort_ev,
            )
            return ok, msg, None

        if act == "edit_website":
            inst = str(step.get("instruction", "")).strip() or user_text
            ok, msg = self.web_builder.edit_website(
                instruction=inst,
                project_query=str(step.get("project", "")).strip(),
                image_query=str(step.get("image_query", "")).strip(),
                local_image=str(step.get("local_image", "")).strip(),
                quality=str(step.get("quality", "medium")).strip() or "medium",
                sid=sid,
                abort_ev=abort_ev,
            )
            return ok, msg, None

        if act == "undo_website_edit":
            proj_q = str(step.get("project", "")).strip()
            ok, msg = self.web_builder.undo_last_edit(project_query=proj_q)
            return ok, msg, None

        if act == "analyze_screen":
            q = str(step.get("question", "স্ক্রিনে কী আছে সংক্ষেপে বলো।"))
            ok, ans = self._analyze_screen(q)
            return ok, ans, None

        print(f"[JARVIS STEP UNKNOWN] {raw_step}")
        return False, f"অচেনা অ্যাকশন '{act}' চালানো যায়নি।", None

    def _run_steps_verified(self, steps: list, sid: int, abort_ev: threading.Event, user_text: str = "") -> tuple[list[str], list[str], str]:
        observations: list[str] = []
        failures: list[str] = []
        direct_speech = ""
        capped = steps[:6]

        for idx, step in enumerate(capped, start=1):
            if not self.cb["is_current"](sid, abort_ev):
                return observations, failures, direct_speech

            norm = normalize_step(step)
            act = norm.get("action", "")
            has_next = idx < len(capped)
            before_fp = ScreenVerifier.snapshot() if (has_next and act in TRANSITION_ACTIONS) else None

            try:
                ok, msg, obs = self._execute_step(norm, sid, abort_ev, user_text=user_text)
            except Exception as e:
                ok, msg, obs = False, f"ধাপ '{act}' চালাতে এরর হয়েছে: {str(e)[:75]}", None
                print(f"[JARVIS STEP CRASH] {act}: {e}")

            status = "OK" if ok else "FAIL"
            print(f"[JARVIS STEP {idx}/{len(capped)}] {act} -> {status} | {msg[:90]}")

            if obs:
                observations.append(obs)
            if not ok:
                failures.append(msg or f"'{act}' কাজটি সম্পন্ন হয়নি।")
                break
            elif act in (
                "analyze_screen", "gui_agent", "open_cdp_chrome", "save_text_file",
                "set_reminder", "list_reminders", "cancel_reminder",
                "run_routine", "system_health", "watchdog_control",
                "build_website", "open_site_project", "edit_website", "undo_website_edit",
            ) and msg:
                direct_speech = msg

            if ok and before_fp is not None and self.cb["is_current"](sid, abort_ev):
                ScreenVerifier.wait_for_change(before_fp, timeout=2.5, min_wait=0.25)

        return observations, failures, direct_speech

    def _looks_like_unfulfilled_promise(self, user_text: str, reply: str, valid_json: bool) -> bool:
        low_r = (reply or "").lower().strip()
        low_u = (user_text or "").lower().strip()
        if valid_json and low_r.endswith("?"):
            return False
        if any(cue in low_r for cue in ACTION_PROMISE_CUES):
            return True
        if any(h in low_u for h in USER_ACTION_INTENT_CUES):
            return True
        return False

    def _ensure_big_task_state(self):
        if not hasattr(self, "_big_task_lock"):
            self._big_task_lock = threading.Lock()
            self._big_task_active = False
            self._big_task_label = ""
            self._big_task_prompt = ""
            self._big_task_abort = None
            self._big_task_started = 0.0
            self.on_big_task_done = None
            self.on_power_fx = None
        elif not hasattr(self, "_big_task_prompt"):
            self._big_task_prompt = ""

    def is_big_task_running(self) -> bool:
        self._ensure_big_task_state()
        with self._big_task_lock:
            return bool(self._big_task_active)

    def get_big_task_status(self) -> str:
        self._ensure_big_task_state()
        with self._big_task_lock:
            if not self._big_task_active:
                return "এখন ব্যাকগ্রাউন্ডে কোনো বড় কাজ চলছে না। কী বানাব বলো!"
            mins = max(1, int((time.time() - self._big_task_started) // 60))
            secs = int((time.time() - self._big_task_started) % 60)
            elapsed_txt = f"{mins} মিনিট" if (time.time() - self._big_task_started) >= 60 else f"{secs} সেকেন্ড"
            return (
                f"ব্যাকগ্রাউন্ডে '{self._big_task_label}' কাজটা প্রায় {elapsed_txt} ধরে চলছে। "
                "শেষ হলেই আমি নিজে তোমাকে জানিয়ে দেব।"
            )

    def cancel_big_task(self) -> tuple[bool, str]:
        self._ensure_big_task_state()
        with self._big_task_lock:
            if not self._big_task_active:
                return False, "এখন কোনো বড় কাজ চলছে না।"
            label = self._big_task_label
            if self._big_task_abort is not None:
                self._big_task_abort.set()
            self._big_task_active = False
            self._big_task_label = ""
        return True, f"ঠিক আছে, '{label}'-এর বড় কাজটা বাতিল করে দিয়েছি।"

    def _start_big_task_background(self, steps: list, start_reply: str, user_text: str):
        self._ensure_big_task_state()
        first_act = normalize_step(steps[0]).get("action", "build_website") if steps else "build_website"
        label = "ওয়েবসাইট/গেম এডিট" if first_act == "edit_website" else "নতুন ওয়েবসাইট/গেম বিল্ড"
        big_abort = threading.Event()

        with self._big_task_lock:
            self._big_task_active = True
            self._big_task_label = label
            self._big_task_prompt = (user_text or "").strip()[:220]
            self._big_task_abort = big_abort
            self._big_task_started = time.time()

        def _bg_worker():
            final_msg = ""
            badge = "DONE ✅"
            try:
                if callable(self.on_power_fx):
                    try:
                        self.on_power_fx("coding_start", label)
                    except Exception:
                        pass
                _, failures, direct_speech = self._run_steps_verified(
                    steps,
                    sid=-1,
                    abort_ev=big_abort,
                    user_text=user_text,
                )
                if big_abort.is_set():
                    return
                if failures:
                    final_msg = _cool_error_reply(failures[0])
                    badge = "WARN ⚠️"
                elif direct_speech:
                    final_msg = direct_speech
                else:
                    final_msg = start_reply or "বড় কাজটা সফলভাবে শেষ হয়ে গেছে!"
            except Exception as e:
                final_msg = _cool_error_reply(str(e))
                badge = "WARN ⚠️"
            finally:
                with self._big_task_lock:
                    if self._big_task_abort is big_abort:
                        self._big_task_active = False
                        self._big_task_label = ""
                        self._big_task_prompt = ""
                        self._big_task_abort = None
                if callable(self.on_power_fx):
                    try:
                        self.on_power_fx("coding_end", badge)
                    except Exception:
                        pass

            if final_msg and not big_abort.is_set():
                self._append_assistant_json(final_msg, steps)
                ltm.log_message("assistant", final_msg)
                if callable(self.on_big_task_done):
                    self.on_big_task_done(final_msg, badge)
                else:
                    self.cb["subtitle"](final_msg)

        threading.Thread(target=_bg_worker, daemon=True).start()

    def run_plan(self, user_text: str, sid: int, abort_ev: threading.Event):
        self._ensure_big_task_state()
        if not self.cb["is_current"](sid, abort_ev):
            return

        # 1. Impossible huge game/app request -> $0 fun smart reply
        barrier_reply = detect_impossible_big_request(user_text)
        if barrier_reply:
            self.cb["badge"]("SMART 🛡️")
            self.history.append({"role": "user", "content": user_text})
            self._append_assistant_json(barrier_reply, [])
            ltm.log_message("user", user_text)
            ltm.log_message("assistant", barrier_reply)
            self.cb["speak"](sid, barrier_reply)
            self.cb["done"](sid)
            return

        # 2. If a build is running and user asks to start ANOTHER new build (not just asking a question)
        low_u = (user_text or "").lower()
        asking_about_current = any(
            q in low_u for q in ("কি বানাতে", "কী বানাতে", "বানাচ্ছ", "এটা কি", "এটা কী", "কোন টাইপ", "কতদূর", "what are you", "what did i")
        )
        if self.is_big_task_running() and looks_like_new_big_task(user_text) and not asking_about_current:
            wait_msg = (
                f"আরে, এখন তো ব্যাকগ্রাউন্ডে '{self._big_task_label}' চলছে! "
                "একবারে আমি একটা বড় কাজই মন দিয়ে করি। এটা শেষ হলেই পরেরটায় হাত দেবো—"
                "ততক্ষণ চাইলে ক্রোম খোলা, ফাইল এক্সপ্লোরার বা ভলিউম বদলানোর মতো ছোট কাজ বলতে পারো।"
            )
            self.cb["badge"]("BUSY ⏳")
            self.cb["speak"](sid, wait_msg)
            self.cb["done"](sid)
            return

        if self.client is None:
            self.cb["state"]("idle")
            self.cb["subtitle"](".env ফাইলে সঠিক OPENROUTER_API_KEY পাওয়া যায়নি।")
            return

        self.cb["state"]("thinking")
        self.cb["subtitle"]("প্ল্যান করছি...")

        self.history.append({"role": "user", "content": user_text})
        self._trim_history()
        ltm.log_message("user", user_text)

        observations: list[str] = []

        try:
            for round_idx in range(2):
                if not self.cb["is_current"](sid, abort_ev):
                    return

                full_ctx = self._build_full_context(
                    user_text,
                    force_ui_scan=(round_idx == 1 and not observations),
                )
                game_routing_rule = (
                    "জরুরি নিয়ম:\n"
                    "১) গেম বা ওয়েবসাইট বানাতে কখনোই save_text_file দেবে না, সবসময় build_website দেবে।\n"
                    "২) ইউজার নতুন ওয়েবসাইট (গেম নয়) বানাতে বললে এবং আগে থেকেই সিঙ্গেল-পেজ না মাল্টি-পেজ ও কোয়ালিটি (মিডিয়াম/হাই) না বলে থাকলে, কাজ শুরু করার আগে এক লাইনে সংক্ষেপে জিজ্ঞেস করো: সাইটটা সিঙ্গেল-পেজ চাও নাকি মাল্টি-পেজ, আর মিডিয়াম নাকি হাই কোয়ালিটিতে বানাবো? (বলে দিলে আর জিজ্ঞেস করবে না।)\n"
                    "৩) ইউজার যদি কোনো জনপ্রিয় ওয়েব সার্ভিস বা অ্যাপ খুলতে বলে (যেমন ChatGPT, Gemini, Claude, Gmail, Google Drive, Excel, Docs, GitHub, Canva), তাহলে সরাসরি সেটার আসল ওয়েব লিংকে open_url দিয়ে খুলে দাও (যেমন https://chatgpt.com, https://gemini.google.com, https://claude.ai, https://mail.google.com, https://drive.google.com)।\n"
                    "৪) উত্তর হবে সহজ মানুষের কথার মতো ছোট ও স্পষ্ট, আর প্রতিটি বাক্য অবশ্যই দাড়ি (।) দিয়ে শেষ করবে।"
                )
                bg_status_rule = ""
                if self.is_big_task_running():
                    bg_status_rule = (
                        f"\n[লাইভ স্ট্যাটাস - খুব জরুরি]: এখন ব্যাকগ্রাউন্ডে '{self._big_task_label}' চলছে "
                        f"(ইউজার বানাতে বলেছে: '{self._big_task_prompt}')। "
                        "তাই এখন আর কোনোভাবেই steps-এ build_website বা edit_website দেবে না! "
                        "ইউজার যদি এই কাজ বা গেম নিয়ে প্রশ্ন করে, শুধু স্বাভাবিক বাংলায় উত্তর দাও (steps: [])। "
                        "আর ইউজার যদি ক্রোম, সার্চ, ওয়েবসাইট খোলা বা অন্য সাধারণ কাজ বলে, শুধু সেই সাধারণ অ্যাকশনগুলোই steps-এ দাও।"
                    )

                req_messages = [
                    self.history[0],
                    {"role": "system", "content": full_ctx + "\n" + game_routing_rule + bg_status_rule},
                    *self.history[1:],
                ]
                if round_idx == 1:
                    if observations:
                        obs_blob = "\n\n".join(observations)[:6500]
                        req_messages.append({
                            "role": "user",
                            "content": (
                                f"টুল থেকে পাওয়া লাইভ তথ্য নিচে দেওয়া হলো:\n{obs_blob}\n\n"
                                "এই তথ্যের ওপর ভিত্তি করে স্বাভাবিক, স্পষ্ট ও ঝরঝরে কথ্য বাংলায় চূড়ান্ত উত্তর দাও। "
                                'অবশ্যই বৈধ JSON দাও: {"reply": "...", "steps": [], "need_followup": false}'
                            ),
                        })
                    else:
                        req_messages.append({
                            "role": "user",
                            "content": "আগের ধাপগুলো সম্পন্ন হয়েছে। এখন বাকি কাজ শেষ করো (need_followup: false দাও)।",
                        })

                raw_out = self._call_with_hard_timeout(req_messages, sid, abort_ev)
                if not self.cb["is_current"](sid, abort_ev):
                    return

                plan, valid_json = extract_json_plan(raw_out)
                reply = clean_for_tts(plan.get("reply", ""))
                steps = plan.get("steps", [])

                if not valid_json:
                    print(f"[JARVIS RAW NON-JSON] {raw_out[:140]}")
                print(f"[JARVIS PLAN R{round_idx+1}] JSON={valid_json} | Steps={len(steps)} | Reply='{reply[:70]}' | RawSteps={steps}")

                if round_idx == 0 and not steps and self._looks_like_unfulfilled_promise(user_text, reply, valid_json) and not self.is_big_task_running():
                    print("[JARVIS LIE-DETECTOR] Promised action with empty steps! Forcing executable JSON...")
                    retry_msgs = [
                        *req_messages,
                        {"role": "assistant", "content": raw_out},
                        {
                            "role": "user",
                            "content": (
                                "তুমি কাজের কথা বলেছ কিন্তু \"steps\" খালি রেখেছ! "
                                "কোনো প্লেইন টেক্সট ছাড়াই বৈধ JSON দাও যেখানে \"steps\"-এ আসল অ্যাকশন থাকবে।"
                            ),
                        },
                    ]
                    raw_retry = self._call_with_hard_timeout(retry_msgs, sid, abort_ev)
                    if self.cb["is_current"](sid, abort_ev):
                        plan2, _ = extract_json_plan(raw_retry)
                        if plan2.get("steps"):
                            plan = plan2
                            reply = clean_for_tts(plan.get("reply", "")) or reply
                            steps = plan.get("steps", [])
                            print(f"[JARVIS LIE-DETECTOR FIXED] Steps={len(steps)} | RawSteps={steps}")

                # Rescue HTML game saved via save_text_file -> build_website (only if no build is running)
                raw_low = (raw_out or "").lower()
                tried_html_save = (
                    not self.is_big_task_running()
                    and (
                        any(
                            isinstance(s, dict)
                            and normalize_step(s).get("action") == "save_text_file"
                            and (
                                ".html" in str(s.get("filename", "")).lower()
                                or any(g in str(s.get("filename", "")).lower() for g in ("game", "tic", "snake", "play"))
                            )
                            for s in steps
                        )
                        or (
                            not valid_json
                            and '"save_text_file"' in raw_low
                            and any(g in (raw_low + " " + low_u) for g in ("game", "গেম", "tic", "টিক", "snake", "html", "খেলা"))
                        )
                    )
                )
                if tried_html_save:
                    print("[JARVIS GAME RESCUE] Rerouting game from save_text_file -> build_website!")
                    steps = [{
                        "action": "build_website",
                        "prompt": user_text,
                        "site_name": "",
                        "style_hint": "clean polished playable offline & multiplayer game",
                        "language": "auto",
                        "quality": "medium",
                        "auto_launch": True,
                        "port": 0,
                    }]
                    reply = "দারুণ! আমি তোমার গেমটা সুন্দর করে বানিয়ে দিচ্ছি—শেষ হলেই ব্রাউজারে সরাসরি অফলাইনে খেলতে পারবে।"

                has_big_step = any(
                    isinstance(s, dict) and normalize_step(s).get("action") in BIG_TASK_ACTIONS
                    for s in steps
                )
                if has_big_step:
                    if self.is_big_task_running():
                        # Strip duplicate build_website/edit_website so side tasks or Q&A still work!
                        side_steps = [
                            s for s in steps
                            if not (isinstance(s, dict) and normalize_step(s).get("action") in BIG_TASK_ACTIONS)
                        ]
                        if side_steps:
                            steps = side_steps
                        elif reply and not looks_like_new_big_task(user_text):
                            self._append_assistant_json(reply, [])
                            ltm.log_message("assistant", reply)
                            self.cb["badge"]("CHAT 💬")
                            self.cb["speak"](sid, reply)
                            self.cb["done"](sid)
                            return
                        else:
                            wait_msg = (
                                f"একটু অপেক্ষা করো—ব্যাকগ্রাউন্ডে '{self._big_task_label}' চলছে। "
                                "ওটা শেষ হলেই নতুনটা বানাবো, ততক্ষণ ছোট অন্য কাজ বলতে পারো।"
                            )
                            self.cb["badge"]("BUSY ⏳")
                            self.cb["speak"](sid, wait_msg)
                            self.cb["done"](sid)
                            return
                    else:
                        ack_msg = reply or "বড় কাজটা ব্যাকগ্রাউন্ডে শুরু করে দিয়েছি! এর ফাঁকে চাইলে ক্রোম খোলা বা ভলিউমের মতো ছোট কাজও বলতে পারো।"
                        self._append_assistant_json(ack_msg, steps)
                        ltm.log_message("assistant", ack_msg)
                        self.cb["badge"]("BIG TASK 🛠️")
                        self._start_big_task_background(steps, ack_msg, user_text)
                        self.cb["speak"](sid, ack_msg)
                        self.cb["done"](sid)
                        return

                has_info_tools = any(
                    isinstance(s, dict) and normalize_step(s).get("action") in INFO_GATHER_ACTIONS
                    for s in steps
                )
                need_round2 = (round_idx == 0) and bool(steps) and (
                    has_info_tools or bool(plan.get("need_followup", False))
                )

                if not steps:
                    if reply:
                        self._append_assistant_json(reply, [])
                        ltm.log_message("assistant", reply)
                        self.cb["speak"](sid, reply)
                        self.cb["done"](sid)
                    else:
                        self.cb["state"]("idle")
                        self.cb["subtitle"]("উত্তর পাওয়া যায়নি, আবার বলো।")
                    return

                if need_round2:
                    if reply:
                        self.cb["subtitle"](reply)
                    observations, failures, _ = self._run_steps_verified(steps, sid, abort_ev, user_text=user_text)
                    if failures and not observations:
                        err_msg = _cool_error_reply(failures[0])
                        self._append_assistant_json(err_msg, steps)
                        self.cb["speak"](sid, err_msg)
                        self.cb["done"](sid)
                        return
                    if not observations:
                        time.sleep(0.8)
                    self.cb["badge"]("SYNTH 🧠")
                    continue
                else:
                    self.cb["badge"](f"EXEC ({len(steps)}) ⚡")
                    self.cb["subtitle"]("কাজটি করছি...")
                    _, failures, direct_speech = self._run_steps_verified(steps, sid, abort_ev, user_text=user_text)
                    if not self.cb["is_current"](sid, abort_ev):
                        return

                    if failures:
                        final_msg = _cool_error_reply(failures[0])
                    elif direct_speech:
                        final_msg = direct_speech
                    else:
                        final_msg = reply or "কাজটি হয়ে গেছে।"

                    self._append_assistant_json(final_msg, steps)
                    ltm.log_message("assistant", final_msg)
                    self.cb["speak"](sid, final_msg)
                    self.cb["done"](sid)
                    return

        except Exception as e:
            if self.cb["is_current"](sid, abort_ev):
                print(f"[JARVIS PLAN ERROR] {e}")
                ek, ebn = credit_tracker.classify_api_error(e) if credit_tracker is not None else ("other", "")
                if ek in ("no_credit", "offline", "auth", "budget", "rate_limit") and ebn:
                    bmap = {"offline": "OFFLINE 📡", "no_credit": "CREDIT 💳", "budget": "BUDGET 💳", "rate_limit": "BUSY ⏳", "auth": "KEY 🔑"}
                    self.cb["badge"](bmap.get(ek, "INFO"))
                    self.cb["speak"](sid, ebn)
                    self.cb["done"](sid)
                else:
                    self.cb["state"]("idle")
                    self.cb["subtitle"](_cool_error_reply(str(e)))
