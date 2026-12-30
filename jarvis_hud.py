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

    def __init__(self):
        super().__init__()
        self.voice_name = os.environ.get("JARVIS_VOICE", "bn-BD-PradeepNeural").strip()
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

        pygame.mixer.init(frequency=24000)
        self.sfx = SFXEngine(sample_rate=24000)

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
                self.subtitle_changed.emit("স্ট্যান্ডবাইয়ে আছি। ডাকতে চাইলে শুধু 'জার্ভিস' বলো।")
            else:
                self.subtitle_changed.emit("কোনো কথা শোনা যায়নি, আবার 'জার্ভিস' বলে বলো।")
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
                self.subtitle_changed.emit("স্ট্যান্ডবাইয়ে আছি। ডাকতে চাইলে শুধু 'জার্ভিস' বলো।")
            else:
                self.subtitle_changed.emit("কথাটা পরিষ্কার বোঝা যায়নি, আরেকবার বলো।")
            return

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

            cleaned_text = strip_leading_wake_word(user_text)

            # ফলো-আপ/চ্যাট মোডে ইউজার বিদায় বা থামতে বললে শান্তভাবে স্ট্যান্ডবাইয়ে যাবে
            if is_goodbye_phrase(cleaned_text):
                self._allow_followup = False
                self.route_badge_changed.emit("STANDBY 💤")
                self.tts_queue.put((sid, "ঠিক আছে, ডাকলেই চলে আসব।"))
                self.tts_queue.put((sid, "__DONE__"))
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

    async def _synthesize_bytes(self, text: str) -> bytes:
        communicate = edge_tts.Communicate(text, self.voice_name)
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
  @import url('https://fonts.googleapis.com/css2?family=Orbitron:wght@500;700;900&family=Hind+Siliguri:wght@400;600&display=swap');
  * { margin: 0; padding: 0; box-sizing: border-box; user-select: none; }
  html, body { width: 100%; height: 100%; background: transparent !important; overflow: hidden; font-family: 'Orbitron', sans-serif; color: #00f0ff; }
  .hud-wrapper { width: 410px; padding: 12px; display: flex; flex-direction: column; align-items: center; gap: 8px; }
  .top-bar { width: 100%; display: flex; justify-content: space-between; align-items: center; padding: 6px 8px; background: rgba(4, 18, 30, 0.82); border: 1px solid rgba(0, 240, 255, 0.45); border-left: 3px solid #00f0ff; border-radius: 6px; backdrop-filter: blur(8px); box-shadow: 0 0 14px rgba(0, 240, 255, 0.18); cursor: grab; }
  .top-bar:active { cursor: grabbing; }
  .drag-left { display: flex; align-items: center; gap: 5px; }
  .grip { color: rgba(0, 240, 255, 0.65); font-size: 11px; letter-spacing: -1px; }
  .owner-tag { font-size: 9.5px; letter-spacing: 1.2px; font-weight: 700; color: #e6fcff; text-shadow: 0 0 8px #00f0ff; }
  .owner-tag span { color: #00f0ff; }
  .wake-pill { font-size: 7px; padding: 2px 5px; border-radius: 3px; border: 1px solid rgba(0, 240, 255, 0.35); color: rgba(0, 240, 255, 0.6); cursor: pointer; margin-right: 4px; background: transparent; font-family: 'Orbitron', sans-serif; transition: 0.2s; }
  .wake-pill.on { border-color: #00ffaa; color: #00ffaa; box-shadow: 0 0 8px rgba(0, 255, 170, 0.35); }
  .wake-pill.loading { border-color: #ffb800; color: #ffb800; }
  .route-badge { font-size: 7px; padding: 2px 4px; border-radius: 3px; border: 1px solid rgba(0, 240, 255, 0.4); color: #8cf6ff; margin-right: 4px; display: none; }
  .route-badge.show { display: inline-block; }
  .status-pill { display: flex; align-items: center; gap: 4px; font-size: 7.5px; letter-spacing: 0.8px; }
  .dot { width: 7px; height: 7px; border-radius: 50%; background: #00f0ff; box-shadow: 0 0 8px #00f0ff; animation: pulse 1.6s infinite; }
  .icon-btn { background: transparent; border: 1px solid rgba(0, 240, 255, 0.4); color: #00f0ff; font-family: 'Orbitron', sans-serif; font-size: 10px; padding: 2px 5px; border-radius: 4px; cursor: pointer; margin-left: 3px; transition: 0.2s; }
  .icon-btn:hover { background: rgba(0, 240, 255, 0.22); color: #fff; }
  .icon-btn.danger:hover { background: rgba(255, 70, 70, 0.35); border-color: #ff4d4d; }
  .core-box { position: relative; width: 214px; height: 214px; display: flex; align-items: center; justify-content: center; cursor: pointer; }
  canvas { position: absolute; top: 0; left: 0; }
  .boot-overlay { position: absolute; background: rgba(2, 12, 22, 0.9); border: 1px solid #00f0ff; padding: 8px 14px; border-radius: 4px; text-align: center; font-size: 10px; letter-spacing: 2px; color: #fff; box-shadow: 0 0 20px rgba(0, 240, 255, 0.55); transition: opacity 0.8s ease; pointer-events: none; }
  .boot-overlay .welcome-name { font-size: 14px; color: #00f0ff; margin-top: 3px; font-weight: 900; }
  .subtitle-card { width: 100%; padding: 8px 12px; background: rgba(4, 18, 30, 0.84); border: 1px solid rgba(0, 240, 255, 0.38); border-radius: 8px; text-align: center; font-family: 'Hind Siliguri', sans-serif; font-size: 13.5px; font-weight: 600; color: #eafcff; min-height: 46px; max-height: 68px; overflow-y: auto; display: flex; align-items: center; justify-content: center; line-height: 1.35; }
  .confirm-bar { display: none; width: 100%; padding: 7px 10px; background: rgba(40, 20, 4, 0.92); border: 1px solid #ffb800; border-radius: 7px; align-items: center; justify-content: space-between; gap: 8px; }
  .confirm-bar.show { display: flex; }
  .confirm-text { font-family: 'Hind Siliguri', sans-serif; font-size: 12.5px; color: #ffe8a3; font-weight: 600; }
  .confirm-btns { display: flex; gap: 5px; }
  .c-yes { background: rgba(0, 255, 140, 0.25); border: 1px solid #00ff8c; color: #fff; font-family: 'Orbitron', sans-serif; font-size: 9px; padding: 4px 9px; border-radius: 4px; cursor: pointer; }
  .c-no { background: rgba(255, 70, 70, 0.28); border: 1px solid #ff4d4d; color: #fff; font-family: 'Orbitron', sans-serif; font-size: 9px; padding: 4px 9px; border-radius: 4px; cursor: pointer; }
  .telemetry { width: 100%; display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; }
  .stat { background: rgba(4, 18, 30, 0.8); border: 1px solid rgba(0, 240, 255, 0.3); border-top: 2px solid rgba(0, 240, 255, 0.85); border-radius: 5px; padding: 5px 4px; text-align: center; }
  .stat-label { font-size: 7.5px; letter-spacing: 1px; color: rgba(0, 240, 255, 0.72); }
  .stat-val { font-size: 11.5px; font-weight: 700; color: #fff; margin-top: 2px; }
  .action-row { width: 100%; display: flex; gap: 6px; }
  .talk-btn { flex: 2; background: rgba(0, 240, 255, 0.16); border: 1px solid #00f0ff; color: #fff; font-family: 'Orbitron', sans-serif; font-size: 9.5px; font-weight: 700; letter-spacing: 1.2px; padding: 8px 0; border-radius: 6px; cursor: pointer; }
  .talk-btn.listening { background: rgba(0, 255, 170, 0.25); border-color: #00ffaa; }
  .vision-btn { flex: 1.1; background: rgba(4, 24, 42, 0.85); border: 1px solid rgba(0, 240, 255, 0.55); color: #8cf6ff; font-family: 'Orbitron', sans-serif; font-size: 9px; padding: 8px 0; border-radius: 6px; cursor: pointer; }
  .stop-btn { flex: 0.9; background: rgba(4, 20, 34, 0.85); border: 1px solid rgba(255, 120, 120, 0.5); color: #ff9e9e; font-family: 'Orbitron', sans-serif; font-size: 9px; padding: 8px 0; border-radius: 6px; cursor: pointer; }
  .input-row { width: 100%; display: flex; gap: 6px; }
  .chat-input { flex: 1; background: rgba(4, 18, 30, 0.88); border: 1px solid rgba(0, 240, 255, 0.4); border-radius: 6px; padding: 7px 10px; color: #fff; font-family: 'Hind Siliguri', sans-serif; font-size: 13px; outline: none; user-select: text; }
  .send-btn { background: rgba(0, 240, 255, 0.2); border: 1px solid #00f0ff; color: #fff; font-family: 'Orbitron', sans-serif; font-size: 10px; padding: 0 12px; border-radius: 6px; cursor: pointer; }
  .mini-orb { display: none; width: 92px; height: 92px; border-radius: 50%; background: radial-gradient(circle, rgba(0,240,255,0.28) 0%, rgba(4,18,30,0.9) 70%); border: 2px solid #00f0ff; box-shadow: 0 0 18px rgba(0, 240, 255, 0.55); align-items: center; justify-content: center; flex-direction: column; cursor: grab; margin: 6px; }
  .mini-orb .m-title { font-size: 10px; font-weight: 900; color: #fff; }
  .mini-orb .m-sub { font-size: 7px; color: #00f0ff; margin-top: 2px; }
  body.minimized .hud-wrapper { display: none; }
  body.minimized .mini-orb { display: flex; }
  @keyframes pulse { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: 0.4; transform: scale(0.8); } }
</style>
</head>
<body>
<div class="mini-orb" id="miniOrb"><div class="m-title">JARVIS</div><div class="m-sub">__OWNER__</div></div>
<div class="hud-wrapper" id="hudWrapper">
  <div class="top-bar" id="dragBar">
    <div class="drag-left"><span class="grip">⋮⋮</span><div class="owner-tag"><span>__OWNER__</span></div></div>
    <div style="display:flex; align-items:center;">
      <button class="wake-pill" id="wakeBtn" onclick="sendCmd('TOGGLE_WAKE')" title="'জার্ভিস' হ্যান্ডস-ফ্রি চালু/বন্ধ">WAKE</button>
      <button class="wake-pill on" id="chatBtn" onclick="sendCmd('TOGGLE_CHAT')" title="কাজের পর অটো ফলো-আপ / গসিপ মোড">CHAT</button>
      <span class="route-badge" id="routeBadge"></span>
      <div class="status-pill"><div class="dot" id="statusDot"></div><span id="statusText">STANDBY</span></div>
      <button class="icon-btn" onclick="sendCmd('TOGGLE_MINI')">—</button>
      <button class="icon-btn danger" onclick="sendCmd('CLOSE')">✕</button>
    </div>
  </div>
  <div class="core-box" onclick="sendCmd('TALK')">
    <canvas id="hudCanvas" width="214" height="214"></canvas>
    <div class="boot-overlay" id="bootOverlay">MARK XIII // LIVING OS<div class="welcome-name">WELCOME, __OWNER__</div></div>
  </div>
  <div class="subtitle-card" id="subtitleBox">Mark XIII চালু হচ্ছে...</div>
  <div class="confirm-bar" id="confirmBar">
    <div class="confirm-text" id="confirmText">অনুমতি?</div>
    <div class="confirm-btns">
      <button class="c-yes" onclick="sendCmd('CONFIRM', 'YES')">ALLOW</button>
      <button class="c-no" onclick="sendCmd('CONFIRM', 'NO')">DENY</button>
    </div>
  </div>
  <div class="telemetry">
    <div class="stat"><div class="stat-label">CPU</div><div class="stat-val" id="cpuVal">--%</div></div>
    <div class="stat"><div class="stat-label">RAM</div><div class="stat-val" id="ramVal">--%</div></div>
    <div class="stat"><div class="stat-label">__GPU__</div><div class="stat-val" id="gpuTemp">--°C</div></div>
    <div class="stat"><div class="stat-label">VRAM</div><div class="stat-val" id="vramVal">-- GB</div></div>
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
  let state = 'idle', liveMic = 0.0, angle1 = 0, angle2 = 0, angleText = 0, tick = 0;
  const orbitalText = "  •  __OWNER__  •  J.A.R.V.I.S  •  MARK XIII  •  __GPU__";
  setTimeout(() => { const b = document.getElementById('bootOverlay'); if (b) b.style.opacity = '0'; }, 2200);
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
  function setRouteBadge(txt) { const el = document.getElementById('routeBadge'); el.textContent = txt || ''; el.classList.toggle('show', !!txt); }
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
  function showConfirm(msg) { const bar = document.getElementById('confirmBar'); if (msg) { document.getElementById('confirmText').textContent = msg; bar.classList.add('show'); } else bar.classList.remove('show'); }
  function setState(newState) {
    state = newState;
    const st = document.getElementById('statusText'), dot = document.getElementById('statusDot'), tb = document.getElementById('talkBtn');
    tb.classList.remove('listening');
    if (state === 'idle') { st.textContent = 'STANDBY'; dot.style.background = '#00f0ff'; tb.textContent = '🎤 TALK'; }
    else if (state === 'listening') { st.textContent = 'LISTENING'; dot.style.background = '#00ffaa'; tb.classList.add('listening'); tb.textContent = '✅ SEND VOICE'; }
    else if (state === 'thinking') { st.textContent = 'WORKING'; dot.style.background = '#ffb800'; tb.textContent = '⏳ WORKING...'; }
    else if (state === 'speaking') { st.textContent = 'SPEAKING'; dot.style.background = '#38d9ff'; tb.textContent = '🎤 INTERRUPT'; }
  }
  function setSubtitle(text) { document.getElementById('subtitleBox').textContent = text; }
  function setMicLevel(lvl) { liveMic = lvl; }
  function getThemeColor() { return state === 'thinking' ? '#ffb800' : (state === 'listening' ? '#00ffaa' : '#00f0ff'); }
  function drawCurvedText(text, radius, startAngle, color) {
    ctx.save(); ctx.font = '700 8px Orbitron, sans-serif'; ctx.fillStyle = color; ctx.globalAlpha = 0.88;
    const step = (Math.PI * 2) / text.length;
    for (let i = 0; i < text.length; i++) {
      const a = startAngle + i * step; ctx.save();
      ctx.translate(cx + Math.cos(a) * radius, cy + Math.sin(a) * radius); ctx.rotate(a + Math.PI / 2);
      ctx.fillText(text[i], 0, 0); ctx.restore();
    }
    ctx.restore();
  }
  function render() {
    ctx.clearRect(0, 0, canvas.width, canvas.height); tick += 0.05;
    const color = getThemeColor(), speed = state === 'thinking' ? 0.045 : (state === 'speaking' ? 0.025 : 0.008);
    angle1 += speed; angle2 -= speed * 1.4; angleText += 0.004;
    const grad = ctx.createRadialGradient(cx, cy, 10, cx, cy, 102);
    grad.addColorStop(0, state === 'thinking' ? 'rgba(255,184,0,0.22)' : 'rgba(0,240,255,0.22)');
    grad.addColorStop(0.7, 'rgba(3,16,28,0.68)'); grad.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = grad; ctx.beginPath(); ctx.arc(cx, cy, 104, 0, Math.PI * 2); ctx.fill();
    ctx.save(); ctx.translate(cx, cy); ctx.rotate(angle1); ctx.strokeStyle = color; ctx.lineWidth = 2;
    ctx.setLineDash([14, 7, 4, 7]); ctx.beginPath(); ctx.arc(0, 0, 98, 0, Math.PI * 2); ctx.stroke(); ctx.restore();
    drawCurvedText(orbitalText, 85, angleText, color);
    ctx.save(); ctx.translate(cx, cy); ctx.rotate(angle2); ctx.strokeStyle = color; ctx.lineWidth = 2.8; ctx.globalAlpha = 0.75;
    for (let i = 0; i < 4; i++) { ctx.beginPath(); ctx.arc(0, 0, 70, i * Math.PI / 2, i * Math.PI / 2 + 0.9); ctx.stroke(); }
    ctx.restore();
    for (let i = 0; i < 40; i++) {
      const a = (i / 40) * Math.PI * 2;
      let amp = state === 'listening' ? (6 + liveMic * 20 + Math.abs(Math.sin(tick * 2.8 + i * 0.7)) * (4 + liveMic * 10))
        : (state === 'speaking' ? (9 + Math.abs(Math.sin(tick * 3.8 + i * 0.9) * Math.cos(tick + i)) * 20)
        : (state === 'thinking' ? (5 + ((Math.sin(tick * 4 - i * 0.4) + 1) * 6)) : (3.5 + Math.sin(tick + i * 0.5) * 2)));
      ctx.strokeStyle = color; ctx.lineWidth = 2.1; ctx.globalAlpha = 0.85;
      ctx.beginPath(); ctx.moveTo(cx + Math.cos(a) * 46, cy + Math.sin(a) * 46);
      ctx.lineTo(cx + Math.cos(a) * (46 + amp), cy + Math.sin(a) * (46 + amp)); ctx.stroke();
    }
    ctx.save(); ctx.shadowColor = color; ctx.shadowBlur = 16; ctx.strokeStyle = '#fff'; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(cx, cy, 34, 0, Math.PI * 2); ctx.stroke();
    ctx.font = '900 12px Orbitron, sans-serif'; ctx.fillStyle = '#fff'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText('JARVIS', cx, cy - 5); ctx.font = '600 7.5px Orbitron, sans-serif'; ctx.fillStyle = color;
    ctx.fillText('__OWNER__', cx, cy + 10); ctx.restore();
    requestAnimationFrame(render);
  }
  render();
  function updateTelemetry(d) {
    document.getElementById('cpuVal').textContent = d.cpu + '%';
    document.getElementById('ramVal').textContent = d.ram + '%';
    document.getElementById('gpuTemp').textContent = d.gpu_temp;
    document.getElementById('vramVal').textContent = d.vram;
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
        self.full_size = (415, 555)
        self.mini_size = (106, 106)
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
        menu.addAction("Mini / Full Mode", self.toggle_mini)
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
        for js_code in self.pending_js[-25:]:
            self.view.page().runJavaScript(js_code)
        self.pending_js.clear()

    def _run_js(self, js_code: str):
        if self.page_ready:
            self.view.page().runJavaScript(js_code)
        else:
            self.pending_js.append(js_code)

    def showEvent(self, event):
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
        if pc_agent.HAS_GPU and pc_agent.GPU_HANDLE is not None:
            try:
                import pynvml
                temp = pynvml.nvmlDeviceGetTemperature(pc_agent.GPU_HANDLE, pynvml.NVML_TEMPERATURE_GPU)
                mem = pynvml.nvmlDeviceGetMemoryInfo(pc_agent.GPU_HANDLE)
                gpu_temp = f"{temp}°C"
                vram = f"{mem.used / (1024**3):.1f} GB"
            except Exception:
                pass
        self._run_js(f"updateTelemetry({json.dumps({'cpu': cpu, 'ram': ram, 'gpu_temp': gpu_temp, 'vram': vram})});")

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