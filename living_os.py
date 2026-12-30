import datetime
import json
import re
import sqlite3
import threading
import time
from pathlib import Path

import psutil

import browser_engine
import knowledge_engine
import pc_agent

DEFAULT_ROUTINES = {
    "coding": {
        "aliases": ["coding", "code", "dev", "কোডিং", "প্রোগ্রামিং", "ডেভেলপমেন্ট"],
        "label_bn": "কোডিং মুড",
        "brightness": 65,
        "volume": 30,
        "apps": ["Visual Studio Code"],
        "urls": [],
        "briefing": False,
        "watchdog_quiet_min": 0,
        "reply": "কোডিং মুড চালু করে দিয়েছি—ব্রাইটনেস ৬৫%, ভলিউম ৩০% আর VS Code রেডি। দারুণ কোডিং হোক!",
    },
    "study": {
        "aliases": ["study", "focus", "পড়াশোনা", "স্টাডি", "পড়া", "ফোকাস"],
        "label_bn": "স্টাডি মুড",
        "brightness": 70,
        "volume": 20,
        "apps": [],
        "urls": ["https://www.youtube.com/results?search_query=lofi+study+beats"],
        "briefing": False,
        "watchdog_quiet_min": 30,
        "reply": "স্টাডি মুড অন করেছি—হালকা সাউন্ড আর আরামদায়ক আলো সেট করা হয়েছে। মন দিয়ে পড়াশোনা করো!",
    },
    "good_morning": {
        "aliases": ["good_morning", "morning", "briefing", "গুড মর্নিং", "শুভ সকাল", "সকালের ব্রিফিং", "মর্নিং"],
        "label_bn": "গুড মর্নিং মুড",
        "brightness": 80,
        "volume": 45,
        "apps": [],
        "urls": [],
        "briefing": True,
        "watchdog_quiet_min": 0,
        "reply": "শুভ সকাল অন্তরা!",
    },
    "relax": {
        "aliases": ["relax", "chill", "music", "রিল্যাক্স", "চিল", "বিশ্রাম", "শান্ত"],
        "label_bn": "রিল্যাক্স মুড",
        "brightness": 40,
        "volume": 40,
        "apps": [],
        "urls": ["https://www.youtube.com/results?search_query=relaxing+bengali+soft+songs"],
        "briefing": False,
        "watchdog_quiet_min": 20,
        "reply": "রিল্যাক্স মুড চালু করেছি—আলো নরম করে শান্ত মিউজিক খুলে দিয়েছি। একটু বিশ্রাম নাও।",
    },
    "movie": {
        "aliases": ["movie", "cinema", "watch", "মুভি", "সিনেমা", "ভিডিও মুড"],
        "label_bn": "মুভি মুড",
        "brightness": 85,
        "volume": 70,
        "apps": [],
        "urls": [],
        "briefing": False,
        "watchdog_quiet_min": 120,
        "reply": "মুভি মুড অন—ব্রাইটনেস ৮৫%, ভলিউম ৭০% আর ২ ঘণ্টার জন্য ছোট সতর্কতা সাইলেন্ট করে দিয়েছি। উপভোগ করো!",
    },
    "night": {
        "aliases": ["night", "sleep", "good_night", "নাইট", "রাত", "ঘুম", "গুড নাইট"],
        "label_bn": "নাইট মুড",
        "brightness": 25,
        "volume": 18,
        "apps": [],
        "urls": [],
        "briefing": False,
        "watchdog_quiet_min": 0,
        "reply": "নাইট মুড চালু করেছি—চোখের আরামের জন্য আলো ২৫% আর সাউন্ড কমিয়ে দিয়েছি। শুভ রাত্রি অন্তরা।",
    },
}


def _format_due_bn(ts: float) -> str:
    dt = datetime.datetime.fromtimestamp(ts)
    now = datetime.datetime.now()
    hour = dt.hour
    minute = dt.minute
    if 5 <= hour < 12:
        period = "সকাল"
    elif 12 <= hour < 16:
        period = "দুপুর"
    elif 16 <= hour < 19:
        period = "বিকেল"
    elif 19 <= hour < 22:
        period = "সন্ধ্যা"
    else:
        period = "রাত"
    h12 = hour % 12 or 12
    time_part = f"{period} {h12}:{minute:02d}" if minute else f"{period} {h12}টা"
    if dt.date() == now.date():
        return f"আজ {time_part}"
    if dt.date() == (now.date() + datetime.timedelta(days=1)):
        return f"আগামীকাল {time_part}"
    return dt.strftime(f"%d/%m {time_part}")


def _read_gpu_metrics() -> tuple[int | None, float | None]:
    """(gpu_temp_celsius, vram_used_gb) রিটার্ন করে।"""
    if not (pc_agent.HAS_GPU and pc_agent.GPU_HANDLE is not None):
        return None, None
    try:
        import pynvml

        temp = int(pynvml.nvmlDeviceGetTemperature(pc_agent.GPU_HANDLE, pynvml.NVML_TEMPERATURE_GPU))
        mem = pynvml.nvmlDeviceGetMemoryInfo(pc_agent.GPU_HANDLE)
        vram_gb = round(mem.used / (1024 ** 3), 1)
        return temp, vram_gb
    except Exception:
        return None, None


class LivingOSEngine:
    """
    Phase 4 (The Living OS):
    ১) ব্যাকগ্রাউন্ড System Watchdog (ব্যাটারি, RTX GPU টেম্পারেচার, RAM)
    ২) SQLite পার্সিস্টেন্ট Smart Reminders (রিস্টার্টের পরও টিকে থাকে)
    ৩) JSON-কনফিগারেবল Smart Routines / Modes (এক কমান্ডে পুরো পরিবেশ সেট)
    """

    def __init__(self, base_dir: Path, on_alert_cb, is_busy_cb):
        self.base_dir = Path(base_dir)
        self.on_alert = on_alert_cb  # callable(msg: str, badge: str) -> bool
        self.is_busy = is_busy_cb

        self.db_path = self.base_dir / "reminders.db"
        self.routines_path = self.base_dir / "routines.json"
        self._db_lock = threading.Lock()
        self.shutdown_flag = False

        # Watchdog স্টেট ও কুলডাউন ট্র্যাকার
        self.watchdog_enabled = True
        self._quiet_until = 0.0
        self._last_alert_ts: dict[str, float] = {}
        self._gpu_hot_streak = 0
        self._ram_high_streak = 0
        self._full_batt_notified = False

        self._init_db()
        self.routines = self._load_routines()
        self._started = False

    def _init_db(self):
        with self._db_lock:
            with sqlite3.connect(self.db_path, timeout=5.0) as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS reminders (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        message TEXT NOT NULL,
                        due_ts REAL NOT NULL,
                        created_ts REAL NOT NULL,
                        status TEXT NOT NULL DEFAULT 'pending'
                    )
                    """
                )
                conn.commit()

    def _load_routines(self) -> dict:
        if not self.routines_path.exists():
            try:
                self.routines_path.write_text(
                    json.dumps(DEFAULT_ROUTINES, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception as e:
                print(f"[LIVING OS] routines.json write skipped: {e}")
            return dict(DEFAULT_ROUTINES)
        try:
            data = json.loads(self.routines_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data:
                return data
        except Exception as e:
            print(f"[LIVING OS] routines.json load error: {e}")
        return dict(DEFAULT_ROUTINES)

    def start(self):
        if self._started:
            return
        self._started = True
        threading.Thread(target=self._watchdog_loop, daemon=True, name="JARVIS-Watchdog").start()
        threading.Thread(target=self._reminder_loop, daemon=True, name="JARVIS-Reminders").start()
        print("[JARVIS LIVING OS] Watchdog + Persistent Reminders + Smart Routines ONLINE.")

    def shutdown(self):
        self.shutdown_flag = True

    def _deliver_alert_politely(self, msg: str, badge: str) -> bool:
        """কথোপকথনের মাঝখানে বাধা না দিয়ে সিস্টেম ফ্রি হওয়া মাত্র অ্যালার্ট শোনায়।"""
        for _ in range(15):
            if self.shutdown_flag:
                return False
            if not self.is_busy():
                try:
                    return bool(self.on_alert(msg, badge))
                except Exception as e:
                    print(f"[LIVING OS ALERT ERR] {e}")
                    return False
            time.sleep(1.5)
        return False

    # ==========================================================
    # ১. সিস্টেম ওয়াচডগ (System Watchdog)
    # ==========================================================
    def set_watchdog(self, enabled: bool, quiet_minutes: int = 0) -> tuple[bool, str]:
        self.watchdog_enabled = bool(enabled)
        if quiet_minutes > 0:
            self._quiet_until = time.time() + (quiet_minutes * 60)
            return True, f"{quiet_minutes} মিনিটের জন্য সিস্টেম অ্যালার্ট সাইলেন্ট করে দিয়েছি।"
        self._quiet_until = 0.0
        if self.watchdog_enabled:
            return True, "সিস্টেম গার্ডিয়ান চালু করেছি—ব্যাটারি, GPU আর RAM-এ নজর রাখছি।"
        return True, "সিস্টেম গার্ডিয়ান অ্যালার্ট আপাতত বন্ধ রাখলাম।"

    def _can_fire_watchdog(self, key: str, cooldown_sec: float) -> bool:
        now = time.time()
        return (now - self._last_alert_ts.get(key, 0.0)) >= cooldown_sec

    def _mark_watchdog_fired(self, key: str):
        self._last_alert_ts[key] = time.time()

    def _watchdog_loop(self):
        # স্টার্টআপের প্রথম ২৫ সেকেন্ড শান্ত থাকবে যাতে বুটআপ ও ওয়েলকামে বাধা না পড়ে
        time.sleep(25.0)
        while not self.shutdown_flag:
            try:
                now = time.time()
                if self.watchdog_enabled and now >= self._quiet_until:
                    self._check_battery()
                    self._check_gpu_temp()
                    self._check_ram()
            except Exception as e:
                print(f"[LIVING OS WATCHDOG ERR] {e}")

            for _ in range(12):
                if self.shutdown_flag:
                    return
                time.sleep(1.0)

    def _check_battery(self):
        batt = psutil.sensors_battery()
        if batt is None:
            return
        pct = int(round(batt.percent))
        plugged = bool(batt.power_plugged)

        if plugged:
            if pct >= 99 and not self._full_batt_notified:
                if self._deliver_alert_politely(
                    "অন্তরা, ল্যাপটপের চার্জ প্রায় পুরো হয়ে গেছে—ব্যাটারি ভালো রাখতে চাইলে চার্জার খুলে দিতে পারো।",
                    "BATTERY 🔋",
                ):
                    self._full_batt_notified = True
            elif pct < 95:
                self._full_batt_notified = False
            return

        self._full_batt_notified = False
        if pct <= 10 and self._can_fire_watchdog("batt_crit", 300):
            if self._deliver_alert_politely(
                f"সাবধান অন্তরা! ব্যাটারি মাত্র {pct} শতাংশে নেমে এসেছে—এখনই চার্জার লাগাও, নাহলে ল্যাপটপ বন্ধ হয়ে যাবে।",
                "LOW BATT ⚠️",
            ):
                self._mark_watchdog_fired("batt_crit")
                self._mark_watchdog_fired("batt_low")
        elif pct <= 20 and self._can_fire_watchdog("batt_low", 900):
            if self._deliver_alert_politely(
                f"অন্তরা, ল্যাপটপের চার্জ {pct} শতাংশে নেমে গেছে—সময়মতো চার্জারটা লাগিয়ে নিও।",
                "BATTERY 🔋",
            ):
                self._mark_watchdog_fired("batt_low")

    def _check_gpu_temp(self):
        temp, _ = _read_gpu_metrics()
        if temp is None:
            return
        if temp >= 90 and self._can_fire_watchdog("gpu_crit", 240):
            if self._deliver_alert_politely(
                f"সতর্কতা অন্তরা! GPU তাপমাত্রা {temp} ডিগ্রি ছাড়িয়ে গেছে—একটু বাতাস চলাচলের ব্যবস্থা করো বা ভারী কাজ থামাও।",
                "GPU HOT 🔥",
            ):
                self._mark_watchdog_fired("gpu_crit")
                self._mark_watchdog_fired("gpu_hot")
            return

        if temp >= 84:
            self._gpu_hot_streak += 1
            if self._gpu_hot_streak >= 2 and self._can_fire_watchdog("gpu_hot", 600):
                if self._deliver_alert_politely(
                    f"খেয়াল রেখো অন্তরা, তোমার RTX GPU বেশ গরম হয়ে {temp} ডিগ্রিতে উঠেছে।",
                    "GPU TEMP 🌡️",
                ):
                    self._mark_watchdog_fired("gpu_hot")
        else:
            self._gpu_hot_streak = 0

    def _check_ram(self):
        ram_pct = int(round(psutil.virtual_memory().percent))
        if ram_pct >= 90:
            self._ram_high_streak += 1
            if self._ram_high_streak >= 2 and self._can_fire_watchdog("ram_high", 900):
                if self._deliver_alert_politely(
                    f"অন্তরা, ল্যাপটপের RAM {ram_pct} শতাংশ ভরে গেছে—অপ্রয়োজনীয় কিছু ট্যাব বা অ্যাপ বন্ধ করলে পিসি হালকা হবে।",
                    "RAM HIGH ⚡",
                ):
                    self._mark_watchdog_fired("ram_high")
        else:
            self._ram_high_streak = 0

    def get_system_health_report(self) -> str:
        cpu = int(round(psutil.cpu_percent(interval=0.2)))
        ram = int(round(psutil.virtual_memory().percent))
        parts = [f"CPU চলছে {cpu} শতাংশে আর RAM ব্যবহার হচ্ছে {ram} শতাংশ"]

        batt = psutil.sensors_battery()
        if batt is not None:
            pct = int(round(batt.percent))
            state = "চার্জে লাগানো আছে" if batt.power_plugged else "ব্যাটারিতে চলছে"
            parts.append(f"ব্যাটারি {pct} শতাংশ ({state})")

        gpu_temp, vram = _read_gpu_metrics()
        if gpu_temp is not None:
            parts.append(f"GPU তাপমাত্রা {gpu_temp} ডিগ্রি আর VRAM ব্যবহৃত {vram} জিবি")

        pending = self._get_pending_rows()
        if pending:
            parts.append(f"আর তোমার {len(pending)}টি রিমাইন্ডার সেট করা আছে")

        return "। ".join(parts) + "।"

    # ==========================================================
    # ২. স্মার্ট পার্সিস্টেন্ট রিমাইন্ডার (Smart Reminders)
    # ==========================================================
    def _parse_due_timestamp(self, delay_minutes: float = 0, delay_seconds: float = 0, at_time: str = "") -> float | None:
        now = datetime.datetime.now()
        at_s = (at_time or "").strip()

        if at_s:
            # ফরম্যাট: YYYY-MM-DD HH:MM অথবা HH:MM
            for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
                try:
                    dt = datetime.datetime.strptime(at_s, fmt)
                    return dt.timestamp()
                except ValueError:
                    pass

            m = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\s*(am|pm))?$", at_s, flags=re.IGNORECASE)
            if m:
                h = int(m.group(1))
                mi = int(m.group(2))
                sec = int(m.group(3) or 0)
                ampm = (m.group(4) or "").lower()
                if ampm == "pm" and h < 12:
                    h += 12
                elif ampm == "am" and h == 12:
                    h = 0
                if 0 <= h <= 23 and 0 <= mi <= 59:
                    target = now.replace(hour=h, minute=mi, second=sec, microsecond=0)
                    if target <= now:
                        target += datetime.timedelta(days=1)
                    return target.timestamp()

        total_sec = max(0.0, float(delay_minutes or 0) * 60.0 + float(delay_seconds or 0))
        if total_sec >= 5.0:
            return time.time() + total_sec
        return None

    def add_reminder(
        self,
        message: str,
        delay_minutes: float = 0,
        delay_seconds: float = 0,
        at_time: str = "",
    ) -> tuple[bool, str]:
        msg = (message or "").strip() or "নির্ধারিত কাজটা করার সময় হয়েছে"
        due_ts = self._parse_due_timestamp(delay_minutes, delay_seconds, at_time)
        if due_ts is None:
            return False, "কখন মনে করিয়ে দিতে হবে তা পরিষ্কার বুঝিনি—যেমন বলো ১০ মিনিট পর বা রাত ৯টায়।"

        with self._db_lock:
            with sqlite3.connect(self.db_path, timeout=5.0) as conn:
                conn.execute(
                    "INSERT INTO reminders (message, due_ts, created_ts, status) VALUES (?, ?, ?, 'pending')",
                    (msg, due_ts, time.time()),
                )
                conn.commit()

        when_bn = _format_due_bn(due_ts)
        return True, f"ঠিক আছে অন্তরা, {when_bn} তোমাকে '{msg}' মনে করিয়ে দেব।"

    def _get_pending_rows(self) -> list[tuple[int, str, float]]:
        with self._db_lock:
            with sqlite3.connect(self.db_path, timeout=5.0) as conn:
                cur = conn.execute(
                    "SELECT id, message, due_ts FROM reminders WHERE status='pending' ORDER BY due_ts ASC"
                )
                return cur.fetchall()

    def list_reminders(self) -> tuple[bool, str]:
        rows = self._get_pending_rows()
        if not rows:
            return True, "এই মুহূর্তে তোমার কোনো রিমাইন্ডার সেট করা নেই।"

        items = []
        for idx, (_, msg, due_ts) in enumerate(rows[:6], start=1):
            items.append(f"{idx} নম্বর: {_format_due_bn(due_ts)}, {msg}")
        return True, "তোমার রিমাইন্ডারগুলো হলো— " + "। ".join(items) + "।"

    def cancel_reminder(self, query: str = "") -> tuple[bool, str]:
        q = (query or "").strip().lower()
        rows = self._get_pending_rows()
        if not rows:
            return True, "বাতিল করার মতো কোনো রিমাইন্ডার এখন নেই।"

        if not q or q in ("all", "সব", "সবগুলো", "everything"):
            with self._db_lock:
                with sqlite3.connect(self.db_path, timeout=5.0) as conn:
                    conn.execute("UPDATE reminders SET status='cancelled' WHERE status='pending'")
                    conn.commit()
            return True, f"তোমার সবগুলো ({len(rows)}টি) রিমাইন্ডার বাতিল করে দিয়েছি।"

        # নম্বর বা কিওয়ার্ড ম্যাচ
        chosen = None
        if q.isdigit():
            idx = int(q) - 1
            if 0 <= idx < len(rows):
                chosen = rows[idx]
        if chosen is None:
            for r in rows:
                if q in r[1].lower():
                    chosen = r
                    break
        if chosen is None:
            chosen = rows[-1]  # স্পষ্ট ম্যাচ না পেলে সর্বশেষ যোগ করা রিমাইন্ডার

        with self._db_lock:
            with sqlite3.connect(self.db_path, timeout=5.0) as conn:
                conn.execute("UPDATE reminders SET status='cancelled' WHERE id=?", (chosen[0],))
                conn.commit()
        return True, f"'{chosen[1]}' রিমাইন্ডারটা বাতিল করে দিয়েছি।"

    def _reminder_loop(self):
        time.sleep(4.0)
        while not self.shutdown_flag:
            try:
                now = time.time()
                due_items = []
                with self._db_lock:
                    with sqlite3.connect(self.db_path, timeout=5.0) as conn:
                        cur = conn.execute(
                            "SELECT id, message, due_ts FROM reminders WHERE status='pending' AND due_ts <= ? ORDER BY due_ts ASC",
                            (now,),
                        )
                        due_items = cur.fetchall()
                        if due_items:
                            ids = [(r[0],) for r in due_items]
                            conn.executemany("UPDATE reminders SET status='fired' WHERE id=?", ids)
                            conn.commit()

                for _, msg, due_ts in due_items:
                    late_sec = now - due_ts
                    if late_sec > 7200:
                        # ২ ঘণ্টার বেশি পুরোনো মিসড রিমাইন্ডার হলে নীরবে স্কিপ
                        continue
                    if late_sec > 180:
                        spoken = f"অন্তরা, তুমি অফলাইনে থাকার সময় একটা রিমাইন্ডার ছিল—{msg}।"
                    else:
                        spoken = f"অন্তরা, সময় হয়ে গেছে! তোমার রিমাইন্ডার হলো—{msg}।"
                    self._deliver_alert_politely(spoken, "REMINDER ⏰")
            except Exception as e:
                print(f"[LIVING OS REMINDER ERR] {e}")

            for _ in range(5):
                if self.shutdown_flag:
                    return
                time.sleep(1.0)

    # ==========================================================
    # ৩. স্মার্ট রুটিন ও মুড (Smart Routines / Modes)
    # ==========================================================
    def _resolve_routine_key(self, raw_mode: str) -> str | None:
        q = (raw_mode or "").strip().lower()
        if not q:
            return None
        if q in self.routines:
            return q
        for key, cfg in self.routines.items():
            aliases = [str(a).lower() for a in (cfg.get("aliases") or [])]
            if q in aliases or any(a in q for a in aliases):
                return key
        return None

    def _build_morning_briefing(self, base_greeting: str) -> str:
        lines = [base_greeting or "শুভ সকাল অন্তরা!"]

        # ১) লাইভ আবহাওয়া
        try:
            wx = knowledge_engine.get_live_weather("")
            temp_m = re.search(r"বর্তমান তাপমাত্রা:\s*([0-9.\-]+°C)", wx)
            cond_m = re.search(r"অবস্থা:\s*([^|]+)", wx)
            city_m = re.search(r"শহর:\s*([^,|]+)", wx)
            if temp_m and cond_m:
                city_s = f"{city_m.group(1).strip()}-এ " if city_m else ""
                lines.append(f"আজ {city_s}আবহাওয়া {cond_m.group(1).strip()} আর তাপমাত্রা {temp_m.group(1)}।")
        except Exception:
            pass

        # ২) ব্যাটারি ও সিস্টেম স্ট্যাটাস
        batt = psutil.sensors_battery()
        if batt is not None:
            pct = int(round(batt.percent))
            lines.append(f"তোমার ল্যাপটপে এখন {pct} শতাংশ চার্জ আছে।")

        # ৩) আজকের রিমাইন্ডার
        today = datetime.date.today()
        today_rems = [
            (msg, ts) for _, msg, ts in self._get_pending_rows()
            if datetime.datetime.fromtimestamp(ts).date() == today
        ]
        if today_rems:
            rem_txt = ", ".join(f"{_format_due_bn(ts)} {msg}" for msg, ts in today_rems[:3])
            lines.append(f"আজকের কাজের রিমাইন্ডার আছে: {rem_txt}।")
        else:
            lines.append("আজকের জন্য কোনো পেন্ডিং রিমাইন্ডার নেই—দিনটা দারুণ কাটুক!")

        return " ".join(lines)

    def run_routine(self, mode: str) -> tuple[bool, str]:
        self.routines = self._load_routines()
        key = self._resolve_routine_key(mode)
        if not key:
            avail = ", ".join(cfg.get("label_bn", k) for k, cfg in self.routines.items())
            return False, f"'{mode}' নামে কোনো রুটিন পাইনি। এখন আছে: {avail}।"

        cfg = self.routines[key]

        # ১) ব্রাইটনেস ও ভলিউম সেট করা
        if cfg.get("brightness") is not None:
            try:
                pc_agent.set_brightness(int(cfg["brightness"]), relative=False)
            except Exception as e:
                print(f"[ROUTINE BRIGHTNESS ERR] {e}")

        if cfg.get("volume") is not None:
            try:
                pc_agent.set_exact_volume(int(cfg["volume"]))
            except Exception as e:
                print(f"[ROUTINE VOLUME ERR] {e}")

        # ২) ওয়াচডগ কুইয়েট উইন্ডো (যেমন মুভি বা স্টাডি মুডে)
        q_min = int(cfg.get("watchdog_quiet_min", 0) or 0)
        if q_min > 0:
            self._quiet_until = time.time() + (q_min * 60)

        # ৩) অ্যাপ ও ওয়েবসাইট খোলা
        for app_name in (cfg.get("apps") or []):
            try:
                pc_agent.open_any_application(str(app_name))
                time.sleep(0.35)
            except Exception as e:
                print(f"[ROUTINE APP ERR] {app_name}: {e}")

        for url in (cfg.get("urls") or []):
            try:
                browser_engine.open_url_smart_reusing_tab(str(url), reuse_same_site=True)
                time.sleep(0.25)
            except Exception as e:
                print(f"[ROUTINE URL ERR] {url}: {e}")

        # ৪) গুড মর্নিং ব্রিফিং হলে লাইভ আবহাওয়া + চার্জ + রিমাইন্ডারসহ উত্তর
        if bool(cfg.get("briefing", False)):
            return True, self._build_morning_briefing(str(cfg.get("reply", "")))

        return True, str(cfg.get("reply", f"{cfg.get('label_bn', key)} চালু করে দিয়েছি।"))