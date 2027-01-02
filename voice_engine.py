import collections
import os
import queue
import re
import threading
import time
import wave
from pathlib import Path

import numpy as np
import sounddevice as sd
import speech_recognition as sr

BANGLISH_INITIAL_PROMPT = (
    "অন্তরা এবং জার্ভিস স্বাভাবিক বাংলা ও ইংরেজি মিশিয়ে কথা বলছে। "
    "Jarvis, Hey Jarvis, জার্ভিস, YouTube, Chrome, Gmail, WhatsApp, VS Code, "
    "Notepad, Media Player, Downloads, Desktop, Documents, PDF, ChatGPT, CDP."
)

WAKE_INITIAL_PROMPT = (
    "Jarvis, Hey Jarvis, জার্ভিস, এই জার্ভিস, ও জার্ভিস, শোনো জার্ভিস, "
    "জার্ভিস ক্রোম খোলো, জার্ভিস কেমন আছো, Jarvis open Chrome."
)

# Whisper ছোট বা নীরব ক্লিপে প্রায়ই যেসব ভুয়া টেক্সট বানায়
WHISPER_HALLUCINATIONS = {
    "thank you", "thank you.", "thanks for watching", "thanks for watching.",
    "thank you for watching", "thank you for watching.", "subscribe", "bye", "you",
    "সাবস্ক্রাইব", "সাবস্ক্রাইব করুন", "সাবস্ক্রাইব করুন।", "ধন্যবাদ।",
    "ভিডিওটি দেখার জন্য ধন্যবাদ", "ভিডিওটি দেখার জন্য ধন্যবাদ।",
    "সাবটাইটেল", "অমরা", "amara.org",
}

WRONG_INDIC_LANGS = {"hi", "ur", "as", "ne", "pa", "mr", "sd", "ps"}
NON_BANGLA_SCRIPT_RE = re.compile(r"[\u0900-\u097F\u0600-\u06FF]")

# বাংলা ও ইংরেজি উচ্চারণে "জার্ভিস / Jarvis" ধরার প্যাটার্ন
_WAKE_PREFIX = r"(?:(?:hey|hi|hello|ok|okay|yo|oye|oi|listen|এই|হেই|হ্যালো|ওই|ও|শোনো|শুনো|শুনছো|ওকে|সেই|আরে)\s+){0,2}"
_WAKE_WORD = (
    r"(?:jarvis|jarvish|jarves|jarvus|jarviss|jervis|garvis|charvis|darvis|"
    r"জার্ভিস|জারভিস|জার্ভিশ|জারভিশ|জার্বিস|জার্বেস|যার্ভিস|যারভিস|চার্ভিস|চারভিস|জাভিস)"
)
WAKE_START_RE = re.compile(
    rf"^\s*{_WAKE_PREFIX}{_WAKE_WORD}(?:[\s,।!?:\-–—]+(.*))?$",
    flags=re.IGNORECASE,
)
WAKE_ANYWHERE_SHORT_RE = re.compile(rf"(?:^|\s){_WAKE_WORD}(?:[\s,।!?:\-–—]|$)", flags=re.IGNORECASE)


def extract_wake_command(text: str) -> tuple[bool, str]:
    """
    বাক্যের শুরুতে (বা ছোট বাক্যে) 'Jarvis / জার্ভিস' আছে কি না চেক করে।
    রিটার্ন: (matched: bool, remaining_command: str)
    - শুধু 'জার্ভিস' বা 'এই জার্ভিস' বললে -> (True, "")
    - 'জার্ভিস ক্রোম খোলো' বললে -> (True, "ক্রোম খোলো")
    """
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return False, ""

    m = WAKE_START_RE.match(clean)
    if m:
        rest = (m.group(1) or "").strip(" ,।!?-:–—")
        if rest.lower() in ("", "জি", "হ্যালো", "hello", "hi", "hey", "শোনো", "শুনছো", "listen", "are you there"):
            return True, ""
        return True, rest

    # ছোট ডাকে (যেমন "এই যে জার্ভিস" বা "শুনছো নাকি জার্ভিস") ওয়েক-ওয়ার্ড শেষে থাকলেও ধরবে
    words = clean.split()
    if len(words) <= 4 and WAKE_ANYWHERE_SHORT_RE.search(clean):
        cleaned_rest = WAKE_ANYWHERE_SHORT_RE.sub(" ", clean).strip(" ,।!?-:–—")
        filler = {"এই", "হেই", "ওই", "হ্যালো", "শোনো", "শুনো", "শুনছো", "যে", "আরে", "hey", "hi", "hello", "ok", "okay"}
        rem_words = [w for w in cleaned_rest.split() if w.lower() not in filler]
        return True, (" ".join(rem_words) if len(rem_words) >= 2 else "")

    return False, ""


def strip_leading_wake_word(text: str) -> str:
    """TALK বাটন চেপে 'জার্ভিস ক্রোম খোলো' বললেও শুরু থেকে 'জার্ভিস' বাদ দিয়ে ক্লিন কমান্ড দেয়।"""
    matched, rest = extract_wake_command(text)
    if matched and rest:
        return rest
    return (text or "").strip()


def _register_windows_cuda_dlls():
    """Windows-এ PyTorch/NVIDIA-এর CUDA DLL পাথ রেজিস্টার করে, যাতে CTranslate2 GPU-তে ঠিকমতো চলে।"""
    if os.name != "nt":
        return
    try:
        import torch

        torch_dir = Path(torch.__file__).resolve().parent
        site_dir = torch_dir.parent
        candidates = [
            torch_dir / "lib",
            site_dir / "nvidia" / "cublas" / "bin",
            site_dir / "nvidia" / "cudnn" / "bin",
            site_dir / "nvidia" / "cuda_runtime" / "bin",
        ]
        cur_path = os.environ.get("PATH", "")
        added = []
        for d in candidates:
            if d.is_dir():
                s = str(d)
                if hasattr(os, "add_dll_directory"):
                    try:
                        os.add_dll_directory(s)
                    except Exception:
                        pass
                if s not in cur_path:
                    added.append(s)
        if added:
            os.environ["PATH"] = ";".join(added) + ";" + cur_path
    except Exception:
        pass


def resample_to_16k(audio: np.ndarray, orig_sr: int) -> np.ndarray:
    if orig_sr == 16000 or len(audio) == 0:
        return audio.astype(np.float32)
    target_len = max(1, int(round(len(audio) * 16000 / orig_sr)))
    x_old = np.linspace(0.0, 1.0, len(audio), endpoint=False)
    x_new = np.linspace(0.0, 1.0, target_len, endpoint=False)
    return np.interp(x_new, x_old, audio).astype(np.float32)


def normalize_audio(audio: np.ndarray) -> np.ndarray:
    if len(audio) == 0:
        return audio
    audio = audio - float(np.mean(audio))
    peak = float(np.max(np.abs(audio)))
    if 0.004 < peak < 0.78:
        gain = min(0.86 / peak, 10.0)
        audio = np.clip(audio * gain, -1.0, 1.0)
    return audio.astype(np.float32)



import unicodedata as _ud


def _is_bengali_gibberish(text: str) -> bool:
    """Catches fake Bengali noise made by Whisper during silence or fan hum."""
    t = _ud.normalize("NFC", (text or "").strip())
    if not t:
        return False
    cleaned = re.sub(r"(?i)\b(?:hey\s+)?jarvis\b", " ", t)
    cleaned = re.sub(r"(?:হেই\s+)?জার্ভিস|জারভিস", " ", cleaned)
    cleaned = re.sub(r"[\s,।.!?'\x22]+", " ", cleaned).strip()
    if not cleaned:
        return False

    # 1. Impossible Bengali vowel combos
    if re.search(r"[\u09BE-\u09CC\u09D7]{2,}", cleaned):
        return True
    if re.search(r"[\u0985-\u0994][\u09BE-\u09CC]", cleaned):
        return True
    if re.search(r"[\u0982\u0983][\u09BE-\u09CC]", cleaned):
        return True

    # 2. Weird letter combos from background noise
    if re.search(r"ক্ভ|র্য়|ল্য়|ংার্|্যার্|ক্না", cleaned):
        return True

    # 3. Too many Bengali joiner marks (্) in one phrase
    bn_chars = re.findall(r"[\u0980-\u09FF]", cleaned)
    if len(bn_chars) >= 8:
        if (cleaned.count("\u09CD") / len(bn_chars)) >= 0.18:
            return True

    # 4. Repeated broken words (e.g. ক্ভিস ক্ভিস)
    words = cleaned.split()
    for i in range(len(words) - 1):
        if len(words[i]) >= 4 and words[i] == words[i + 1] and "\u09CD" in words[i]:
            return True

    return False


def _is_false_wake_noise(local_vars: dict) -> bool:
    for k, v in (local_vars or {}).items():
        if k == "self" or not isinstance(v, str) or not v.strip():
            continue
        inner = v.strip()
        m = re.match(r"^whisper\(['\x22](.*)['\x22]\)$", inner)
        if m:
            inner = m.group(1)
        if _is_bengali_gibberish(inner):
            return True
    return False


def _is_hallucination(text: str, duration_sec: float) -> bool:
    if _is_bengali_gibberish(text):
        return True
    t = re.sub(r"\s+", " ", (text or "").strip()).lower()
    if not t:
        return True
    if t in WHISPER_HALLUCINATIONS and duration_sec < 3.2:
        return True
    if "amara.org" in t or "subtitles by" in t:
        return True
    return False


class VoiceEngine:
    """ডুয়াল হ্যান্ডস-ফ্রি ওয়েক-ওয়ার্ড ('জার্ভিস' + 'Hey Jarvis') + প্রি-রোল অ্যাডাপ্টিভ VAD + হাইব্রিড STT।"""

    def __init__(
        self,
        base_dir: Path,
        on_wake,
        on_wake_status,
        on_mic_level,
        is_busy_cb,
    ):
        self.base_dir = base_dir
        self.on_wake = on_wake  # callable(inline_cmd: str)
        self.on_wake_status = on_wake_status
        self.on_mic_level = on_mic_level
        self.is_busy_cb = is_busy_cb

        self.stt_lang = os.environ.get("STT_LANG", "bn-BD").strip()
        self.stt_engine = os.environ.get("STT_ENGINE", "hybrid").strip().lower()
        self.whisper_model_name = os.environ.get("WHISPER_MODEL", "medium").strip()
        self.whisper_lang = os.environ.get("WHISPER_LANG", "auto").strip().lower()
        self.wake_whisper_enabled = os.environ.get("WAKE_WHISPER", "1").strip() != "0"

        try:
            self.base_threshold = float(os.environ.get("MIC_THRESHOLD", "0.012"))
        except ValueError:
            self.base_threshold = 0.012
        try:
            # বাংলা উচ্চারণে Hey Jarvis আরও সহজে ধরার জন্য ডিফল্ট 0.38
            self.wake_threshold = float(os.environ.get("WAKE_THRESHOLD", "0.38"))
        except ValueError:
            self.wake_threshold = 0.38
        try:
            self.followup_timeout = float(os.environ.get("FOLLOWUP_WINDOW_SEC", "8.0"))
        except ValueError:
            self.followup_timeout = 8.0

        self.recognizer = sr.Recognizer()
        self.whisper_model = None
        self.whisper_device = "none"
        self.whisper_lock = threading.Lock()
        self.mic_lock = threading.Lock()

        self.shutdown_flag = False
        self.wake_enabled = os.environ.get("WAKE_WORD_ENABLED", "1").strip() != "0"
        self.wake_available = False
        self.wake_model = None
        self.yield_mic_event = threading.Event()
        self._last_wake_time = 0.0
        self._wake_loop_started = False
        self._wake_check_queue: queue.Queue = queue.Queue(maxsize=1)

        # ব্যাকগ্রাউন্ডে ওয়েক-ওয়ার্ড ও Faster-Whisper লোড
        threading.Thread(target=self._wake_whisper_worker, daemon=True, name="JARVIS-WakeWhisper").start()
        threading.Thread(target=self._init_wake_engine, daemon=True, name="JARVIS-WakeInit").start()
        if self.stt_engine in ("whisper", "hybrid") or self.wake_whisper_enabled:
            threading.Thread(target=self._init_whisper_lazy, daemon=True, name="JARVIS-WhisperInit").start()

    @property
    def active_stt_label(self) -> str:
        if self.whisper_model is not None and self.stt_engine in ("whisper", "hybrid"):
            return f"whisper-{self.whisper_device}"
        if self.stt_engine == "hybrid":
            return "hybrid(warming->google)"
        return self.stt_engine

    def get_native_samplerate(self) -> int:
        try:
            dev = sd.query_devices(kind="input")
            sr_val = int(dev.get("default_samplerate", 16000) or 16000)
            return sr_val if 8000 <= sr_val <= 96000 else 16000
        except Exception:
            return 16000

    # ---- ১. ডুয়াল ওয়েক-ওয়ার্ড ইঞ্জিন ("জার্ভিস" + "Hey Jarvis") ----
    def _init_wake_engine(self):
        if not self.wake_enabled:
            self.on_wake_status("OFF")
            return

        self.on_wake_status("LOADING")
        try:
            import openwakeword
            from openwakeword.model import Model
            import openwakeword.utils

            try:
                openwakeword.utils.download_models(["hey_jarvis"])
            except Exception as dl_err:
                print("[WAKE] Model download check:", dl_err)

            try:
                self.wake_model = Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")
            except Exception:
                self.wake_model = Model(inference_framework="onnx")
            print("[JARVIS WAKE] OpenWakeWord ('Hey Jarvis') loaded.")
        except ImportError:
            self.wake_model = None
            print("[JARVIS WAKE] openwakeword পাওয়া যায়নি; শুধু Whisper 'জার্ভিস' ওয়েক-ওয়ার্ড চলবে।")
        except Exception as e:
            self.wake_model = None
            print("[JARVIS WAKE] OpenWakeWord init warning:", e)

        if self.wake_model is not None or self.wake_whisper_enabled:
            self.wake_available = True
            self.on_wake_status("ON")
            print("[JARVIS WAKE] Dual Hands-free ('Jarvis' / 'জার্ভিস' + 'Hey Jarvis') ONLINE.")
            self._start_wake_loop_once()
        else:
            self.wake_available = False
            self.wake_enabled = False
            self.on_wake_status("UNAVAILABLE")

    def _start_wake_loop_once(self):
        if self._wake_loop_started:
            return
        self._wake_loop_started = True
        threading.Thread(target=self._wake_monitor_loop, daemon=True, name="JARVIS-WakeLoop").start()

    def set_wake_enabled(self, enabled: bool):
        if enabled and not self.wake_available:
            self.wake_enabled = True
            threading.Thread(target=self._init_wake_engine, daemon=True).start()
            return
        self.wake_enabled = enabled
        if not enabled:
            self.yield_mic_event.set()
            self.on_wake_status("OFF")
        else:
            self.yield_mic_event.clear()
            self.on_wake_status("ON")
            self._start_wake_loop_once()

    def toggle_wake(self) -> bool:
        self.set_wake_enabled(not self.wake_enabled)
        return self.wake_enabled

    def request_mic_yield(self):
        """বাটন বা হটকি চাপলে ওয়েক-ওয়ার্ড লুপকে সাথে সাথে মাইক ছেড়ে দিতে বলে।"""
        self.yield_mic_event.set()

    def release_mic_yield(self):
        self.yield_mic_event.clear()

    def _fire_wake(self, inline_cmd: str = "", source: str = "wake"):
        if _is_false_wake_noise(locals()):
            print('[JARVIS WAKE BLOCKED] Ignored background noise hallucination.')
            return
        now = time.time()
        if self.shutdown_flag or not self.wake_enabled or self.is_busy_cb():
            return
        if (now - self._last_wake_time) < 2.0:
            return
        self._last_wake_time = now
        if self.wake_model is not None:
            try:
                self.wake_model.reset()
            except Exception:
                pass
        print(f"[JARVIS WAKE TRIGGERED] src={source} | inline='{inline_cmd}'")
        self.on_wake(inline_cmd)

    def _enqueue_wake_snippet(self, audio_16k: np.ndarray):
        try:
            while not self._wake_check_queue.empty():
                self._wake_check_queue.get_nowait()
        except queue.Empty:
            pass
        try:
            self._wake_check_queue.put_nowait(audio_16k)
        except queue.Full:
            pass

    def _fallback_whisper_to_cpu(self, reason: str = ""):
        if getattr(self, "_cpu_fallback_done", False):
            return
        self._cpu_fallback_done = True
        print(f"[JARVIS STT] GPU memory tight ({reason[:70]}). Switching Whisper safely to CPU...")
        try:
            with self.whisper_lock:
                self.whisper_model = None
            import gc
            gc.collect()
            try:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass
            from faster_whisper import WhisperModel
            model = WhisperModel("small", device="cpu", compute_type="int8")
            with self.whisper_lock:
                self.whisper_model = model
                self.whisper_device = "cpu:int8"
            print("[JARVIS STT] Whisper switched to CPU (small, int8). Zero GPU crash!")
        except Exception as e:
            self.wake_whisper_enabled = False
            print(f"[JARVIS STT] Wake-Whisper paused safely (OpenWakeWord + Google STT still ON): {e}")

    def _wake_whisper_worker(self):
        """ব্যাকগ্রাউন্ডে আসল কণ্ঠে 'জার্ভিস / Jarvis' আছে কি না চেক করে (নীরবতা ও GPU সেফটিসহ)।"""
        while not self.shutdown_flag:
            try:
                audio_16k = self._wake_check_queue.get(timeout=0.35)
            except queue.Empty:
                continue

            if (
                self.shutdown_flag
                or not self.wake_enabled
                or not self.wake_whisper_enabled
                or self.yield_mic_event.is_set()
                or self.is_busy_cb()
                or self.whisper_model is None
                or (time.time() - self._last_wake_time) < 2.5
            ):
                continue

            try:
                # ১. নীরবতা বা ফ্যানের হালকা শব্দকে বড় করার আগেই আটকে দেওয়া
                raw_rms = float(np.sqrt(np.mean(audio_16k ** 2)))
                if raw_rms < max(0.015, self.base_threshold * 1.45):
                    continue

                norm_a = normalize_audio(audio_16k)
                dur = len(norm_a) / 16000.0
                if dur < 0.35 or dur > 5.0:
                    continue

                # ২. VAD চালু রাখা + initial_prompt বাদ দেওয়া যাতে Whisper নীরবতায় "Jarvis," কল্পনা না করে
                with self.whisper_lock:
                    if self.whisper_model is None:
                        continue
                    segments, _ = self.whisper_model.transcribe(
                        norm_a,
                        beam_size=1,
                        best_of=1,
                        vad_filter=True,
                        vad_parameters={"min_silence_duration_ms": 280, "threshold": 0.62},
                        condition_on_previous_text=False,
                        no_speech_threshold=0.55,
                    )
                    seg_list = [
                        s for s in segments
                        if s.text and s.text.strip()
                        and getattr(s, "no_speech_prob", 0.0) < 0.50
                        and getattr(s, "avg_logprob", 0.0) > -0.95
                    ]
                    txt = " ".join(s.text.strip() for s in seg_list).strip()

                if not txt or _is_hallucination(txt, dur):
                    continue

                matched, inline_cmd = extract_wake_command(txt)
                if matched:
                    self._fire_wake(inline_cmd=inline_cmd, source=f"whisper('{txt}')")
            except Exception as e:
                err_s = str(e)
                print(f"[WAKE WHISPER ERR] {err_s[:110]}")
                low_e = err_s.lower()
                if any(k in low_e for k in ("cuda", "out of memory", "invalid device", "cublas", "cudnn")):
                    self._fallback_whisper_to_cpu(err_s)
                    time.sleep(0.5)
                else:
                    time.sleep(0.25)

    def _wake_monitor_loop(self):
        frame_len = 1280  # openWakeWord-এর জন্য 16kHz-এ 80ms ফ্রেম
        while not self.shutdown_flag:
            if not self.wake_enabled or self.yield_mic_event.is_set() or self.is_busy_cb():
                time.sleep(0.08)
                continue

            oww_triggered = False
            native_sr = self.get_native_samplerate()
            block_size = max(512, int(round(native_sr * 0.08)))
            pcm_buf = np.zeros(0, dtype=np.int16)

            # লোকাল "জার্ভিস" স্নিপেট কালেক্টরের ভ্যারিয়েবল
            ambient_rms = max(0.004, self.base_threshold * 0.65)
            pre_roll: collections.deque[np.ndarray] = collections.deque(maxlen=4)
            speech_chunks: list[np.ndarray] = []
            in_speech = False
            speech_frames = 0
            silence_frames = 0
            overflow_wait_silence = False

            with self.mic_lock:
                if self.shutdown_flag or not self.wake_enabled or self.yield_mic_event.is_set() or self.is_busy_cb():
                    continue
                try:
                    try:
                        stream = sd.InputStream(
                            samplerate=native_sr,
                            channels=1,
                            dtype="float32",
                            blocksize=block_size,
                        )
                    except Exception:
                        native_sr = 16000
                        block_size = 1280
                        stream = sd.InputStream(
                            samplerate=16000,
                            channels=1,
                            dtype="float32",
                            blocksize=1280,
                        )

                    with stream:
                        while (
                            not self.shutdown_flag
                            and self.wake_enabled
                            and not self.yield_mic_event.is_set()
                            and not self.is_busy_cb()
                        ):
                            indata, _ = stream.read(block_size)
                            mono = indata[:, 0]
                            a16 = resample_to_16k(mono, native_sr)
                            rms = float(np.sqrt(np.mean(a16 ** 2)))

                            # লেয়ার ১: OpenWakeWord ('Hey Jarvis')
                            if self.wake_model is not None:
                                pcm16 = (np.clip(a16, -1.0, 1.0) * 32767.0).astype(np.int16)
                                pcm_buf = np.concatenate([pcm_buf, pcm16])
                                while len(pcm_buf) >= frame_len:
                                    chunk = pcm_buf[:frame_len]
                                    pcm_buf = pcm_buf[frame_len:]
                                    preds = self.wake_model.predict(chunk)
                                    score = 0.0
                                    for k, v in preds.items():
                                        if "jarvis" in k.lower():
                                            score = max(score, float(v))
                                    if score >= self.wake_threshold and (time.time() - self._last_wake_time) > 2.0:
                                        oww_triggered = True
                                        break
                                if oww_triggered:
                                    break

                            # লেয়ার ২: Whisper স্নিপেট ('জার্ভিস' / 'Jarvis' এবং একটানা কমান্ড)
                            if self.wake_whisper_enabled and self.whisper_model is not None:
                                speech_thresh = min(max(self.base_threshold * 1.15, ambient_rms * 2.35), 0.055)
                                if overflow_wait_silence:
                                    if rms <= speech_thresh * 0.9:
                                        silence_frames += 1
                                        if silence_frames >= 5:
                                            overflow_wait_silence = False
                                            silence_frames = 0
                                    else:
                                        silence_frames = 0
                                    continue

                                if rms > speech_thresh:
                                    if not in_speech:
                                        in_speech = True
                                        speech_chunks = list(pre_roll)
                                        speech_frames = 0
                                    speech_chunks.append(a16)
                                    speech_frames += 1
                                    silence_frames = 0

                                    # ৫ সেকেন্ডের বেশি একটানা শব্দ (যেমন গান/মুভি) হলে উপেক্ষা করো
                                    if len(speech_chunks) > 64:
                                        in_speech = False
                                        speech_chunks = []
                                        overflow_wait_silence = True
                                elif in_speech:
                                    speech_chunks.append(a16)
                                    silence_frames += 1
                                    # ~০.৫৬ সেকেন্ড নীরবতা হলেই Whisper ওয়েক চেকারের কাছে পাঠাও
                                    if silence_frames >= 7:
                                        if speech_frames >= 3:
                                            clip = np.concatenate(speech_chunks)
                                            self._enqueue_wake_snippet(clip)
                                        in_speech = False
                                        speech_chunks = []
                                        speech_frames = 0
                                        silence_frames = 0
                                else:
                                    pre_roll.append(a16)
                                    ambient_rms = min(max(0.93 * ambient_rms + 0.07 * rms, 0.003), 0.028)
                except Exception as e:
                    print("[WAKE STREAM]", e)
                    time.sleep(0.5)

            if oww_triggered and not self.shutdown_flag:
                self._fire_wake(inline_cmd="", source="openWakeWord")
                time.sleep(0.30)

    # ---- ২. প্রি-রোল ও অ্যাডাপ্টিভ থিংকিং-পজ VAD রেকর্ডিং ----
    def record_utterance(
        self,
        is_current_cb,
        finish_ev: threading.Event,
        abort_ev: threading.Event,
        follow_up: bool = False,
        sfx_tail_delay: float = 0.22,
        long_mode: bool = False,
    ) -> tuple[np.ndarray | None, int, bool]:
        self.request_mic_yield()
        native_sr = self.get_native_samplerate()
        speech_chunks: list[np.ndarray] = []
        heard_speech = False
        last_speech_chunk_idx = 0

        try:
            if sfx_tail_delay > 0:
                end_wait = time.time() + sfx_tail_delay
                while time.time() < end_wait:
                    if abort_ev.is_set() or not is_current_cb():
                        return None, native_sr, False
                    time.sleep(0.02)

            with self.mic_lock:
                if not is_current_cb():
                    return None, native_sr, False

                block_size = max(256, int(round(native_sr * 0.03)))
                pre_roll_maxlen = max(8, int(round(0.45 / 0.03)))
                pre_roll: collections.deque[np.ndarray] = collections.deque(maxlen=pre_roll_maxlen)

                noise_samples: list[float] = []
                dynamic_thresh = self.base_threshold
                silence_start = None
                active_speech_sec = 0.0
                stream_open_time = time.time()
                last_emit = 0.0

                no_speech_timeout = self.followup_timeout if follow_up else 12.0
                max_duration = 180.0 if long_mode else (45.0 if follow_up else 150.0)

                def callback(indata, frames, time_info, status):
                    nonlocal heard_speech, silence_start, last_emit, dynamic_thresh
                    nonlocal active_speech_sec, last_speech_chunk_idx

                    now = time.time()
                    elapsed = now - stream_open_time
                    if elapsed < 0.06 or abort_ev.is_set() or finish_ev.is_set():
                        return

                    mono = indata[:, 0].copy()
                    chunk_sec = len(mono) / max(1.0, float(native_sr))
                    rms = float(np.sqrt(np.mean(mono ** 2)))

                    if elapsed < 0.28 and not heard_speech:
                        noise_samples.append(rms)
                        if len(noise_samples) >= 4:
                            ambient = float(np.median(noise_samples))
                            dynamic_thresh = min(max(self.base_threshold, ambient * 2.15), 0.048)

                    if now - last_emit > 0.06:
                        self.on_mic_level(min(rms * 16.0, 1.0))
                        last_emit = now

                    if rms > dynamic_thresh:
                        if not heard_speech:
                            heard_speech = True
                            speech_chunks.extend(pre_roll)
                            pre_roll.clear()
                        speech_chunks.append(mono)
                        last_speech_chunk_idx = len(speech_chunks)
                        active_speech_sec += chunk_sec
                        silence_start = None
                    elif heard_speech:
                        speech_chunks.append(mono)
                        if silence_start is None:
                            silence_start = now

                        # কথা যত লম্বা হবে, ভাবার জন্য বিরতিও তত বেশি মেনে নেবে
                        if long_mode:
                            silence_limit = 7.5
                        elif follow_up:
                            if active_speech_sec < 3.0:
                                silence_limit = 1.85
                            elif active_speech_sec < 10.0:
                                silence_limit = 3.2
                            else:
                                silence_limit = 4.6
                        else:
                            if active_speech_sec < 2.6:
                                silence_limit = 2.0
                            elif active_speech_sec < 9.0:
                                silence_limit = 3.6
                            elif active_speech_sec < 22.0:
                                silence_limit = 4.8
                            else:
                                silence_limit = 6.0

                        if (now - silence_start) > silence_limit:
                            finish_ev.set()
                    else:
                        pre_roll.append(mono)

                try:
                    stream = sd.InputStream(
                        samplerate=native_sr,
                        channels=1,
                        dtype="float32",
                        blocksize=block_size,
                        callback=callback,
                    )
                except Exception:
                    native_sr = 16000
                    block_size = 480
                    stream = sd.InputStream(
                        samplerate=16000,
                        channels=1,
                        dtype="float32",
                        blocksize=block_size,
                        callback=callback,
                    )

                with stream:
                    stream_open_time = time.time()
                    while not finish_ev.is_set() and not abort_ev.is_set():
                        if not is_current_cb():
                            break
                        elapsed = time.time() - stream_open_time
                        if not heard_speech and elapsed > no_speech_timeout:
                            break
                        if elapsed > max_duration:
                            break
                        time.sleep(0.03)
        finally:
            self.on_mic_level(0.0)
            self.release_mic_yield()

        if not speech_chunks or not heard_speech:
            return None, native_sr, False

        tail_chunks = max(6, int(round(0.30 / 0.03)))
        trimmed = speech_chunks[: min(len(speech_chunks), last_speech_chunk_idx + tail_chunks)]
        raw_audio = np.concatenate(trimmed)
        return raw_audio, native_sr, True

    # ---- ৩. RTX GPU VRAM-সেফ Faster-Whisper + Google হাইব্রিড STT ----
    def _init_whisper_lazy(self):
        _register_windows_cuda_dlls()
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            print("[JARVIS STT] faster-whisper ইনস্টল নেই; আপাতত Google STT চলছে।")
            return

        for compute in ("int8_float16", "float16"):
            try:
                t0 = time.time()
                model = WhisperModel(self.whisper_model_name, device="cuda", compute_type=compute)
                with self.whisper_lock:
                    self.whisper_model = model
                    self.whisper_device = f"cuda:{compute}"
                print(
                    f"[JARVIS STT] Faster-Whisper ({self.whisper_model_name}, {compute}) "
                    f"ONLINE on RTX GPU in {time.time() - t0:.1f}s ⚡"
                )
                return
            except Exception as e:
                print(f"[JARVIS STT] CUDA ({compute}) load skipped: {str(e)[:120]}")

        try:
            model = WhisperModel("small", device="cpu", compute_type="int8")
            with self.whisper_lock:
                self.whisper_model = model
                self.whisper_device = "cpu:int8"
            print("[JARVIS STT] Faster-Whisper (small, CPU int8) loaded as fallback.")
        except Exception as e:
            print(f"[JARVIS STT] Whisper load failed, staying on Google STT: {e}")

    def _run_whisper_once(self, audio_16k: np.ndarray, force_lang: str | None = None) -> tuple[str, str]:
        kwargs = {
            "beam_size": 3,
            "best_of": 2,
            "vad_filter": True,
            "vad_parameters": {"min_silence_duration_ms": 420, "speech_pad_ms": 200},
            "condition_on_previous_text": False,
            "no_speech_threshold": 0.65,
            "log_prob_threshold": -1.1,
            "initial_prompt": BANGLISH_INITIAL_PROMPT,
        }
        if force_lang:
            kwargs["language"] = force_lang

        with self.whisper_lock:
            segments, info = self.whisper_model.transcribe(audio_16k, **kwargs)
            txt = " ".join(seg.text.strip() for seg in segments if seg.text and seg.text.strip()).strip()
            lang = getattr(info, "language", "") or ""
        return txt, lang

    def _transcribe_google(self, raw_bytes: bytes) -> str:
        audio_data = sr.AudioData(raw_bytes, 16000, 2)
        try:
            return self.recognizer.recognize_google(audio_data, language=self.stt_lang).strip()
        except sr.UnknownValueError:
            if self.stt_lang.lower() != "en-us":
                try:
                    return self.recognizer.recognize_google(audio_data, language="en-US").strip()
                except sr.UnknownValueError:
                    return ""
            return ""
        except sr.RequestError as e:
            raise RuntimeError(f"ভয়েস সার্ভার পাওয়া যাচ্ছে না: {e}")

    def transcribe(self, raw_audio: np.ndarray, native_sr: int) -> str:
        audio_16k = normalize_audio(resample_to_16k(raw_audio, native_sr))
        duration_sec = len(audio_16k) / 16000.0
        pcm16 = (np.clip(audio_16k, -1.0, 1.0) * 32767.0).astype(np.int16)
        raw_bytes = pcm16.tobytes()

        try:
            with wave.open(str(self.base_dir / "last_mic_test.wav"), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(raw_bytes)
        except Exception:
            pass

        if self.stt_engine in ("whisper", "hybrid") and self.whisper_model is not None:
            try:
                t0 = time.time()
                forced = None if self.whisper_lang in ("", "auto") else self.whisper_lang
                txt, det_lang = self._run_whisper_once(audio_16k, force_lang=forced)

                if forced is None and (
                    det_lang in WRONG_INDIC_LANGS or bool(NON_BANGLA_SCRIPT_RE.search(txt))
                ):
                    txt_bn, _ = self._run_whisper_once(audio_16k, force_lang="bn")
                    if txt_bn:
                        txt = txt_bn
                        det_lang = "bn(redecode)"

                ms = int((time.time() - t0) * 1000)
                if txt and not _is_hallucination(txt, duration_sec):
                    print(f"[JARVIS STT WHISPER] {ms}ms | lang={det_lang} | dur={duration_sec:.1f}s | '{txt}'")
                    return txt
                print(f"[JARVIS STT WHISPER] Ignored empty/hallucination ({ms}ms): '{txt}'")
            except Exception as e:
                print(f"[JARVIS WHISPER ERR] {e}")

        txt = self._transcribe_google(raw_bytes)
        if txt:
            print(f"[JARVIS STT GOOGLE] dur={duration_sec:.1f}s | '{txt}'")
        return txt

    def shutdown(self):
        self.shutdown_flag = True
        self.wake_enabled = False
        self.yield_mic_event.set()