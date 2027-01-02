import jarvis_fx
import stt_normalizer
import credit_tracker
import os
import random
import re
import sys
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

BASE_DIR = Path(__file__).resolve().parent
for extra_dir in (BASE_DIR, BASE_DIR / "app"):
    if extra_dir.exists() and str(extra_dir) not in sys.path:
        sys.path.insert(0, str(extra_dir))


def load_env_file() -> Path | None:
    candidates = [
        BASE_DIR / ".env",
        BASE_DIR / "app" / ".env",
        BASE_DIR.parent / ".env",
        Path.cwd() / ".env",
    ]
    for env_path in candidates:
        if not env_path.exists():
            continue
        for line in env_path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip().lstrip("\ufeff")
            v = v.strip().strip('"').strip("'")
            if k and v:
                os.environ[k] = v
        return env_path
    return None


ENV_PATH = load_env_file()

import asyncio
import datetime
import hashlib
import io
import json
import queue
import threading
import time
import urllib.parse

import edge_tts
import psutil
import pygame
from PIL import ImageGrab
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMainWindow, QMenu, QSystemTrayIcon

import ai_brain
import local_router
import pc_agent
from living_os import LivingOSEngine
from sfx_engine import SFXEngine
from voice_engine import VoiceEngine, strip_leading_wake_word

VOICE_CACHE_DIR = BASE_DIR / "voice_cache"
VOICE_CACHE_DIR.mkdir(exist_ok=True)
OWNER_NAME = "AUNTORA"

WAKE_ACK_PHRASES = (
    "হ্যাঁ বলো!",
    "জি, শুনছি।",
    "বলো, কী লাগবে?",
)

FOLLOWUP_QUESTION_CUES = (
    "কোনটা", "কোনটি", "কোন নম্বর", "কোনটা চালাব", "কোনটা খুলব",
    "নাকি ", "বলো—", "বলবে কি", "জানতে চাও", "কিভাবে সাহায্য", "কীভাবে সাহায্য",
    "আর কিছু লাগবে", "অন্য ফাইল চাইলে", "কোন প্রোফাইল",
)

GOODBYE_PHRASES = (
    "থামো", "ব্যাস", "ব্যাস আর কিছু না", "আর কিছু না", "কিছু না", "না কিছু না",
    "চুপ থাকো", "এখন যাও", "ঠিক আছে যাও", "ধন্যবাদ", "ধন্যবাদ জার্ভিস", "থ্যাংক ইউ",
    "বাই", "গুড বাই", "bye", "goodbye", "nothing", "nothing else", "that's all",
    "stop listening", "no thanks", "thank you", "thanks",
)


def should_auto_followup(spoken_text: str) -> bool:
    t = (spoken_text or "").strip()
    if not t:
        return False
    if "?" in t or "؟" in t:
        return True
    return any(cue in t for cue in FOLLOWUP_QUESTION_CUES)


def is_goodbye_phrase(user_text: str) -> bool:
    t = re.sub(r"[.,।!?]", "", (user_text or "").strip().lower())
    t = re.sub(r"\s+", " ", t)
    if not t or len(t.split()) > 5:
        return False
    return t in GOODBYE_PHRASES or any(t.startswith(p + " ") for p in ("ব্যাস", "আর কিছু না", "থামো", "stop listening"))


def detect_gpu_label() -> str:
    if pc_agent.HAS_GPU and pc_agent.GPU_HANDLE is not None:
        try:
            import pynvml

            raw = pynvml.nvmlDeviceGetName(pc_agent.GPU_HANDLE)
            name = raw.decode("utf-8", errors="ignore") if isinstance(raw, bytes) else str(raw)
            m = re.search(r"RTX\s*\d{4}(?:\s*Ti|\s*SUPER)?", name, flags=re.IGNORECASE)
            if m:
                return m.group(0).upper()
            clean = name.replace("NVIDIA GeForce ", "").replace("NVIDIA ", "").strip()
            return clean[:14] if clean else "GPU"
        except Exception:
            pass
    return "GPU"


GPU_LABEL = detect_gpu_label()


class JarvisEngine(QObject):
    state_changed = Signal(str)
    subtitle_changed = Signal(str)
    route_badge_changed = Signal(str)
    wake_status_changed = Signal(str)
    chat_mode_changed = Signal(bool)
    mic_level = Signal(float)
    confirm_requested = Signal(str)
    hide_hud_req = Signal()
    show_hud_req = Signal()
    wake_triggered = Signal(str)
    voice_changed = Signal(str)

    def __init__(self):
        super().__init__()
        self.voice_name = os.environ.get("JARVIS_VOICE", "bn-IN-BashkarNeural").strip()
        self.conversation_mode = os.environ.get("CONVERSATION_MODE", "1").strip() != "0"
        self.wake_ack_voice = os.environ.get("WAKE_ACK_VOICE", "1").strip() != "0"

        self.session_lock = threading.Lock()
        self.session_id = 0
        self.is_listening = False
        self.is_processing = False
        self.is_speaking = False
        self._allow_followup = False
        self.active_finish_event = None
        self.active_abort_event = None

        self.cancel_speech_event = threading.Event()
        self.confirm_event = threading.Event()
        self.confirm_result = False
        self.tts_queue = queue.Queue()
        self.shutdown_flag = False
        self._last_spoken_text = ""

        pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=1024)
        self.sfx = SFXEngine(sample_rate=44100)

        self.living_os = LivingOSEngine(
            base_dir=BASE_DIR,
            on_alert_cb=self._deliver_proactive_alert,
            is_busy_cb=self._is_audio_busy,
        )

        self.brain = ai_brain.AIBrain({
            "state": self.state_changed.emit,
            "subtitle": self.subtitle_changed.emit,
            "badge": self.route_badge_changed.emit,
            "speak": lambda sid, txt: self.tts_queue.put((sid, txt)),
            "done": lambda sid: self.tts_queue.put((sid, "__DONE__")),
            "is_current": self._is_current,
            "ask_confirm": self._ask_user_confirmation,
            "capture_screen": self._capture_screen_image,
            "take_screenshot": self._take_screenshot_action,
            "living_os": self.living_os,
        })

        self.voice = VoiceEngine(
            base_dir=BASE_DIR,
            on_wake=lambda cmd="": self.wake_triggered.emit(cmd or ""),
            on_wake_status=self.wake_status_changed.emit,
            on_mic_level=self.mic_level.emit,
            is_busy_cb=self._is_audio_busy,
        )
        self.wake_triggered.connect(self._handle_wake_trigger)

        print(
            f"[JARVIS Mark XIII] .env: {ENV_PATH} | API Key: {self.brain.key_preview} "
            f"| Model: {self.brain.model_name} | STT: {self.voice.stt_engine} ({self.voice.whisper_model_name}) "
            f"| ChatMode: {self.conversation_mode} | GPU: {GPU_LABEL}"
        )

        threading.Thread(target=self._tts_worker, daemon=True).start()
        threading.Thread(target=self._prewarm, daemon=True).start()
        self.living_os.start()

    def _is_audio_busy(self) -> bool:
        return self.is_listening or self.is_processing or self.is_speaking or not self.tts_queue.empty()

    def _cache_path(self, text: str) -> Path:
        key = hashlib.md5(f"{self.voice_name}:{text}".encode("utf-8")).hexdigest()[:14]
        return VOICE_CACHE_DIR / f"{key}.mp3"

    def _prewarm(self):
        try:
            pc_agent.get_installed_start_apps()
            pc_agent.discover_chrome_profiles()
        except Exception:
            pass
        prewarm_phrases = (
            *WAKE_ACK_PHRASES,
            "ঠিক আছে, ডাকলেই চলে আসব।",
            "নতুন ট্যাব খুলেছি।",
            "ট্যাবটি বন্ধ করেছি।",
        )
        for phrase in prewarm_phrases:
            if self.shutdown_flag:
                break
            p = self._cache_path(phrase)
            if not p.exists():
                try:
                    data = asyncio.run(self._synthesize_bytes(phrase))
                    if data:
                        p.write_bytes(data)
                except Exception:
                    break
        if not self.shutdown_flag:
            self.chat_mode_changed.emit(self.conversation_mode)
            self.subtitle_changed.emit("Mark XIII অনলাইন। শুধু 'জার্ভিস' বলো অথবা TALK চাপো!")

    def _is_current(self, sid: int, abort_ev: threading.Event | None = None) -> bool:
        if self.shutdown_flag:
            return False
        if sid == -1:
            return abort_ev is None or not abort_ev.is_set()
        if abort_ev is not None and abort_ev.is_set():
            return False
        with self.session_lock:
            return sid == self.session_id

    def respond_confirm(self, allowed: bool):
        self.confirm_result = allowed
        self.confirm_event.set()

    def _ask_user_confirmation(self, label: str, sid: int) -> bool:
        if not self._is_current(sid):
            return False
        self.confirm_event.clear()
        self.confirm_result = False
        self.confirm_requested.emit(label)
        self.subtitle_changed.emit(f"অনুমতি দরকার: {label}")
        answered = self.confirm_event.wait(timeout=15.0)
        self.confirm_requested.emit("")
        return bool(answered and self.confirm_result and self._is_current(sid))

    def _stop_tts_only(self):
        self.cancel_speech_event.set()
        self.is_speaking = False
        while not self.tts_queue.empty():
            try:
                self.tts_queue.get_nowait()
            except queue.Empty:
                break
        try:
            pygame.mixer.music.stop()
        except Exception:
            pass

    def stop_all(self, show_msg: bool = True):
        with self.session_lock:
            self.session_id += 1
            if self.active_abort_event is not None:
                self.active_abort_event.set()
            if self.active_finish_event is not None:
                self.active_finish_event.set()
            self.active_abort_event = None
            self.active_finish_event = None
            self.is_listening = False
            self.is_processing = False
            self._allow_followup = False

        self._stop_tts_only()
        self.confirm_result = False
        self.confirm_event.set()
        self.confirm_requested.emit("")
        self.mic_level.emit(0.0)
        self.route_badge_changed.emit("")
        self.state_changed.emit("idle")
        if show_msg:
            self.sfx.play("cancel")
            self.subtitle_changed.emit("স্ট্যান্ডবাইয়ে আছি। ডাকতে চাইলে শুধু 'জার্ভিস' বলো।")

    def toggle_wake_word(self):
        enabled = self.voice.toggle_wake()
        msg = "হ্যান্ডস-ফ্রি 'জার্ভিস' ওয়েক-ওয়ার্ড চালু হয়েছে।" if enabled else "হ্যান্ডস-ফ্রি ওয়েক-ওয়ার্ড বন্ধ রাখা হয়েছে।"
        self.subtitle_changed.emit(msg)

    def toggle_voice_gender(self):
        if "Nabanita" in (self.voice_name or ""):
            self.voice_name = "bn-IN-BashkarNeural"
            self.voice_changed.emit("male")
            self._trigger_power_fx("power", "VOICE: BASHKAR (MALE)")
            msg = "ছেলে কণ্ঠ (ভাস্কর) চালু হয়েছে।"
        else:
            self.voice_name = "bn-BD-NabanitaNeural"
            self.voice_changed.emit("female")
            self._trigger_power_fx("power", "VOICE: NABANITA (FEMALE)")
            msg = "মেয়ে কণ্ঠ (নবনীতা) চালু হয়েছে।"
        self.sfx.play("ack")
        self.subtitle_changed.emit(msg)

    def toggle_chat_mode(self):
        self.conversation_mode = not self.conversation_mode
        self.chat_mode_changed.emit(self.conversation_mode)
        if self.conversation_mode:
            self.subtitle_changed.emit("কন্টিনিউয়াস গসিপ ও টাস্ক মোড চালু—কাজের পর নিজেই শুনব!")
        else:
            self.subtitle_changed.emit("সিঙ্গেল কমান্ড মোড চালু—প্রতিবার 'জার্ভিস' বা TALK দিয়ে বলো।")

    def _handle_wake_trigger(self, inline_cmd: str = ""):
        if self._is_audio_busy():
            return
        cmd = (inline_cmd or "").strip()
        if cmd:
            # ইউজার এক নিশ্বাসে "জার্ভিস ক্রোম খোলো" বললে সাথে সাথেই কাজ শুরু
            self.stop_all(show_msg=False)
            with self.session_lock:
                my_sid = self.session_id
                abort_ev = threading.Event()
                self.active_abort_event = abort_ev
                self.is_processing = True
                self._allow_followup = True
            self.cancel_speech_event.clear()
            self.sfx.play("ack")
            self.route_badge_changed.emit("WAKE ⚡")
            self.subtitle_changed.emit(f"তুমি: {cmd}")
            threading.Thread(
                target=self._process_command,
                args=(cmd, my_sid, abort_ev, False),
                daemon=True,
            ).start()
            return

        # শুধু "জার্ভিস" ডাকলে অ্যাটেনশন দিয়ে শুনবে
        self.start_listening(follow_up=False, from_wake=True)

    def toggle_listen(self):
        with self.session_lock:
            if self.is_listening and self.active_finish_event is not None:
                self.active_finish_event.set()
                return
        self.start_listening(follow_up=False, from_wake=False)

    def start_listening(self, follow_up: bool = False, from_wake: bool = False):
        with self.session_lock:
            self.session_id += 1
            my_sid = self.session_id
            if self.active_abort_event is not None:
                self.active_abort_event.set()
            if self.active_finish_event is not None:
                self.active_finish_event.set()

            finish_ev = threading.Event()
            abort_ev = threading.Event()
            self.active_finish_event = finish_ev
            self.active_abort_event = abort_ev
            self.is_listening = True
            self.is_processing = False
            self._allow_followup = True

        self._stop_tts_only()
        self.cancel_speech_event.clear()
        self.confirm_requested.emit("")

        threading.Thread(
            target=self._record_and_respond,
            args=(my_sid, finish_ev, abort_ev, follow_up, from_wake),
            daemon=True,
        ).start()

    def quick_screen_check(self):
        self.handle_text_input("আমার স্ক্রিনে এখন কী আছে দেখে সংক্ষেপে বলো।")

    def _play_cached_wake_ack(self, sid: int, abort_ev: threading.Event) -> bool:
        """'জার্ভিস' ডাকলে ক্যাশ থেকে তাৎক্ষণিক 'হ্যাঁ বলো!' / 'জি, শুনছি।' বলে অ্যাটেনশন দেয়।"""
        if not self.wake_ack_voice:
            return False
        cached_options = [p for p in WAKE_ACK_PHRASES if self._cache_path(p).exists()]
        if not cached_options:
            return False
        phrase = random.choice(cached_options)
        try:
            mp3_bytes = self._cache_path(phrase).read_bytes()
            if not mp3_bytes or not self._is_current(sid, abort_ev):
                return False
            self.subtitle_changed.emit(phrase)
            self.state_changed.emit("speaking")
            pygame.mixer.music.load(io.BytesIO(mp3_bytes), "mp3")
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                if not self._is_current(sid, abort_ev) or self.shutdown_flag:
                    pygame.mixer.music.stop()
                    return False
                time.sleep(0.03)
            pygame.mixer.music.unload()
            return True
        except Exception:
            return False

    def _looks_incomplete_sentence(self, text: str) -> bool:
        t = (text or "").strip().lower()
        if not t:
            return False
        long_cues = (
            "ডিটেইলস বলছি", "বিস্তারিত বলছি", "শোনো আমি বলছি", "লম্বা করে বলছি",
            "let me explain", "listen carefully", "i want to explain",
        )
        if any(c in t for c in long_cues):
            return True
        words = t.replace("।", " ").replace(",", " ").split()
        if len(words) < 4:
            return False
        tail_words = {
            "আর", "তারপর", "এবং", "মানে", "হচ্ছে", "যেমন", "কিন্তু", "আবার", "যাতে",
            "সেখানে", "ওখানে", "নিচে", "উপরে", "সাথে", "থাকবে", "করে",
            "and", "then", "also", "like", "with", "where", "because", "so", "but",
        }
        return words[-1] in tail_words

    def _record_and_respond(
        self,
        sid: int,
        finish_ev: threading.Event,
        abort_ev: threading.Event,
        follow_up: bool,
        from_wake: bool,
    ):
        spoke_ack = False
        if from_wake:
            self.route_badge_changed.emit("WAKE ⚡")
            spoke_ack = self._play_cached_wake_ack(sid, abort_ev)
            if not self._is_current(sid, abort_ev):
                with self.session_lock:
                    if sid == self.session_id:
                        self.is_listening = False
                return
            if not spoke_ack:
                self.sfx.play("wake")
        else:
            self.sfx.play("followup" if follow_up else "wake")

        self.state_changed.emit("listening")
        if follow_up:
            self.route_badge_changed.emit("CHAT 👂")
            self.subtitle_changed.emit("শুনছি... আরও কিছু বলবে? (চুপ থাকলে স্ট্যান্ডবাই)")
        else:
            self.route_badge_changed.emit("WAKE ⚡" if from_wake else "")
            self.subtitle_changed.emit("বলো, শুনছি...")

        try:
            tail_delay = 0.28 if spoke_ack else (0.18 if follow_up else 0.24)
            raw_audio, native_sr, heard = self.voice.record_utterance(
                is_current_cb=lambda: self._is_current(sid, abort_ev),
                finish_ev=finish_ev,
                abort_ev=abort_ev,
                follow_up=follow_up,
                sfx_tail_delay=tail_delay,
            )
        except Exception as e:
            with self.session_lock:
                if sid == self.session_id:
                    self.is_listening = False
            if self._is_current(sid, abort_ev):
                self.state_changed.emit("idle")
                self.subtitle_changed.emit(f"মাইক্রোফোন এরর: {e}")
            return

        with self.session_lock:
            if sid == self.session_id:
                self.is_listening = False

        if not self._is_current(sid, abort_ev):
            return

        if not heard or raw_audio is None or len(raw_audio) < native_sr * 0.20:
            self._allow_followup = False
            self.state_changed.emit("idle")
            self.route_badge_changed.emit("")
            if follow_up:
                self.subtitle_changed.emit("স্ট্যান্ডবাইয়ে আছি। ডাকতে চাইলে শুধু 'জার্ভিস' বলো।")
            else:
                self.subtitle_changed.emit("কোনো কথা শোনা যায়নি, আবার 'জার্ভিস' বলে বলো।")
            return

        self.sfx.play("ack")
        self.is_processing = True
        self.state_changed.emit("thinking")
        self.subtitle_changed.emit("তোমার কথা বুঝতেছি...")

        try:
            user_text = self.voice.transcribe(raw_audio, native_sr)
        except Exception as e:
            self.is_processing = False
            if self._is_current(sid, abort_ev):
                self.state_changed.emit("idle")
                self.subtitle_changed.emit(str(e)[:100])
            return

        if not self._is_current(sid, abort_ev):
            self.is_processing = False
            return
        if not user_text:
            self.is_processing = False
            self._allow_followup = False
            self.state_changed.emit("idle")
            self.route_badge_changed.emit("")
            if follow_up:
                self.subtitle_changed.emit("স্ট্যান্ডবাইয়ে আছি। ডাকতে চাইলে শুধু 'জার্ভিস' বলো।")
            else:
                self.subtitle_changed.emit("কথাটা পরিষ্কার বোঝা যায়নি, আরেকবার বলো।")
            return

        # বাক্য অসম্পূর্ণ মনে হলে (মাঝখানে থেমে গেলে) বাড়তি ১ বার শোনার সুযোগ দিয়ে কথা জোড়া দেওয়া
        for _ in range(2):
            if not self._looks_incomplete_sentence(user_text):
                break
            self.state_changed.emit("listening")
            self.route_badge_changed.emit("MORE 👂")
            self.subtitle_changed.emit("বাকিটা বলো, শুনছি...")
            cont_fin = threading.Event()
            try:
                more_audio, more_sr, more_heard = self.voice.record_utterance(
                    is_current_cb=lambda: self._is_current(sid, abort_ev),
                    finish_ev=cont_fin,
                    abort_ev=abort_ev,
                    follow_up=True,
                    sfx_tail_delay=0.08,
                    long_mode=True,
                )
            except Exception:
                break
            if not self._is_current(sid, abort_ev):
                self.is_processing = False
                return
            if not more_heard or more_audio is None or len(more_audio) < more_sr * 0.25:
                break
            self.state_changed.emit("thinking")
            try:
                extra_txt = (self.voice.transcribe(more_audio, more_sr) or "").strip()
            except Exception:
                extra_txt = ""
            if not extra_txt:
                break
            user_text = f"{user_text} {extra_txt}".strip()

        self.subtitle_changed.emit(f"তুমি: {user_text}")
        self._process_command(user_text, sid, abort_ev, from_followup=follow_up)

    def handle_text_input(self, text: str):
        text = text.strip()
        if not text:
            return
        self.stop_all(show_msg=False)
        with self.session_lock:
            my_sid = self.session_id
            abort_ev = threading.Event()
            self.active_abort_event = abort_ev
            self.is_processing = True
            self._allow_followup = False  # টাইপ করে দিলে অযথা মাইক খুলবে না
        self.cancel_speech_event.clear()
        threading.Thread(
            target=self._process_command,
            args=(text, my_sid, abort_ev, False),
            daemon=True,
        ).start()

    def _capture_screen_image(self):
        self.hide_hud_req.emit()
        time.sleep(0.20)
        try:
            img = ImageGrab.grab(all_screens=False)
        finally:
            self.show_hud_req.emit()
        return img

    def _take_screenshot_action(self) -> str:
        try:
            img = self._capture_screen_image()
            save_dir = Path.home() / "Desktop" / "JARVIS_Screenshots"
            save_dir.mkdir(parents=True, exist_ok=True)
            fname = f"screenshot_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
            img.save(save_dir / fname)
            return "স্ক্রিনশট ডেস্কটপে সেভ করে দিয়েছি।"
        except Exception as e:
            return f"স্ক্রিনশট নিতে সমস্যা হয়েছে: {e}"

    def _speak_timer_alert(self, msg: str):
        with self.session_lock:
            sid = self.session_id
            self._allow_followup = False
        self.cancel_speech_event.clear()
        self.tts_queue.put((sid, msg))
        self.tts_queue.put((sid, "__DONE__"))

    def _deliver_proactive_alert(self, msg: str, badge: str = "GUARDIAN 🛡️") -> bool:
        if self.shutdown_flag or self._is_audio_busy():
            return False
        with self.session_lock:
            sid = self.session_id
            self._allow_followup = False
        self.cancel_speech_event.clear()
        self.sfx.play("ack")
        self.route_badge_changed.emit(badge)
        self.tts_queue.put((sid, msg))
        self.tts_queue.put((sid, "__DONE__"))
        return True

    def _trigger_power_fx(self, fx_kind: str, label: str = ""):
        """সুপারপাওয়ার এনার্জি শকওয়েভ ও লাইভ কোড ফোর্জ প্যানেল চালু করে।"""
        try:
            jarvis_fx.dispatch(fx_kind, label)
        except Exception:
            pass
        try:
            cb = getattr(self, "power_fx_callback", None)
            if callable(cb):
                cb(fx_kind, label)
        except Exception:
            pass

    def announce_big_task_done(self, msg: str, badge: str = "DONE ✅"):
        """ব্যাকগ্রাউন্ডের বড় কাজ শেষ হলে কাউকে বাধা না দিয়ে সুন্দরভাবে ঘোষণা করে।"""
        deadline = time.time() + 10.0
        while time.time() < deadline and (self.is_listening or self.is_processing or self._is_audio_busy()):
            if self.shutdown_flag:
                return
            time.sleep(0.25)
        if self.shutdown_flag:
            return
        with self.session_lock:
            sid = self.session_id
            self._allow_followup = False
        self.cancel_speech_event.clear()
        self.sfx.play("ack")
        self.route_badge_changed.emit(badge)
        self.subtitle_changed.emit(msg)
        self.tts_queue.put((sid, msg))
        self.tts_queue.put((sid, "__DONE__"))

    def _try_fast_side_task(self, text: str) -> tuple[bool, str, str]:
        """$0-credit fast side tasks (scroll, tabs, refresh, zoom, credit check, voice switch, apps/web)."""
        import ctypes
        import shutil
        import subprocess
        import webbrowser

        low = (text or "").strip().lower()
        if not low:
            return False, "", ""

        u32 = ctypes.windll.user32

        def _tap_vk(vk_code: int, times: int = 1):
            for _ in range(times):
                u32.keybd_event(vk_code, 0, 0, 0)
                u32.keybd_event(vk_code, 0, 2, 0)

        def _hotkey(*vk_codes: int):
            for vk in vk_codes:
                u32.keybd_event(vk, 0, 0, 0)
            for vk in reversed(vk_codes):
                u32.keybd_event(vk, 0, 2, 0)

        # -1. প্রজেক্ট ZIP এক্সপোর্ট, ফোনে দেখার লিংক ও আনডু ($0 ক্রেডিট)
        def _get_wb():
            wb_i = getattr(self.brain, "web_builder", None)
            if wb_i is not None:
                return wb_i
            for _v in vars(self.brain).values():
                if type(_v).__name__ == "WebBuilder":
                    return _v
            return None

        if any(c in low for c in ("বানানো সাইট", "আমার সাইটগুলো", "সব সাইট দেখাও", "প্রজেক্ট লিস্ট", "প্রজেক্টগুলো", "my websites", "list projects", "saved websites", "show projects")) and len(low) < 65:
            wb_i = _get_wb()
            if wb_i is not None and hasattr(wb_i, "list_saved_projects"):
                ok_p, msg_p = wb_i.list_saved_projects()
                self._trigger_power_fx("power", "SAVED SITES")
                return True, msg_p, "SITES 📂"

        # পুরোনো সেভ থাকা সাইট সরাসরি চালু করা ($0 খরচ)
        _is_new_build = any(b in low for b in ("বানা", "তৈরি", "build", "create", "make a", "develop", "এডিট", "edit"))
        _wants_launch = any(o in low for o in ("খোল", "খুলে", "ওপেন", "চালু", "open", "launch", "start", "run"))
        _mentions_site = any(s in low for s in ("সাইট", "ওয়েবসাইট", "ওয়েবসাইট", "প্রজেক্ট", "পোর্টফোলিও", "রেস্টুরেন্ট", "নিউজ", "টিক-ট্যাক-টো", "portfolio", "restaurant", "project", "website"))
        if _wants_launch and _mentions_site and not _is_new_build and len(low) < 75:
            wb_i = _get_wb()
            if wb_i is not None and hasattr(wb_i, "_find_project_dir"):
                q_clean = low
                for fw in (
                    "আমার", "বানানো", "তৈরি করা", "সাইটটা", "সাইটটি", "সাইট",
                    "ওয়েবসাইটটা", "ওয়েবসাইটটা", "ওয়েবসাইট", "ওয়েবসাইট", "প্রজেক্টটা", "প্রজেক্ট",
                    "চালু করো", "চালু করে দাও", "চালু", "খুলে দাও", "খোলো", "খোল", "ওপেন করো", "ওপেন",
                    "একটু", "দাও", "করো", "দেখাও", "open", "launch", "start", "run", "my",
                    "website", "site", "project", "the",
                ):
                    q_clean = q_clean.replace(fw, " ")
                q_clean = " ".join(q_clean.split()).strip()
                # বাংলা নামকে ইংরেজি ফোল্ডার হিন্টে ম্যাপ করা
                q_map = {
                    "পোর্টফোলিও": "portfolio",
                    "রেস্টুরেন্ট": "restaurant",
                    "নিউজ": "news",
                    "টিক-ট্যাক-টো": "tic",
                    "গেম": "game",
                }
                for bk, ev in q_map.items():
                    if bk in q_clean:
                        q_clean = ev
                        break
                found_dir = wb_i._find_project_dir(q_clean)
                if found_dir is not None:
                    self.subtitle_changed.emit(f"'{found_dir.name}' সাইটটা চালু করছি ($0)...")
                    self._trigger_power_fx("power", f"LAUNCH: {found_dir.name}")
                    ok_run, msg_run = wb_i.launch_project(project_query=found_dir.name)
                    return True, msg_run, ("LAUNCH 🚀" if ok_run else "INFO")

        if any(c in low for c in ("জিপ করো", "জিপ বানাও", "জিপ ফাইল", "এক্সপোর্ট করো", "export zip", "zip project", "make zip")) and len(low) < 60:
            wb_i = _get_wb()
            if wb_i is not None and hasattr(wb_i, "export_project_zip"):
                ok_z, msg_z = wb_i.export_project_zip()
                self._trigger_power_fx("power", "EXPORT ZIP" if ok_z else "ZIP INFO")
                return True, msg_z, "EXPORT 📦"

        if any(c in low for c in ("ফোনে দেখ", "মোবাইলে দেখ", "ফোনের লিংক", "শেয়ার লিংক", "শেয়ার লিংক", "phone link", "lan link", "share link")) and len(low) < 60:
            wb_i = _get_wb()
            if wb_i is not None and hasattr(wb_i, "get_phone_share_info"):
                ok_l, msg_l = wb_i.get_phone_share_info()
                self._trigger_power_fx("power", "PHONE SHARE LINK" if ok_l else "NO SITE")
                return True, msg_l, "SHARE 📱"

        if any(c in low for c in ("আনডু করো", "আগের অবস্থায় ফেরত", "আগের অবস্থায় ফেরত", "শেষ এডিট বাতিল", "undo edit", "undo website")) and len(low) < 55:
            wb_i = _get_wb()
            if wb_i is not None and hasattr(wb_i, "undo_last_edit"):
                ok_u, msg_u = wb_i.undo_last_edit()
                self._trigger_power_fx("power", "UNDO EDIT" if ok_u else "UNDO INFO")
                return True, msg_u, "UNDO ↩️"

        # 0. ক্রেডিট ও খরচের হিসাব ($0 ক্রেডিট)
        if any(c in low for c in ("কত খরচ", "ক্রেডিট কত", "ক্রেডিট হিসাব", "আজ কত ক্রেডিট", "credit usage", "how much credit", "daily spend")):
            self._trigger_power_fx("power", "CREDIT REPORT")
            return True, credit_tracker.get_bengali_summary(), "CREDIT 💳"

        # 1. Live Voice Switch: Female (Nabanita) <-> Male (Bashkar)
        female_cues = (
            "female voice", "girl voice", "woman voice", "nabanita",
            "মেয়ে কণ্ঠ", "মেয়ে কণ্ঠ", "মেয়ে ভয়েস", "মেয়ে ভয়েস",
            "মেয়েদের গলা", "মেয়েদের গলা", "মেয়েদের কণ্ঠ", "মেয়েদের কণ্ঠ",
            "ফিমেল ভয়েস", "ফিমেল ভয়েস", "নবনীতা", "মেয়ে গলা", "মেয়ে গলা",
        )
        male_cues = (
            "male voice", "boy voice", "man voice", "bashkar",
            "ছেলে কণ্ঠ", "ছেলে ভয়েস", "ছেলে ভয়েস",
            "ছেলেদের গলা", "ছেলেদের কণ্ঠ", "মেল ভয়েস", "মেল ভয়েস",
            "ভাস্কর", "ছেলে গলা", "পুরুষ কণ্ঠ",
        )
        if any(c in low for c in female_cues):
            self.voice_name = "bn-BD-NabanitaNeural"
            self.voice_changed.emit("female")
            self._trigger_power_fx("power", "VOICE: NABANITA (FEMALE)")
            return True, "ঠিক আছে, এখন থেকে আমি মেয়ে কণ্ঠে কথা বলবো। বলো, কী সাহায্য করবো?", "VOICE 🎙️"

        if any(c in low for c in male_cues):
            self.voice_name = "bn-IN-BashkarNeural"
            self.voice_changed.emit("male")
            self._trigger_power_fx("power", "VOICE: BASHKAR (MALE)")
            return True, "ঠিক আছে, এখন থেকে আমি ছেলে কণ্ঠে কথা বলবো। বলো, কী সাহায্য করবো?", "VOICE 🎙️"

        # 2. Active Big Task status or cancel
        if self.brain.is_big_task_running():
            cancel_cues = (
                "বিল্ড বন্ধ", "বিল্ড বাতিল", "কাজটা বন্ধ", "কাজ বন্ধ", "কাজ বাতিল",
                "ওয়েবসাইট বাতিল", "ওয়েবসাইট বাতিল", "গেম বাতিল", "cancel build", "stop build", "stop big task",
            )
            if any(c in low for c in cancel_cues):
                _, msg = self.brain.cancel_big_task()
                self._trigger_power_fx("cancel", "CANCELLED")
                return True, msg, "CANCEL 🛑"

            status_cues = ("কতদূর হলো", "কতদূর হল", "কাজ কতদূর", "কাজ কি শেষ", "কী করছ", "কি করছ", "build status")
            if any(c in low for c in status_cues):
                return True, self.brain.get_big_task_status(), "STATUS 🛠️"

        # 3. $0 স্ক্রল, রিফ্রেশ, ট্যাব ও জুম কন্ট্রোল
        is_build_req = any(b in low for b in ("বানা", "তৈরি", "গেম", "build", "create", "make a", "develop"))
        if not is_build_req and len(low) < 62:
            if any(w in low for w in ("উপরে স্ক্রল", "উপরে নামা", "উপরে যাও", "scroll up", "page up")):
                u32.mouse_event(0x0800, 0, 0, 600, 0)
                self._trigger_power_fx("power", "SCROLL UP")
                return True, "উপরে স্ক্রল করে দিয়েছি।", "LOCAL ⚡"

            if any(w in low for w in ("স্ক্রল", "scroll down", "scroll", "নিচে নামাও", "আরেকটু নিচে", "নিচে দেখাও")):
                u32.mouse_event(0x0800, 0, 0, -600, 0)
                self._trigger_power_fx("power", "SCROLL DOWN")
                return True, "নিচে স্ক্রল করে দিয়েছি।", "LOCAL ⚡"

            if any(w in low for w in ("রিফ্রেশ", "রিলোড", "refresh", "reload")):
                _hotkey(0x11, 0x52)  # Ctrl+R
                self._trigger_power_fx("power", "PAGE REFRESH")
                return True, "পেজটা রিফ্রেশ করে দিয়েছি।", "LOCAL ⚡"

            if any(w in low for w in ("নতুন ট্যাব", "new tab")):
                _hotkey(0x11, 0x54)  # Ctrl+T
                self._trigger_power_fx("power", "NEW TAB")
                return True, "নতুন ট্যাব খুলে দিয়েছি।", "LOCAL ⚡"

            if any(w in low for w in ("ট্যাব বন্ধ", "এই ট্যাব বন্ধ", "close tab")):
                _hotkey(0x11, 0x57)  # Ctrl+W
                self._trigger_power_fx("power", "CLOSE TAB")
                return True, "ট্যাবটা বন্ধ করে দিয়েছি।", "LOCAL ⚡"

            if any(w in low for w in ("পরের ট্যাব", "নেক্সট ট্যাব", "next tab")):
                _hotkey(0x11, 0x09)  # Ctrl+Tab
                self._trigger_power_fx("power", "NEXT TAB")
                return True, "পরের ট্যাবে চলে গেছি।", "LOCAL ⚡"

            if any(w in low for w in ("আগের ট্যাব", "previous tab", "prev tab")):
                _hotkey(0x11, 0x10, 0x09)  # Ctrl+Shift+Tab
                self._trigger_power_fx("power", "PREVIOUS TAB")
                return True, "আগের ট্যাবে ফিরে গেছি।", "LOCAL ⚡"

            if any(w in low for w in ("জুম ইন", "বড় করো", "বড় করো", "zoom in")):
                _hotkey(0x11, 0xBB)  # Ctrl++
                self._trigger_power_fx("power", "ZOOM IN")
                return True, "একটু জুম ইন করে দিয়েছি।", "LOCAL ⚡"

            if any(w in low for w in ("জুম আউট", "ছোট করো", "zoom out")):
                _hotkey(0x11, 0xBD)  # Ctrl+-
                self._trigger_power_fx("power", "ZOOM OUT")
                return True, "একটু জুম আউট করে দিয়েছি।", "LOCAL ⚡"

        # 4. Volume control ($0 credit)
        if any(w in low for w in ("ভলিউম বাড়া", "ভলিউম বাড়া", "সাউন্ড বাড়া", "সাউন্ড বাড়া", "আওয়াজ বাড়া", "আওয়াজ বাড়া", "volume up", "louder")):
            _tap_vk(0xAF, 6)
            self._trigger_power_fx("power", "VOLUME UP")
            return True, "ভলিউম বাড়িয়ে দিয়েছি।", "POWER ⚡"

        if any(w in low for w in ("ভলিউম কমা", "সাউন্ড কমা", "আওয়াজ কমা", "আওয়াজ কমা", "volume down", "quieter", "volume low")):
            _tap_vk(0xAE, 6)
            self._trigger_power_fx("power", "VOLUME DOWN")
            return True, "ভলিউম কমিয়ে দিয়েছি।", "POWER ⚡"

        if any(w in low for w in ("ভলিউম মিউট", "সাউন্ড মিউট", "সাউন্ড বন্ধ", "mute volume", "mute audio", "আনমিউট", "unmute")):
            _tap_vk(0xAD, 1)
            self._trigger_power_fx("power", "AUDIO MUTE")
            return True, "সাউন্ড মিউট টগল করে দিয়েছি।", "POWER ⚡"

        # 5. Smart Instant App & Web Launcher ($0 credit)
        wants_open = any(o in low for o in ("খোল", "খুলে", "ওপেন", "চালু", "ঢোক", "যাও", "open", "launch", "start", "go to"))

        if wants_open and not is_build_req and len(low) < 75:
            if any(w in low for w in ("ফাইল এক্সপ্লোরার", "ফাইল ম্যানেজার", "file explorer", "open explorer", "this pc", "দিস পিসি")):
                subprocess.Popen(["explorer.exe"])
                self._trigger_power_fx("power", "LAUNCHING EXPLORER")
                return True, "ফাইল এক্সপ্লোরার খুলে দিয়েছি।", "POWER ⚡"

            if any(w in low for w in ("ক্রোম খোল", "ক্রোম ওপেন", "গুগল ক্রোম", "open chrome", "launch chrome")) and len(low) < 48:
                subprocess.Popen(["cmd", "/c", "start", "", "chrome"], creationflags=0x08000000)
                self._trigger_power_fx("power", "LAUNCHING CHROME")
                return True, "গুগল ক্রোম খুলে দিয়েছি।", "POWER ⚡"

            def _find_office_exe(exe_name: str) -> str | None:
                found = shutil.which(exe_name)
                if found:
                    return found
                roots = [
                    Path("C:/Program Files/Microsoft Office/root/Office16"),
                    Path("C:/Program Files (x86)/Microsoft Office/root/Office16"),
                    Path("C:/Program Files/Microsoft Office/Office16"),
                ]
                for r in roots:
                    cand = r / exe_name
                    if cand.exists():
                        return str(cand)
                return None

            office_apps = [
                (("excel", "এক্সেল"), "EXCEL.EXE", "https://excel.cloud.microsoft", "এক্সেল", "EXCEL"),
                (("ms word", "microsoft word", "ওয়ার্ড খোল", "ওয়ার্ড খোল", "open word"), "WINWORD.EXE", "https://docs.google.com", "মাইক্রোসফট ওয়ার্ড", "WORD"),
                (("powerpoint", "পাওয়ারপয়েন্ট", "পাওয়ারপয়েন্ট"), "POWERPNT.EXE", "https://slides.google.com", "পাওয়ারপয়েন্ট", "POWERPOINT"),
            ]
            for keys, exe_name, web_url, bn_name, badge_name in office_apps:
                if any(k in low for k in keys):
                    exe_path = _find_office_exe(exe_name)
                    if exe_path:
                        subprocess.Popen([exe_path])
                        self._trigger_power_fx("power", f"LAUNCHING {badge_name}")
                        return True, f"{bn_name} খুলে দিয়েছি।", "POWER ⚡"
                    webbrowser.open(web_url)
                    self._trigger_power_fx("power", f"OPENING {badge_name} WEB")
                    return True, f"পিসিতে অ্যাপ না থাকায় ব্রাউজারে {bn_name} খুলে দিয়েছি।", "WEB ⚡"

            web_apps = [
                (("chatgpt", "chat gpt", "চ্যাটজিপিটি", "চ্যাট জিপিটি"), "https://chatgpt.com", "চ্যাটজিপিটি", "CHATGPT"),
                (("gemini", "জেমিনি", "জেমিনাই"), "https://gemini.google.com", "জেমিনি", "GEMINI"),
                (("claude", "ক্লড"), "https://claude.ai", "ক্লড", "CLAUDE"),
                (("deepseek", "ডিপসিক"), "https://chat.deepseek.com", "ডিপসিক", "DEEPSEEK"),
                (("perplexity", "পারপ্লেক্সিটি"), "https://www.perplexity.ai", "পারপ্লেক্সিটি", "PERPLEXITY"),
                (("gmail", "জিমেইল", "ইমেইল", "mail"), "https://mail.google.com", "জিমেইল", "GMAIL"),
                (("google drive", "ড্রাইভ", "open drive", "launch drive"), "https://drive.google.com", "গুগল ড্রাইভ", "GOOGLE DRIVE"),
                (("google docs", "গুগল ডক্স", "open docs"), "https://docs.google.com", "গুগল ডক্স", "GOOGLE DOCS"),
                (("google sheets", "গুগল শিট", "open sheets"), "https://sheets.google.com", "গুগল শিটস", "GOOGLE SHEETS"),
                (("youtube", "ইউটিউব"), "https://www.youtube.com", "ইউটিউব", "YOUTUBE"),
                (("github", "গিটহাব"), "https://github.com", "গিটহাব", "GITHUB"),
                (("canva", "ক্যানভা"), "https://www.canva.com", "ক্যানভা", "CANVA"),
                (("whatsapp", "হোয়াটসঅ্যাপ", "হোয়াটসঅ্যাপ"), "https://web.whatsapp.com", "হোয়াটসঅ্যাপ", "WHATSAPP"),
                (("facebook", "ফেসবুক"), "https://www.facebook.com", "ফেসবুক", "FACEBOOK"),
                (("instagram", "ইনস্টাগ্রাম"), "https://www.instagram.com", "ইনস্টাগ্রাম", "INSTAGRAM"),
                (("linkedin", "লিংকডইন"), "https://www.linkedin.com", "লিংকডইন", "LINKEDIN"),
                (("google maps", "গুগল ম্যাপ", "ম্যাপস"), "https://maps.google.com", "গুগল ম্যাপস", "MAPS"),
                (("translate", "ট্রান্সলেট"), "https://translate.google.com", "গুগল ট্রান্সলেট", "TRANSLATE"),
                (("notion", "নোশন"), "https://www.notion.so", "নোশন", "NOTION"),
                (("figma", "ফিগমা"), "https://www.figma.com", "ফিগমা", "FIGMA"),
                (("netflix", "নেটফ্লিক্স"), "https://www.netflix.com", "নেটফ্লিক্স", "NETFLIX"),
                (("spotify", "স্পটিফাই"), "https://open.spotify.com", "স্পটিফাই", "SPOTIFY"),
            ]
            for keys, url, bn_name, badge_name in web_apps:
                if any(k in low for k in keys):
                    webbrowser.open(url)
                    self._trigger_power_fx("power", f"OPENING {badge_name}")
                    return True, f"{bn_name} খুলে দিয়েছি।", "WEB ⚡"

        return False, "", ""


    def _process_command(
        self,
        user_text: str,
        sid: int,
        abort_ev: threading.Event,
        from_followup: bool = False,
    ):
        try:
            if not self._is_current(sid, abort_ev):
                return

            # ব্যাকগ্রাউন্ড কাজের কলব্যাক একবারেই যুক্ত করে রাখা
            self.brain._ensure_big_task_state()
            if self.brain.on_big_task_done is None:
                self.brain.on_big_task_done = self.announce_big_task_done
            if self.brain.on_power_fx is None:
                self.brain.on_power_fx = self._trigger_power_fx

            cleaned_text = stt_normalizer.fix_stt_text(strip_leading_wake_word(user_text))

            if is_goodbye_phrase(cleaned_text):
                self._allow_followup = False
                self.route_badge_changed.emit("STANDBY 💤")
                self.tts_queue.put((sid, "ঠিক আছে, ডাকলেই চলে আসব।"))
                self.tts_queue.put((sid, "__DONE__"))
                return

            # $0 ক্রেডিট সুপার-ফাস্ট সাইড কাজ (বড় কাজ চললেও সাথে সাথে কাজ করবে)
            fast_ok, fast_reply, fast_badge = self._try_fast_side_task(cleaned_text)
            if fast_ok:
                if not self._is_current(sid, abort_ev):
                    return
                self.route_badge_changed.emit(fast_badge)
                if fast_reply:
                    self.tts_queue.put((sid, fast_reply))
                    self.tts_queue.put((sid, "__DONE__"))
                else:
                    self.state_changed.emit("idle")
                return

            handled, reply = local_router.route_local_command(
                cleaned_text,
                on_timer_done=self._speak_timer_alert,
                ask_confirm=lambda lbl: self._ask_user_confirmation(lbl, sid),
                take_screenshot_cb=self._take_screenshot_action,
            )
            if handled:
                if not self._is_current(sid, abort_ev):
                    return
                self._trigger_power_fx("power", "LOCAL POWER ⚡")
                self.route_badge_changed.emit("LOCAL ⚡")
                if reply:
                    self.tts_queue.put((sid, reply))
                    self.tts_queue.put((sid, "__DONE__"))
                else:
                    self.state_changed.emit("idle")
                return

            self.route_badge_changed.emit("AI PLAN 🧠")
            self.brain.run_plan(cleaned_text, sid, abort_ev)
        finally:
            self.is_processing = False

    def _naturalize_spoken_text(self, text: str) -> str:
        import unicodedata

        t = unicodedata.normalize("NFC", (text or "").strip())
        if not t:
            return ""
        t = t.replace("\u200b", "").replace("\ufeff", "")

        # 1. ভাঙা JSON ঢুকে গেলে শুধু আসল reply টুকু নেওয়া
        if t.startswith("{") and ('"reply"' in t or '"steps"' in t):
            m = re.search(r'"reply"\s*:\s*"([^"]+)"', t)
            t = m.group(1) if m else "কাজটি প্রসেস করছি, একটু অপেক্ষা করো।"

        # 2. কখনোই কাঁচা কোড বা টেকনিক্যাল এরর মুখে পড়বে না
        low_t = t.lower()
        tech_leaks = (
            "ধাপ '", "চালাতে এরর", "is not defined", "traceback", "nameerror",
            "typeerror", "keyerror", "build_website", "edit_website", "runtime error",
            "display:grid", "border-radius", "grid-template", "<html", "<style", "<script",
        )
        if any(k in low_t for k in tech_leaks) or (t.count("{") >= 2 and t.count(";") >= 2):
            return "হুম, ভেতরে ছোট একটা টেকনিক্যাল জট লেগেছে। চিন্তা নেই, আমি সিস্টেমটা গুছিয়ে নিচ্ছি—আরেকবার বলো তো, ঠিক করে দিচ্ছি।"

        # 3. লিংক ও ফাইলের নাম পরিষ্কার করা
        t = re.sub(r"https?://localhost:(\d+)(/[\w\-/]*)?", r"লোকালহোস্ট \1 পোর্টে", t)
        t = re.sub(r"https?://\S+", "ওয়েব লিংক", t)
        t = re.sub(r"['\x22]?[\w\-./]+\.(?:jpg|jpeg|png|webp|gif)['\x22]?", "ছবি ফাইলটি", t, flags=re.I)
        t = re.sub(r"['\x22]?[\w\-./]+\.(?:mp4|mkv|avi|mov)['\x22]?", "ভিডিও ফাইলটি", t, flags=re.I)
        t = re.sub(r"['\x22]?[\w\-./]+\.(?:pdf|docx|txt)['\x22]?", "ডকুমেন্ট ফাইলটি", t, flags=re.I)
        t = re.sub(r"['\x22]?[\w\-./]+\.(?:html|css|js|jsx|py|json)['\x22]?", "কোড ফাইলটি", t, flags=re.I)

        # 4. দশমিক সংখ্যা ঠিক রাখা (যাতে কখনো ডট ভুল না পড়ে)
        t = re.sub(r"(\d+)\.(\d+)", r"\1 দশমিক \2", t)
        t = re.sub(r"([০-৯]+)\.([০-৯]+)", r"\1 দশমিক \2", t)

        # 5. ইংরেজি শব্দগুলো স্বাভাবিক বাংলায় রূপান্তর (মাঝে অযথা ফাঁকা না দিয়ে)
        en_to_bn = [
            (r"\btic[\s\-]*tac[\s\-]*toe\b", "টিক-ট্যাক-টো"),
            (r"\bfile\s+explorer\b", "ফাইল এক্সপ্লোরার"),
            (r"\bsingle[\s\-]*player\b", "সিঙ্গেল প্লেয়ার"),
            (r"\bmulti[\s\-]*player\b", "মাল্টিপ্লেয়ার"),
            (r"\bchrome\b", "ক্রোম"),
            (r"\boffline\b", "অফলাইন"),
            (r"\bonline\b", "অনলাইন"),
            (r"\bdownload\b", "ডাউনলোড"),
            (r"\bscreenshot\b", "স্ক্রিনশট"),
            (r"\bwebsite\b", "ওয়েবসাইট"),
            (r"\bvolume\b", "ভলিউম"),
            (r"\blocalhost\b", "লোকালহোস্ট"),
            (r"\b3d\b", "থ্রিডি"),
            (r"\b2d\b", "টুডি"),
            (r"\bgb\b", "জিবি"),
            (r"\bmb\b", "এমবি"),
            (r"\bcpu\b", "সিপিইউ"),
            (r"\bgpu\b", "জিপিইউ"),
            (r"\bram\b", "র‍্যাম"),
            (r"\bai\b", "এআই"),
        ]
        for pat, rep in en_to_bn:
            t = re.sub(pat, rep, t, flags=re.I)

        # 6. ভবিষ্যৎ ক্রিয়ায় শেষের 'ো' যোগ করা (বানাব -> বানাবো, করব -> করবো)
        bn_future_verbs = (
            "বানাব", "করব", "দেব", "খুলব", "পারব", "বলব", "রাখব", "দেখব",
            "যাব", "নেব", "হব", "থাকব", "পাব", "আসব", "খেলব", "চালব",
            "চালাব", "বসাব", "সাজাব", "পাঠাব", "জানাব", "শিখব", "লিখব",
            "শুনব", "খুঁজব", "কিনব", "বদলাব", "থামাব", "নামাব", "জানব",
            "চিনব", "বুঝব", "ধরব", "ছাড়ব", "ছাড়ব", "পড়ব", "পড়ব", "ফিরব",
        )
        for verb in bn_future_verbs:
            t = re.sub(rf"(?<![\u0980-\u09FF]){verb}(?![\u0980-\u09FF])", verb + "ো", t)

        # 7. খালি '.' সরানো যাতে কখনো 'ফুটকি' না বলে
        t = t.replace("...", ", ").replace("..", ", ")
        t = re.sub(r"\.(?=[A-Za-z\u0980-\u09FF])", " ", t)
        t = t.replace(".", "।")
        t = t.replace("->", ", ").replace("—", ", ").replace("–", ", ")
        t = re.sub(r"[`*_#~{}\[\]<>\\;/=]+", " ", t)
        # ইমোজি ও অদৃশ্য চিহ্ন বাদ দেওয়া (যাতে শেষ স্বর ঝুলে না থাকে)
        t = re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf]", "", t)
        t = re.sub(r"\s+", " ", t).strip()
        t = re.sub(r"[,;:\-—–\s]+$", "", t).strip()
        if t and t[-1] not in ("।", "?", "!"):
            t = t + "।"
        return t

    async def _synthesize_bytes(self, text: str) -> bytes:
        spoken = self._naturalize_spoken_text(text)
        if not spoken:
            return b""
        rate = os.environ.get("JARVIS_VOICE_RATE", "").strip()
        pitch = os.environ.get("JARVIS_VOICE_PITCH", "").strip()
        kwargs = {}
        if rate and rate not in ("+0%", "0%"):
            kwargs["rate"] = rate
        if pitch and pitch not in ("+0Hz", "0Hz"):
            kwargs["pitch"] = pitch
        try:
            communicate = edge_tts.Communicate(spoken, self.voice_name, **kwargs)
            audio_chunks = []
            async for msg in communicate.stream():
                if msg["type"] == "audio":
                    audio_chunks.append(msg["data"])
            return b"".join(audio_chunks)
        except Exception:
            communicate = edge_tts.Communicate(spoken, self.voice_name)
            audio_chunks = []
            async for msg in communicate.stream():
                if msg["type"] == "audio":
                    audio_chunks.append(msg["data"])
            return b"".join(audio_chunks)

    def _tts_worker(self):
        while not self.shutdown_flag:
            try:
                sid, item = self.tts_queue.get(timeout=0.2)
            except queue.Empty:
                continue

            if not self._is_current(sid) or self.cancel_speech_event.is_set():
                continue

            if item == "__DONE__":
                self.is_speaking = False
                if (
                    self.tts_queue.empty()
                    and not self.is_listening
                    and not self.is_processing
                    and self._is_current(sid)
                ):
                    last_txt = self._last_spoken_text
                    self._last_spoken_text = ""
                    want_followup = self._allow_followup and (
                        self.conversation_mode or should_auto_followup(last_txt)
                    )
                    if want_followup:
                        time.sleep(0.36)
                        if self._is_current(sid) and not self.is_listening and not self.is_processing:
                            self.start_listening(follow_up=True, from_wake=False)
                            continue
                    self.route_badge_changed.emit("")
                    self.state_changed.emit("idle")
                continue

            try:
                self._last_spoken_text = item
                cache_file = self._cache_path(item)
                if cache_file.exists():
                    mp3_bytes = cache_file.read_bytes()
                else:
                    mp3_bytes = asyncio.run(self._synthesize_bytes(item))
                    if mp3_bytes and len(item) <= 70:
                        try:
                            cache_file.write_bytes(mp3_bytes)
                        except Exception:
                            pass

                if not mp3_bytes or not self._is_current(sid) or self.cancel_speech_event.is_set():
                    continue
                self.is_speaking = True
                self.state_changed.emit("speaking")
                self.subtitle_changed.emit(item)
                pygame.mixer.music.load(io.BytesIO(mp3_bytes), "mp3")
                pygame.mixer.music.play()
                while pygame.mixer.music.get_busy():
                    if not self._is_current(sid) or self.cancel_speech_event.is_set() or self.shutdown_flag:
                        pygame.mixer.music.stop()
                        break
                    time.sleep(0.04)
                time.sleep(0.14)
                pygame.mixer.music.unload()
                self.is_speaking = False
            except Exception as e:
                self.is_speaking = False
                print("TTS error:", e)
                if self._is_current(sid):
                    self.subtitle_changed.emit(item)


HUD_HTML = (
    r"""<!DOCTYPE html>
<html lang="bn">
<head>
<meta charset="UTF-8">
<style>
  @import url('https://fonts.googleapis.com/css2?family=Orbitron:wght@500;700;800&family=Plus+Jakarta+Sans:wght@500;600;700&family=Hind+Siliguri:wght@400;600;700&display=swap');

  :root {
    --mood: #38bdf8;
    --mood-soft: rgba(56, 189, 248, 0.16);
    --mood-glow: rgba(56, 189, 248, 0.38);
    --glass-bg: linear-gradient(155deg, rgba(10, 16, 28, 0.93) 0%, rgba(15, 23, 38, 0.95) 100%);
    --card-bg: rgba(7, 14, 26, 0.82);
    --border: rgba(148, 210, 255, 0.18);
    --ink: #f1f5f9;
    --muted: #94a3b8;
  }

  body.mood-listening { --mood: #10b981; --mood-soft: rgba(16, 185, 129, 0.18); --mood-glow: rgba(16, 185, 129, 0.42); }
  body.mood-thinking  { --mood: #f59e0b; --mood-soft: rgba(245, 158, 11, 0.18); --mood-glow: rgba(245, 158, 11, 0.42); }
  body.mood-speaking  { --mood: #38bdf8; --mood-soft: rgba(56, 189, 248, 0.20); --mood-glow: rgba(56, 189, 248, 0.45); }

  * { margin: 0; padding: 0; box-sizing: border-box; user-select: none; }
  html, body {
    width: 100%; height: 100%;
    background: transparent !important;
    overflow: hidden;
    font-family: 'Plus Jakarta Sans', 'Hind Siliguri', sans-serif;
    color: var(--ink);
  }

  /* পিওর ট্রান্সপারেন্ট স্টাইল — বাইরের কোনো বক্স নেই, কোর সরাসরি ডেস্কটপে ভাসবে */
  .hud-shell {
    width: 404px;
    margin: 8px;
    padding: 8px;
    border-radius: 0;
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 9px;
    position: relative;
  }

  .hud-shell::before {
    display: none;
  }

  .top-bar {
    width: 100%;
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 6px 8px;
    border-radius: 13px;
    background: rgba(7, 14, 26, 0.82);
    border: 1px solid rgba(56, 189, 248, 0.28);
    box-shadow: 0 8px 20px rgba(2, 6, 18, 0.35);
    cursor: grab;
  }
  .top-bar:active { cursor: grabbing; }

  .drag-left { display: flex; align-items: center; gap: 6px; }
  .grip { color: rgba(148, 163, 184, 0.6); font-size: 12px; letter-spacing: -1px; }
  .owner-tag {
    font-family: 'Orbitron', sans-serif;
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 1.4px;
    color: #f8fafc;
  }
  .owner-tag span { color: var(--mood); }

  .top-controls { display: flex; align-items: center; gap: 4px; }

  .pill-btn {
    font-family: 'Orbitron', sans-serif;
    font-size: 7.5px;
    font-weight: 700;
    padding: 3.5px 6.5px;
    border-radius: 7px;
    border: 1px solid rgba(148, 163, 184, 0.25);
    background: rgba(255, 255, 255, 0.04);
    color: var(--muted);
    cursor: pointer;
    transition: all 0.2s ease;
  }
  .pill-btn:hover { background: rgba(255, 255, 255, 0.12); color: #fff; }
  .pill-btn.on {
    border-color: rgba(16, 185, 129, 0.55);
    background: rgba(16, 185, 129, 0.16);
    color: #6ee7b7;
  }
  .pill-btn.loading {
    border-color: rgba(245, 158, 11, 0.6);
    color: #fcd34d;
  }
  .pill-btn.voice-m {
    border-color: rgba(56, 189, 248, 0.5);
    background: rgba(56, 189, 248, 0.14);
    color: #7dd3fc;
  }
  .pill-btn.voice-f {
    border-color: rgba(244, 114, 182, 0.55);
    background: rgba(244, 114, 182, 0.16);
    color: #f9a8d4;
  }

  .status-pill {
    display: flex; align-items: center; gap: 5px;
    padding: 3px 7px;
    border-radius: 99px;
    background: rgba(255, 255, 255, 0.045);
    border: 1px solid rgba(255, 255, 255, 0.08);
    font-family: 'Orbitron', sans-serif;
    font-size: 7px;
    font-weight: 700;
    letter-spacing: 0.7px;
    color: #e2e8f0;
  }
  .dot {
    width: 6.5px; height: 6.5px; border-radius: 50%;
    background: var(--mood);
    box-shadow: 0 0 10px var(--mood);
    animation: pulse 1.8s infinite;
  }

  .icon-btn {
    width: 22px; height: 22px;
    display: flex; align-items: center; justify-content: center;
    background: rgba(255, 255, 255, 0.05);
    border: 1px solid rgba(255, 255, 255, 0.1);
    color: #cbd5e1;
    font-size: 10px;
    border-radius: 7px;
    cursor: pointer;
    transition: all 0.18s ease;
  }
  .icon-btn:hover { background: rgba(255, 255, 255, 0.16); color: #fff; }
  .icon-btn.danger:hover { background: rgba(239, 68, 68, 0.28); border-color: rgba(248, 113, 113, 0.6); color: #fecaca; }

  /* লিভিং কোর এরিয়া */
  .core-box {
    position: relative;
    width: 214px; height: 214px;
    display: flex; align-items: center; justify-content: center;
    cursor: pointer;
  }
  canvas { position: absolute; top: 0; left: 0; }

  .route-float {
    position: absolute;
    bottom: 2px;
    font-family: 'Orbitron', sans-serif;
    font-size: 7.5px;
    font-weight: 700;
    letter-spacing: 0.9px;
    padding: 3px 9px;
    border-radius: 99px;
    background: rgba(8, 14, 26, 0.9);
    border: 1px solid var(--mood);
    color: var(--mood);
    display: none;
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.45);
  }
  .route-float.show { display: inline-block; }

  .boot-overlay {
    position: absolute;
    background: rgba(8, 14, 26, 0.92);
    border: 1px solid rgba(56, 189, 248, 0.45);
    padding: 9px 15px;
    border-radius: 12px;
    text-align: center;
    font-family: 'Orbitron', sans-serif;
    font-size: 9px;
    letter-spacing: 1.8px;
    color: #cbd5e1;
    box-shadow: 0 12px 28px rgba(0, 0, 0, 0.55);
    transition: opacity 0.8s ease;
    pointer-events: none;
  }
  .boot-overlay .welcome-name {
    font-size: 13px; color: #38bdf8; margin-top: 3px; font-weight: 800;
  }

  /* সাবটাইটেল কার্ড + মিনি ভয়েস স্পেকট্রাম */
  .subtitle-card {
    width: 100%;
    padding: 10px 13px;
    background: rgba(7, 14, 26, 0.84);
    border: 1px solid rgba(56, 189, 248, 0.26);
    box-shadow: 0 8px 20px rgba(2, 6, 18, 0.35);
    border-radius: 14px;
    min-height: 54px;
    max-height: 78px;
    overflow-y: auto;
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .subtitle-card::-webkit-scrollbar { width: 4px; }
  .subtitle-card::-webkit-scrollbar-thumb { background: rgba(148, 163, 184, 0.35); border-radius: 99px; }

  .eq-bars {
    display: flex; align-items: center; gap: 2.5px; height: 22px; flex-shrink: 0;
  }
  .eq-bars span {
    width: 2.8px; height: 6px; border-radius: 99px;
    background: var(--mood);
    opacity: 0.45;
    transition: height 0.12s ease, opacity 0.2s ease;
  }
  body.mood-speaking .eq-bars span,
  body.mood-listening .eq-bars span { opacity: 0.95; }

  .subtitle-text {
    flex: 1;
    font-family: 'Hind Siliguri', sans-serif;
    font-size: 13.5px;
    font-weight: 600;
    color: #f8fafc;
    line-height: 1.4;
    text-align: left;
    letter-spacing: 0 !important;
    animation: fadeInText 0.22s ease;
  }
  @keyframes fadeInText { from { opacity: 0.35; transform: translateY(2px); } to { opacity: 1; transform: translateY(0); } }

  /* অনুমতি বার */
  .confirm-bar {
    display: none; width: 100%;
    padding: 8px 11px;
    background: rgba(120, 53, 15, 0.35);
    border: 1px solid rgba(245, 158, 11, 0.65);
    border-radius: 12px;
    align-items: center; justify-content: space-between; gap: 8px;
  }
  .confirm-bar.show { display: flex; }
  .confirm-text { font-family: 'Hind Siliguri', sans-serif; font-size: 12.5px; color: #fde68a; font-weight: 600; }
  .confirm-btns { display: flex; gap: 6px; }
  .c-yes {
    background: #10b981; border: none; color: #052e16;
    font-family: 'Orbitron', sans-serif; font-size: 8.5px; font-weight: 800;
    padding: 5px 10px; border-radius: 7px; cursor: pointer;
  }
  .c-no {
    background: rgba(239, 68, 68, 0.22); border: 1px solid rgba(248, 113, 113, 0.6); color: #fecaca;
    font-family: 'Orbitron', sans-serif; font-size: 8.5px; font-weight: 700;
    padding: 5px 10px; border-radius: 7px; cursor: pointer;
  }

  /* টেলিমেট্রি + লাইভ মিনি প্রগ্রেস বার */
  .telemetry { width: 100%; display: grid; grid-template-columns: repeat(4, 1fr); gap: 7px; }
  .stat {
    background: var(--card-bg);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 11px;
    padding: 7px 7px 6px;
    display: flex; flex-direction: column; gap: 4px;
  }
  .stat-top { display: flex; justify-content: space-between; align-items: baseline; }
  .stat-label { font-family: 'Orbitron', sans-serif; font-size: 7px; font-weight: 700; color: var(--muted); letter-spacing: 0.7px; }
  .stat-val { font-family: 'Orbitron', sans-serif; font-size: 11px; font-weight: 700; color: #f8fafc; }
  .meter { width: 100%; height: 3.5px; border-radius: 99px; background: rgba(255, 255, 255, 0.08); overflow: hidden; }
  .meter-fill { height: 100%; width: 20%; border-radius: 99px; background: #38bdf8; transition: width 0.55s ease, background 0.35s ease; }

  /* পরিষ্কার ও স্পষ্ট অ্যাকশন বাটন */
  .action-row { width: 100%; display: flex; gap: 7px; }
  .talk-btn {
    flex: 2;
    background: linear-gradient(135deg, rgba(8, 28, 48, 0.90), rgba(2, 108, 168, 0.88));
    border: 1px solid rgba(56, 189, 248, 0.65);
    color: #f8fafc;
    font-family: 'Orbitron', sans-serif;
    font-size: 9.5px; font-weight: 800; letter-spacing: 1px;
    padding: 10px 0; border-radius: 12px; cursor: pointer;
    transition: all 0.2s ease;
  }
  .talk-btn:hover { background: rgba(14, 165, 233, 0.45); transform: translateY(-1px); }
  .talk-btn.listening {
    background: linear-gradient(135deg, #059669, #10b981);
    border-color: #34d399;
    color: #022c22;
  }
  .talk-btn.thinking {
    background: rgba(245, 158, 11, 0.22);
    border-color: rgba(251, 191, 36, 0.7);
    color: #fde68a;
  }
  .talk-btn.speaking {
    background: linear-gradient(135deg, #0284c7, #0ea5e9);
    border-color: #7dd3fc;
    color: #ffffff;
  }

  .vision-btn {
    flex: 1.05;
    background: rgba(8, 17, 32, 0.86);
    border: 1px solid rgba(56, 189, 248, 0.35);
    color: #e2e8f0;
    font-family: 'Orbitron', sans-serif;
    font-size: 8.5px; font-weight: 700;
    padding: 10px 0; border-radius: 12px; cursor: pointer;
    transition: all 0.2s ease;
  }
  .vision-btn:hover { background: rgba(255, 255, 255, 0.14); color: #fff; }

  .stop-btn {
    flex: 0.9;
    background: rgba(58, 14, 22, 0.84);
    border: 1px solid rgba(248, 113, 113, 0.45);
    color: #fecaca;
    font-family: 'Orbitron', sans-serif;
    font-size: 8.5px; font-weight: 700;
    padding: 10px 0; border-radius: 12px; cursor: pointer;
    transition: all 0.2s ease;
  }
  .stop-btn:hover { background: rgba(239, 68, 68, 0.3); color: #fff; }

  /* চ্যাট ইনপুট + হাই-কন্ট্রাস্ট SEND বাটন */
  .input-row { width: 100%; display: flex; gap: 7px; }
  .chat-input {
    flex: 1;
    background: rgba(7, 14, 26, 0.88);
    border: 1px solid rgba(148, 163, 184, 0.24);
    border-radius: 12px;
    padding: 9px 12px;
    color: #f8fafc;
    font-family: 'Hind Siliguri', sans-serif;
    font-size: 13.5px;
    outline: none;
    user-select: text;
    transition: border-color 0.2s ease;
  }
  .chat-input::placeholder { color: #64748b; }
  .chat-input:focus { border-color: var(--mood); }

  .send-btn {
    background: #0284c7;
    border: 1px solid #38bdf8;
    color: #ffffff;
    font-family: 'Orbitron', sans-serif;
    font-size: 9.5px; font-weight: 800; letter-spacing: 0.8px;
    padding: 0 15px; border-radius: 12px; cursor: pointer;
    transition: all 0.2s ease;
  }
  .send-btn:hover { background: #0ea5e9; transform: translateY(-1px); }

  /* ফ্লোটিং Dynamic Pill (মিনি ক্যাপসুল মোড) */
  .dynamic-pill {
    display: none;
    width: 214px; height: 48px;
    margin: 7px;
    padding: 0 10px 0 12px;
    border-radius: 999px;
    background: linear-gradient(135deg, rgba(10, 16, 28, 0.95), rgba(17, 26, 44, 0.95));
    border: 1px solid var(--mood);
    box-shadow: 0 12px 30px rgba(2, 6, 18, 0.6), 0 0 16px var(--mood-soft);
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    cursor: grab;
  }
  .dynamic-pill:active { cursor: grabbing; }
  .pill-left { display: flex; align-items: center; gap: 9px; }
  .pill-orb {
    width: 14px; height: 14px; border-radius: 50%;
    background: radial-gradient(circle at 35% 35%, #fff, var(--mood));
    box-shadow: 0 0 12px var(--mood);
    animation: pulse 1.6s infinite;
  }
  .pill-meta { display: flex; flex-direction: column; }
  .pill-title { font-family: 'Orbitron', sans-serif; font-size: 9.5px; font-weight: 800; color: #f8fafc; letter-spacing: 1px; }
  .pill-sub { font-family: 'Orbitron', sans-serif; font-size: 7px; font-weight: 700; color: var(--mood); letter-spacing: 0.7px; margin-top: 1px; }
  .pill-mic {
    width: 30px; height: 30px; border-radius: 50%;
    border: 1px solid rgba(255, 255, 255, 0.16);
    background: var(--mood-soft);
    color: #fff;
    font-size: 13px;
    display: flex; align-items: center; justify-content: center;
    cursor: pointer;
    transition: transform 0.18s ease, background 0.18s ease;
  }
  .pill-mic:hover { transform: scale(1.08); background: var(--mood); color: #04111d; }

  body.minimized .hud-shell { display: none; }
  body.minimized .dynamic-pill { display: flex; }

  @keyframes pulse { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: 0.5; transform: scale(0.84); } }
</style>
</head>
<body>
<div class="dynamic-pill" id="miniOrb" title="ক্লিক করলে বড় HUD খুলবে, টেনে সরাতে পারবে">
  <div class="pill-left">
    <div class="pill-orb"></div>
    <div class="pill-meta">
      <div class="pill-title">JARVIS</div>
      <div class="pill-sub" id="miniStatus">STANDBY</div>
    </div>
  </div>
  <button class="pill-mic" onclick="event.stopPropagation(); sendCmd('TALK')" title="কথা বলো">🎤</button>
</div>

<div class="hud-shell" id="hudWrapper">
  <div class="top-bar" id="dragBar">
    <div class="drag-left">
      <span class="grip">⋮⋮</span>
      <div class="owner-tag"><span>__OWNER__</span></div>
    </div>
    <div class="top-controls">
      <button class="pill-btn" id="wakeBtn" onclick="sendCmd('TOGGLE_WAKE')" title="'জার্ভিস' হ্যান্ডস-ফ্রি চালু/বন্ধ">WAKE</button>
      <button class="pill-btn on" id="chatBtn" onclick="sendCmd('TOGGLE_CHAT')" title="কথার পর অটো ফলো-আপ মোড">CHAT</button>
      <button class="pill-btn voice-m" id="voiceBtn" onclick="sendCmd('TOGGLE_VOICE')" title="ছেলে / মেয়ে কণ্ঠ বদলাও">♂ ভাস্কর</button>
      <div class="status-pill"><div class="dot" id="statusDot"></div><span id="statusText">STANDBY</span></div>
      <button class="icon-btn" onclick="sendCmd('TOGGLE_MINI')" title="মিনি ক্যাপসুল মোড">—</button>
      <button class="icon-btn danger" onclick="sendCmd('CLOSE')" title="বন্ধ করো">✕</button>
    </div>
  </div>

  <div class="core-box" onclick="sendCmd('TALK')">
    <canvas id="hudCanvas" width="214" height="214"></canvas>
    <div class="route-float" id="routeBadge"></div>
    <div class="boot-overlay" id="bootOverlay">MARK XIII // LIVING OS<div class="welcome-name">WELCOME, __OWNER__</div></div>
  </div>

  <div class="subtitle-card">
    <div class="eq-bars" id="eqBars">
      <span></span><span></span><span></span><span></span><span></span>
    </div>
    <div class="subtitle-text" id="subtitleBox">Mark XIII চালু হচ্ছে...</div>
  </div>

  <div class="confirm-bar" id="confirmBar">
    <div class="confirm-text" id="confirmText">অনুমতি?</div>
    <div class="confirm-btns">
      <button class="c-yes" onclick="sendCmd('CONFIRM', 'YES')">ALLOW</button>
      <button class="c-no" onclick="sendCmd('CONFIRM', 'NO')">DENY</button>
    </div>
  </div>

  <div class="telemetry">
    <div class="stat">
      <div class="stat-top"><span class="stat-label">CPU</span></div>
      <div class="stat-val" id="cpuVal">--%</div>
      <div class="meter"><div class="meter-fill" id="cpuBar"></div></div>
    </div>
    <div class="stat">
      <div class="stat-top"><span class="stat-label">RAM</span></div>
      <div class="stat-val" id="ramVal">--%</div>
      <div class="meter"><div class="meter-fill" id="ramBar"></div></div>
    </div>
    <div class="stat">
      <div class="stat-top"><span class="stat-label">__GPU__</span></div>
      <div class="stat-val" id="gpuTemp">--°C</div>
      <div class="meter"><div class="meter-fill" id="gpuBar"></div></div>
    </div>
    <div class="stat">
      <div class="stat-top"><span class="stat-label">VRAM</span></div>
      <div class="stat-val" id="vramVal">-- GB</div>
      <div class="meter"><div class="meter-fill" id="vramBar"></div></div>
    </div>
  </div>

  <div class="action-row">
    <button class="talk-btn" id="talkBtn" onclick="sendCmd('TALK')">🎤 TALK</button>
    <button class="vision-btn" onclick="sendCmd('SCREEN')">👁️ SCREEN</button>
    <button class="stop-btn" onclick="sendCmd('STOP')">■ STOP</button>
  </div>

  <div class="input-row">
    <input class="chat-input" id="chatInput" type="text" placeholder="কমান্ড বা প্রশ্ন লেখো..." />
    <button class="send-btn" onclick="submitText()">SEND</button>
  </div>
</div>

<script>
  const canvas = document.getElementById('hudCanvas'), ctx = canvas.getContext('2d');
  const cx = canvas.width / 2, cy = canvas.height / 2;
  let state = 'idle', liveMic = 0.0, smoothMic = 0.0, angle1 = 0, angle2 = 0, tick = 0;

  // ঘুরন্ত সূক্ষ্ম আলোর কণা (Living Orb Particles)
  const sparks = Array.from({ length: 18 }, (_, i) => ({
    angle: (i / 18) * Math.PI * 2,
    radius: 56 + (i % 4) * 11,
    speed: (i % 2 === 0 ? 1 : -1) * (0.008 + (i % 5) * 0.003),
    size: 1.4 + (i % 3) * 0.7,
    phase: i * 0.9
  }));

  setTimeout(() => {
    const b = document.getElementById('bootOverlay');
    if (b) b.style.opacity = '0';
  }, 2100);

  function sendCmd(cmd, payload = "") { document.title = cmd + "::" + payload + "::" + Date.now(); }
  function submitText() {
    const inp = document.getElementById('chatInput'), val = inp.value.trim();
    if (!val) return; inp.value = ""; sendCmd("TEXT", encodeURIComponent(val));
  }
  document.getElementById('chatInput').addEventListener('keydown', (e) => { if (e.key === 'Enter') submitText(); });

  function attachDrag(el, isMiniOrb) {
    let dragging = false, moved = false, lastX = 0, lastY = 0;
    el.addEventListener('pointerdown', (e) => {
      if (e.target.tagName === 'BUTTON') return;
      dragging = true; moved = false; lastX = e.screenX; lastY = e.screenY; el.setPointerCapture(e.pointerId);
    });
    el.addEventListener('pointermove', (e) => {
      if (!dragging) return;
      const dx = Math.round(e.screenX - lastX), dy = Math.round(e.screenY - lastY);
      if (Math.abs(dx) > 1 || Math.abs(dy) > 1) { moved = true; lastX = e.screenX; lastY = e.screenY; sendCmd("MOVE", dx + "," + dy); }
    });
    el.addEventListener('pointerup', () => { if (dragging && isMiniOrb && !moved) sendCmd("TOGGLE_MINI"); dragging = false; });
  }
  attachDrag(document.getElementById('dragBar'), false);
  attachDrag(document.getElementById('miniOrb'), true);

  function setMiniMode(isMini) { document.body.classList.toggle('minimized', isMini); }
  function setRouteBadge(txt) {
    const el = document.getElementById('routeBadge');
    el.textContent = txt || '';
    el.classList.toggle('show', !!txt);
  }
  function setWakeStatus(st) {
    const btn = document.getElementById('wakeBtn');
    btn.classList.remove('on', 'loading');
    if (st === 'ON') { btn.textContent = 'WAKE'; btn.classList.add('on'); }
    else if (st === 'LOADING') { btn.textContent = 'WAKE..'; btn.classList.add('loading'); }
    else if (st === 'UNAVAILABLE') { btn.textContent = 'NO WAKE'; }
    else { btn.textContent = 'WAKE OFF'; }
  }
  function setChatMode(isOn) {
    const btn = document.getElementById('chatBtn');
    btn.classList.toggle('on', !!isOn);
    btn.textContent = isOn ? 'CHAT' : 'CHAT OFF';
  }
  function setVoiceGender(g) {
    const btn = document.getElementById('voiceBtn');
    if (!btn) return;
    btn.classList.remove('voice-m', 'voice-f');
    if (g === 'female') {
      btn.classList.add('voice-f');
      btn.textContent = '♀ নবনীতা';
    } else {
      btn.classList.add('voice-m');
      btn.textContent = '♂ ভাস্কর';
    }
  }
  function showConfirm(msg) {
    const bar = document.getElementById('confirmBar');
    if (msg) { document.getElementById('confirmText').textContent = msg; bar.classList.add('show'); }
    else bar.classList.remove('show');
  }
  function setState(newState) {
    state = newState;
    document.body.classList.remove('mood-listening', 'mood-thinking', 'mood-speaking');
    if (state === 'listening') document.body.classList.add('mood-listening');
    else if (state === 'thinking') document.body.classList.add('mood-thinking');
    else if (state === 'speaking') document.body.classList.add('mood-speaking');

    const st = document.getElementById('statusText');
    const ms = document.getElementById('miniStatus');
    const tb = document.getElementById('talkBtn');
    tb.classList.remove('listening', 'thinking', 'speaking');

    if (state === 'idle') { st.textContent = 'STANDBY'; ms.textContent = 'STANDBY'; tb.textContent = '🎤 TALK'; }
    else if (state === 'listening') { st.textContent = 'LISTENING'; ms.textContent = 'LISTENING'; tb.classList.add('listening'); tb.textContent = '✅ SEND VOICE'; }
    else if (state === 'thinking') { st.textContent = 'WORKING'; ms.textContent = 'WORKING...'; tb.classList.add('thinking'); tb.textContent = '⏳ WORKING...'; }
    else if (state === 'speaking') { st.textContent = 'SPEAKING'; ms.textContent = 'SPEAKING'; tb.classList.add('speaking'); tb.textContent = '🎤 INTERRUPT'; }
  }
  function setSubtitle(text) {
    const box = document.getElementById('subtitleBox');
    box.style.animation = 'none';
    void box.offsetWidth;
    box.textContent = text;
    box.style.animation = 'fadeInText 0.22s ease';
  }
  function setMicLevel(lvl) { liveMic = lvl; }

  function getMoodPalette() {
    if (state === 'thinking') return { main: '#f59e0b', soft: 'rgba(245,158,11,0.28)', pale: '#fde68a' };
    if (state === 'listening') return { main: '#10b981', soft: 'rgba(16,185,129,0.28)', pale: '#a7f3d0' };
    if (state === 'speaking') return { main: '#38bdf8', soft: 'rgba(56,189,248,0.32)', pale: '#bae6fd' };
    return { main: '#38bdf8', soft: 'rgba(56,189,248,0.18)', pale: '#e0f2fe' };
  }

  function updateEqBars() {
    const bars = document.querySelectorAll('#eqBars span');
    bars.forEach((b, i) => {
      let h = 5;
      if (state === 'listening') h = 6 + smoothMic * 16 + Math.abs(Math.sin(tick * 3 + i * 1.1)) * 6;
      else if (state === 'speaking') h = 6 + Math.abs(Math.sin(tick * 4.2 + i * 0.95)) * 15;
      else if (state === 'thinking') h = 5 + ((Math.sin(tick * 3 - i * 0.6) + 1) * 4.5);
      else h = 4.5 + Math.sin(tick * 0.9 + i * 0.8) * 1.5;
      b.style.height = Math.min(22, Math.max(4, h)).toFixed(1) + 'px';
    });
  }

  function render() {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    tick += 0.045;
    smoothMic += (liveMic - smoothMic) * 0.22;

    const pal = getMoodPalette();
    const speed = state === 'thinking' ? 0.036 : (state === 'speaking' ? 0.022 : (state === 'listening' ? 0.018 : 0.007));
    angle1 += speed;
    angle2 -= speed * 1.35;

    const breathe = Math.sin(tick * 0.85) * 3.5 + (state === 'listening' ? smoothMic * 14 : (state === 'speaking' ? Math.abs(Math.sin(tick * 3.4)) * 6 : 0));

    // ১. নরম অ্যাম্বিয়েন্ট আভা (কোনো সাদা ফেটে যাওয়া বর্ডার ছাড়া)
    const aura = ctx.createRadialGradient(cx, cy, 12, cx, cy, 98);
    aura.addColorStop(0, pal.soft);
    aura.addColorStop(0.58, 'rgba(15, 23, 42, 0.35)');
    aura.addColorStop(1, 'rgba(0, 0, 0, 0)');
    ctx.fillStyle = aura;
    ctx.beginPath(); ctx.arc(cx, cy, 98, 0, Math.PI * 2); ctx.fill();

    // ২. বাইরের সূক্ষ্ম ডটেড রিং
    ctx.save();
    ctx.translate(cx, cy); ctx.rotate(angle1);
    ctx.strokeStyle = pal.main; ctx.globalAlpha = 0.35; ctx.lineWidth = 1.4;
    ctx.setLineDash([12, 10, 3, 10]);
    ctx.beginPath(); ctx.arc(0, 0, 91, 0, Math.PI * 2); ctx.stroke();
    ctx.restore();

    // ৩. মাঝের ঘুরন্ত গ্লাস-আর্ক
    ctx.save();
    ctx.translate(cx, cy); ctx.rotate(angle2);
    ctx.strokeStyle = pal.main; ctx.globalAlpha = 0.72; ctx.lineWidth = 2.4; ctx.lineCap = 'round';
    for (let i = 0; i < 3; i++) {
      ctx.beginPath();
      ctx.arc(0, 0, 74, i * (Math.PI * 2 / 3), i * (Math.PI * 2 / 3) + 1.05);
      ctx.stroke();
    }
    ctx.restore();

    // ৪. জীবন্ত তরঙ্গ (Smooth Liquid Wave Ring)
    ctx.save();
    ctx.beginPath();
    const pts = 72;
    for (let i = 0; i <= pts; i++) {
      const a = (i / pts) * Math.PI * 2;
      let wave = Math.sin(a * 4 + tick * 1.4) * 2.2 + Math.cos(a * 3 - tick) * 1.6;
      if (state === 'listening') wave += Math.sin(a * 7 + tick * 3.5) * (3 + smoothMic * 16);
      else if (state === 'speaking') wave += Math.sin(a * 6 + tick * 4.2) * 5.5 + Math.cos(a * 9 - tick * 3) * 2.5;
      else if (state === 'thinking') wave += Math.sin(a * 5 - tick * 3.8) * 4.5;
      const r = 53 + breathe * 0.45 + wave;
      const x = cx + Math.cos(a) * r, y = cy + Math.sin(a) * r;
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.closePath();
    ctx.strokeStyle = pal.main; ctx.lineWidth = 2.1; ctx.globalAlpha = 0.88;
    ctx.shadowColor = pal.main; ctx.shadowBlur = 12;
    ctx.stroke();
    ctx.restore();

    // ৫. ঘুরন্ত আলোর কণা
    const mult = state === 'thinking' ? 2.6 : (state === 'speaking' ? 1.8 : 1.0);
    sparks.forEach((sp) => {
      sp.angle += sp.speed * mult;
      const rr = sp.radius + Math.sin(tick + sp.phase) * 4;
      const sx = cx + Math.cos(sp.angle) * rr;
      const sy = cy + Math.sin(sp.angle) * rr;
      ctx.save();
      ctx.fillStyle = pal.pale;
      ctx.globalAlpha = 0.35 + (Math.sin(tick * 2 + sp.phase) + 1) * 0.28;
      ctx.beginPath(); ctx.arc(sx, sy, sp.size, 0, Math.PI * 2); ctx.fill();
      ctx.restore();
    });

    // ৬. মাঝের কাঁচের কোর ও স্পষ্ট টাইপোগ্রাফি
    ctx.save();
    const coreGrad = ctx.createRadialGradient(cx - 10, cy - 12, 4, cx, cy, 40);
    coreGrad.addColorStop(0, 'rgba(30, 41, 59, 0.96)');
    coreGrad.addColorStop(1, 'rgba(9, 14, 26, 0.98)');
    ctx.fillStyle = coreGrad;
    ctx.beginPath(); ctx.arc(cx, cy, 38 + breathe * 0.18, 0, Math.PI * 2); ctx.fill();

    ctx.shadowColor = pal.main; ctx.shadowBlur = 14;
    ctx.strokeStyle = pal.main; ctx.lineWidth = 1.9;
    ctx.beginPath(); ctx.arc(cx, cy, 38 + breathe * 0.18, 0, Math.PI * 2); ctx.stroke();

    ctx.shadowBlur = 0;
    ctx.font = '800 12px Orbitron, sans-serif'; ctx.fillStyle = '#f8fafc';
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText('JARVIS', cx, cy - 5);
    ctx.font = '700 7.2px Orbitron, sans-serif'; ctx.fillStyle = pal.main;
    ctx.fillText('__OWNER__', cx, cy + 10);
    ctx.restore();

    updateEqBars();
    requestAnimationFrame(render);
  }
  render();

  function setMeter(id, pct) {
    const el = document.getElementById(id);
    if (!el) return;
    const clamped = Math.max(4, Math.min(100, Number(pct) || 0));
    el.style.width = clamped + '%';
    el.style.background = clamped >= 85 ? '#ef4444' : (clamped >= 68 ? '#f59e0b' : '#38bdf8');
  }

  function updateTelemetry(d) {
    document.getElementById('cpuVal').textContent = d.cpu + '%';
    document.getElementById('ramVal').textContent = d.ram + '%';
    document.getElementById('gpuTemp').textContent = d.gpu_temp;
    document.getElementById('vramVal').textContent = d.vram;
    setMeter('cpuBar', d.cpu);
    setMeter('ramBar', d.ram);
    setMeter('gpuBar', d.gpu_temp_pct);
    setMeter('vramBar', d.vram_pct);
  }
</script>
</body>
</html>
""".replace("__OWNER__", OWNER_NAME).replace("__GPU__", GPU_LABEL)
)


def make_tray_icon():
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(4, 24, 40))
    p.setPen(QPen(QColor(0, 240, 255), 5))
    p.drawEllipse(6, 6, 52, 52)
    p.setBrush(QColor(0, 240, 255))
    p.setPen(Qt.NoPen)
    p.drawEllipse(22, 22, 20, 20)
    p.end()
    return QIcon(pix)


class JarvisHUD(QMainWindow):
    hotkey_talk = Signal()

    def __init__(self):
        super().__init__()
        self.is_mini = False
        self.full_size = (420, 578)
        self.mini_size = (228, 62)
        self.page_ready = False
        self.pending_js = []

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.resize(*self.full_size)

        screen = QApplication.primaryScreen().availableGeometry()
        self.move(screen.width() - self.width() - 18, screen.height() - self.height() - 18)

        self.view = QWebEngineView(self)
        self.view.setAttribute(Qt.WA_TranslucentBackground, True)
        self.view.setStyleSheet("background: transparent;")
        self.view.page().setBackgroundColor(Qt.transparent)
        self.view.loadFinished.connect(self._on_page_loaded)
        self.view.setHtml(HUD_HTML)
        self.view.titleChanged.connect(self.handle_js_cmd)
        self.setCentralWidget(self.view)

        self.engine = JarvisEngine()
        self.engine.state_changed.connect(lambda s: self._run_js(f"setState({json.dumps(s)});"))
        self.engine.subtitle_changed.connect(lambda t: self._run_js(f"setSubtitle({json.dumps(t)});"))
        self.engine.route_badge_changed.connect(lambda b: self._run_js(f"setRouteBadge({json.dumps(b)});"))
        self.engine.wake_status_changed.connect(lambda w: self._run_js(f"setWakeStatus({json.dumps(w)});"))
        self.engine.chat_mode_changed.connect(lambda c: self._run_js(f"setChatMode({json.dumps(bool(c))});"))
        self.engine.voice_changed.connect(lambda v: self._run_js(f"setVoiceGender({json.dumps(v)});"))
        self.engine.mic_level.connect(lambda l: self._run_js(f"setMicLevel({l:.3f});"))
        self.engine.confirm_requested.connect(lambda m: self._run_js(f"showConfirm({json.dumps(m)});"))
        self.engine.hide_hud_req.connect(lambda: self.setWindowOpacity(0.0))
        self.engine.show_hud_req.connect(lambda: self.setWindowOpacity(1.0))

        QShortcut(QKeySequence("Escape"), self, self.engine.stop_all)

        self.hotkey_talk.connect(self.trigger_from_hotkey)
        try:
            import keyboard
            keyboard.add_hotkey(os.environ.get("JARVIS_HOTKEY", "ctrl+alt+space").strip(), lambda: self.hotkey_talk.emit())
        except Exception:
            pass

        self.tray = QSystemTrayIcon(make_tray_icon(), self)
        self.tray.setToolTip("JARVIS - Auntora Mark XIII")
        menu = QMenu()
        menu.addAction("Show / Hide HUD", self.toggle_visibility)
        menu.addAction("Dynamic Pill / Full Mode", self.toggle_mini)
        menu.addAction("Switch Male / Female Voice", self.engine.toggle_voice_gender)
        menu.addAction("Toggle 'Jarvis' Wake Word", self.engine.toggle_wake_word)
        menu.addAction("Toggle Continuous Chat Mode", self.engine.toggle_chat_mode)
        menu.addSeparator()
        menu.addAction("Quit JARVIS", self.quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda r: self.toggle_visibility() if r == QSystemTrayIcon.Trigger else None)
        self.tray.show()

        self.focus_timer = QTimer(self)
        self.focus_timer.timeout.connect(pc_agent.focus_tracker.poll)
        self.focus_timer.start(400)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.push_telemetry)
        self.timer.start(1500)

    def _on_page_loaded(self, ok: bool):
        self.page_ready = True
        init_gender = "female" if "Nabanita" in (self.engine.voice_name or "") else "male"
        self.view.page().runJavaScript(f"setVoiceGender({json.dumps(init_gender)});")
        for js_code in self.pending_js[-25:]:
            self.view.page().runJavaScript(js_code)
        self.pending_js.clear()

    def _run_js(self, js_code: str):
        if self.page_ready:
            self.view.page().runJavaScript(js_code)
        else:
            self.pending_js.append(js_code)

    def showEvent(self, event):
        jarvis_fx.ensure_initialized()
        super().showEvent(event)
        try:
            pc_agent.focus_tracker.set_own_hwnd(int(self.winId()))
        except Exception:
            pass

    def trigger_from_hotkey(self):
        if not self.isVisible():
            self.show()
            self.raise_()
        self.engine.toggle_listen()

    def toggle_visibility(self):
        if self.isVisible():
            self.hide()
        else:
            self.show()
            self.raise_()

    def toggle_mini(self):
        self.is_mini = not self.is_mini
        if self.is_mini:
            self._run_js("setMiniMode(true);")
            self.move(self.x() + (self.full_size[0] - self.mini_size[0]), self.y() + (self.full_size[1] - self.mini_size[1]))
            self.resize(*self.mini_size)
        else:
            self.resize(*self.full_size)
            scr = QApplication.primaryScreen().availableGeometry()
            nx = max(0, min(self.x() - (self.full_size[0] - self.mini_size[0]), scr.width() - self.full_size[0]))
            ny = max(0, min(self.y() - (self.full_size[1] - self.mini_size[1]), scr.height() - self.full_size[1]))
            self.move(nx, ny)
            self._run_js("setMiniMode(false);")

    def handle_js_cmd(self, title):
        parts = title.split("::")
        if len(parts) < 2:
            return
        cmd, payload = parts[0], parts[1]
        if cmd == "CLOSE":
            self.quit_app()
        elif cmd == "TOGGLE_MINI":
            self.toggle_mini()
        elif cmd == "TOGGLE_WAKE":
            self.engine.toggle_wake_word()
        elif cmd == "TOGGLE_CHAT":
            self.engine.toggle_chat_mode()
        elif cmd == "TOGGLE_VOICE":
            self.engine.toggle_voice_gender()
        elif cmd == "MOVE":
            try:
                dx_s, dy_s = payload.split(",")
                self.move(self.x() + int(dx_s), self.y() + int(dy_s))
            except Exception:
                pass
        elif cmd == "TALK":
            self.engine.toggle_listen()
        elif cmd == "SCREEN":
            self.engine.quick_screen_check()
        elif cmd == "STOP":
            self.engine.stop_all()
        elif cmd == "CONFIRM":
            self.engine.respond_confirm(payload == "YES")
        elif cmd == "TEXT":
            self.engine.handle_text_input(urllib.parse.unquote(payload))

    def push_telemetry(self):
        cpu = int(psutil.cpu_percent(interval=None))
        ram = int(psutil.virtual_memory().percent)
        gpu_temp, vram = "--°C", "-- GB"
        gpu_temp_pct, vram_pct = 0, 0
        if pc_agent.HAS_GPU and pc_agent.GPU_HANDLE is not None:
            try:
                import pynvml
                temp = pynvml.nvmlDeviceGetTemperature(pc_agent.GPU_HANDLE, pynvml.NVML_TEMPERATURE_GPU)
                mem = pynvml.nvmlDeviceGetMemoryInfo(pc_agent.GPU_HANDLE)
                gpu_temp = f"{temp}°C"
                gpu_temp_pct = min(100, int(temp))
                vram = f"{mem.used / (1024**3):.1f} GB"
                vram_pct = min(100, int((mem.used / max(1, mem.total)) * 100))
            except Exception:
                pass
        payload = {
            "cpu": cpu,
            "ram": ram,
            "gpu_temp": gpu_temp,
            "gpu_temp_pct": gpu_temp_pct,
            "vram": vram,
            "vram_pct": vram_pct,
        }
        self._run_js(f"updateTelemetry({json.dumps(payload)});")

    def quit_app(self):
        self.engine.shutdown_flag = True
        self.engine.stop_all(show_msg=False)
        self.engine.living_os.shutdown()
        self.engine.voice.shutdown()
        self.engine.brain.shutdown()
        self.tray.hide()
        QApplication.quit()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    hud = JarvisHUD()
    hud.show()
    sys.exit(app.exec())