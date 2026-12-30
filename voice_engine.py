import collections
import os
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
    "YouTube, Chrome, Gmail, WhatsApp, VS Code, Notepad, Media Player, "
    "Downloads, Desktop, Documents, PDF, ChatGPT, CDP, git status, Hey Jarvis."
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


def _is_hallucination(text: str, duration_sec: float) -> bool:
    t = re.sub(r"\s+", " ", (text or "").strip()).lower()
    if not t:
        return True
    if t in WHISPER_HALLUCINATIONS and duration_sec < 3.2:
        return True
    if "amara.org" in t or "subtitles by" in t:
        return True
    return False


class VoiceEngine:
    """হ্যান্ডস-ফ্রি ওয়েক-ওয়ার্ড + প্রি-রোল অ্যাডাপ্টিভ VAD + RTX 4070 হাইব্রিড STT ইঞ্জিন।"""

    def __init__(
        self,
        base_dir: Path,
        on_wake,
        on_wake_status,
        on_mic_level,
        is_busy_cb,
    ):
        self.base_dir = base_dir
        self.on_wake = on_wake
        self.on_wake_status = on_wake_status
        self.on_mic_level = on_mic_level
        self.is_busy_cb = is_busy_cb

        self.stt_lang = os.environ.get("STT_LANG", "bn-BD").strip()
        # hybrid = RTX 4070 Faster-Whisper (প্রধান) + Google STT (স্বয়ংক্রিয় ব্যাকআপ)
        self.stt_engine = os.environ.get("STT_ENGINE", "hybrid").strip().lower()
        self.whisper_model_name = os.environ.get("WHISPER_MODEL", "large-v3-turbo").strip()
        self.whisper_lang = os.environ.get("WHISPER_LANG", "auto").strip().lower()
        try:
            self.base_threshold = float(os.environ.get("MIC_THRESHOLD", "0.012"))
        except ValueError:
            self.base_threshold = 0.012
        try:
            self.wake_threshold = float(os.environ.get("WAKE_THRESHOLD", "0.52"))
        except ValueError:
            self.wake_threshold = 0.52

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

        # ব্যাকগ্রাউন্ডে ওয়েক-ওয়ার্ড ও RTX Faster-Whisper লোড (HUD চালু হতে দেরি হবে না)
        threading.Thread(target=self._init_wake_engine, daemon=True).start()
        if self.stt_engine in ("whisper", "hybrid"):
            threading.Thread(target=self._init_whisper_lazy, daemon=True).start()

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

    # ---- ১. হ্যান্ডস-ফ্রি "Hey Jarvis" ওয়েক-ওয়ার্ড ইঞ্জিন ----
    def _init_wake_engine(self):
        if not self.wake_enabled:
            self.on_wake_status("OFF")
            return
        try:
            import openwakeword
            from openwakeword.model import Model
            import openwakeword.utils

            self.on_wake_status("LOADING")
            try:
                openwakeword.utils.download_models(["hey_jarvis"])
            except Exception as dl_err:
                print("[WAKE] Model download check:", dl_err)

            try:
                self.wake_model = Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")
            except Exception:
                self.wake_model = Model(inference_framework="onnx")

            self.wake_available = True
            self.on_wake_status("ON")
            print("[JARVIS WAKE] Hands-free 'Hey Jarvis' engine ONLINE.")
            self._wake_monitor_loop()
        except ImportError:
            self.wake_available = False
            self.wake_enabled = False
            self.on_wake_status("UNAVAILABLE")
            print("[JARVIS WAKE] openwakeword ইনস্টল নেই। 'pip install openwakeword onnxruntime' চালাও।")
        except Exception as e:
            self.wake_available = False
            self.wake_enabled = False
            self.on_wake_status("OFF")
            print("[JARVIS WAKE] Init error:", e)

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

    def toggle_wake(self) -> bool:
        self.set_wake_enabled(not self.wake_enabled)
        return self.wake_enabled

    def request_mic_yield(self):
        """বাটন বা হটকি চাপলে ওয়েক-ওয়ার্ড লুপকে সাথে সাথে মাইক ছেড়ে দিতে বলে।"""
        self.yield_mic_event.set()

    def release_mic_yield(self):
        self.yield_mic_event.clear()

    def _wake_monitor_loop(self):
        frame_len = 1280  # openWakeWord-এর জন্য 16kHz-এ 80ms ফ্রেম
        while not self.shutdown_flag:
            if not self.wake_enabled or self.yield_mic_event.is_set() or self.is_busy_cb():
                time.sleep(0.08)
                continue

            triggered = False
            native_sr = self.get_native_samplerate()
            block_size = max(512, int(round(native_sr * 0.08)))
            pcm_buf = np.zeros(0, dtype=np.int16)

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
                                if score >= self.wake_threshold and (time.time() - self._last_wake_time) > 1.8:
                                    self._last_wake_time = time.time()
                                    self.wake_model.reset()
                                    triggered = True
                                    break
                            if triggered:
                                break
                except Exception as e:
                    print("[WAKE STREAM]", e)
                    time.sleep(0.5)

            if triggered and not self.shutdown_flag:
                self.on_wake()
                time.sleep(0.35)

    # ---- ২. প্রি-রোল ও অ্যাডাপ্টিভ থিংকিং-পজ VAD রেকর্ডিং ----
    def record_utterance(
        self,
        is_current_cb,
        finish_ev: threading.Event,
        abort_ev: threading.Event,
        follow_up: bool = False,
        sfx_tail_delay: float = 0.22,
    ) -> tuple[np.ndarray | None, int, bool]:
        """
        রিটার্ন: (trimmed_audio_or_None, sample_rate, heard_any_speech)
        - Wake/Followup চাইম শেষ হওয়ার পর নয়েজ ফ্লোর মাপে (ইকো গার্ড)
        - কথা শুরুর আগের ০.৪৫ সেকেন্ড প্রি-রোল ধরে রাখে (প্রথম অক্ষর কাটে না)
        - ভাবতে গিয়ে মাঝপথে থামলে ১.৭৫ সেকেন্ড পর্যন্ত অপেক্ষা করে
        - শুরুর ও শেষের বাড়তি নীরবতা ছেঁটে ক্লিন অডিও STT-তে পাঠায়
        """
        self.request_mic_yield()
        native_sr = self.get_native_samplerate()
        speech_chunks: list[np.ndarray] = []
        heard_speech = False
        last_speech_chunk_idx = 0

        try:
            # Wake বা Follow-up সাউন্ড এফেক্টের রেশ শেষ হওয়া পর্যন্ত সূক্ষ্ম বিরতি
            if sfx_tail_delay > 0:
                end_wait = time.time() + sfx_tail_delay
                while time.time() < end_wait:
                    if abort_ev.is_set() or not is_current_cb():
                        return None, native_sr, False
                    time.sleep(0.02)

            with self.mic_lock:
                if not is_current_cb():
                    return None, native_sr, False

                block_size = max(256, int(round(native_sr * 0.03)))  # ~30ms ফ্রেম
                pre_roll_maxlen = max(8, int(round(0.45 / 0.03)))    # কথা শুরুর আগে ০.৪৫ সেকেন্ড প্রি-রোল
                pre_roll: collections.deque[np.ndarray] = collections.deque(maxlen=pre_roll_maxlen)

                noise_samples: list[float] = []
                dynamic_thresh = self.base_threshold
                silence_start = None
                active_speech_sec = 0.0
                stream_open_time = time.time()
                last_emit = 0.0

                no_speech_timeout = 6.0 if follow_up else 11.0
                max_duration = 15.0 if follow_up else 22.0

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

                    # প্রথম ০.২৮ সেকেন্ডে ঘরের ফ্যান/ব্যাকগ্রাউন্ড শব্দের মাত্রা মেপে নেওয়া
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
                        # অ্যাডাপ্টিভ থিংকিং পজ: বাক্যের শুরুতে ভাবার জন্য একটু বেশি সময় দেয়
                        if follow_up:
                            silence_limit = 1.35
                        else:
                            silence_limit = 1.75 if active_speech_sec < 1.4 else 1.50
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

        # শেষের বাড়তি নীরবতা ছেঁটে ~০.৩০ সেকেন্ড স্বাভাবিক টেইল রাখা
        tail_chunks = max(6, int(round(0.30 / 0.03)))
        trimmed = speech_chunks[: min(len(speech_chunks), last_speech_chunk_idx + tail_chunks)]
        raw_audio = np.concatenate(trimmed)
        return raw_audio, native_sr, True

    # ---- ৩. RTX 4070 VRAM-সেফ Faster-Whisper + Google হাইব্রিড STT ----
    def _init_whisper_lazy(self):
        _register_windows_cuda_dlls()
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            print("[JARVIS STT] faster-whisper ইনস্টল নেই ('pip install faster-whisper'); আপাতত Google STT চলছে।")
            return

        # RTX 4070-এ OmniParser-এর সাথে VRAM বাঁচাতে int8_float16 অগ্রাধিকার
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

        # অপশন ১: RTX 4070-এ Faster-Whisper (বাংলিশ + হিন্দি/উর্দু গার্ড + হ্যালুসিনেশন ফিল্টার)
        if self.stt_engine in ("whisper", "hybrid") and self.whisper_model is not None:
            try:
                t0 = time.time()
                forced = None if self.whisper_lang in ("", "auto") else self.whisper_lang
                txt, det_lang = self._run_whisper_once(audio_16k, force_lang=forced)

                # ছোট বাংলা বাক্য ভুল করে হিন্দি/উর্দু/অসমীয়া স্ক্রিপ্টে গেলে বাংলায় রি-ডিকোড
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

            # শুধু 'whisper' মোডেও ব্যর্থ হলে নীরবে Google-এ ফলব্যাক, যাতে ইউজার আটকে না যায়

        # অপশন ২: Google বাংলা + ইংরেজি STT (ফলব্যাক অথবা google মোড)
        txt = self._transcribe_google(raw_bytes)
        if txt:
            print(f"[JARVIS STT GOOGLE] dur={duration_sec:.1f}s | '{txt}'")
        return txt

    def shutdown(self):
        self.shutdown_flag = True
        self.wake_enabled = False
        self.yield_mic_event.set()