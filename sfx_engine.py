import io
import wave

import numpy as np
import pygame


class SFXEngine:
    """কোনো বাইরের অডিও ফাইল ছাড়াই রিয়েল-টাইম Iron Man HUD মাইক্রো-সাউন্ড তৈরি করে।"""

    def __init__(self, sample_rate: int = 24000):
        self.sr = sample_rate
        self.sounds: dict[str, pygame.mixer.Sound] = {}
        self.enabled = True
        self._build_all()

    def _to_sound(self, mono_float: np.ndarray) -> pygame.mixer.Sound | None:
        try:
            pcm16 = (np.clip(mono_float, -1.0, 1.0) * 32767.0).astype(np.int16)
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(self.sr)
                wf.writeframes(pcm16.tobytes())
            buf.seek(0)
            return pygame.mixer.Sound(file=buf)
        except Exception:
            return None

    def _tone(self, freq: float, dur: float, vol: float = 0.16, freq_end: float | None = None) -> np.ndarray:
        n = max(1, int(self.sr * dur))
        t = np.linspace(0.0, dur, n, endpoint=False)
        if freq_end is not None:
            freqs = np.linspace(freq, freq_end, n)
            phase = 2.0 * np.pi * np.cumsum(freqs) / self.sr
            sig = np.sin(phase)
        else:
            sig = np.sin(2.0 * np.pi * freq * t)
        # স্মুথ অ্যাটাক ও ডিকে (কোনো ক্লিক নয়েজ থাকবে না)
        attack = min(n // 5, int(self.sr * 0.015))
        env = np.exp(-5.0 * t / max(dur, 0.01))
        if attack > 0:
            env[:attack] *= np.linspace(0.0, 1.0, attack)
        return (sig * env * vol).astype(np.float32)

    def _build_all(self):
        # ১. "Hey Jarvis" ওয়েক-আপ চাইম (দুটি ঊর্ধ্বমুখী ক্রিস্টাল নোট)
        a = self._tone(587.33, 0.11, vol=0.18, freq_end=620.0)
        b = self._tone(880.00, 0.22, vol=0.20, freq_end=910.0)
        gap = np.zeros(int(self.sr * 0.03), dtype=np.float32)
        wake_sig = np.concatenate([a, gap, b])

        # ২. ফলো-আপ লিসেনিং (খুব নরম ও সংক্ষিপ্ত ইঙ্গিত)
        followup_sig = self._tone(740.0, 0.12, vol=0.12, freq_end=820.0)

        # ৩. ভয়েস ক্যাপচার শেষ (সফট কনফার্মেশন ব্লিপ)
        ack_sig = self._tone(660.0, 0.09, vol=0.13, freq_end=520.0)

        # ৪. স্টপ / ক্যান্সেল (নরম নিম্নমুখী টোন)
        cancel_sig = self._tone(440.0, 0.14, vol=0.14, freq_end=310.0)

        mapping = {
            "wake": wake_sig,
            "followup": followup_sig,
            "ack": ack_sig,
            "cancel": cancel_sig,
        }
        for name, sig in mapping.items():
            snd = self._to_sound(sig)
            if snd is not None:
                self.sounds[name] = snd

    def play(self, name: str):
        if not self.enabled:
            return
        snd = self.sounds.get(name)
        if snd is not None:
            try:
                snd.play()
            except Exception:
                pass