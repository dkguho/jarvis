import math
import random
import re
import time
from collections import deque

from PySide6.QtCore import QObject, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QLinearGradient,
    QPainter,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QWidget


class SuperpowerOverlay(QWidget):
    """Cinematic click-through screen energy effect (zero mouse interference, 60 FPS)."""

    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowTransparentForInput
            | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)

        self._label = ""
        self._color = QColor(0, 232, 255)
        self._accent = QColor(255, 198, 42)
        self._start_ts = 0.0
        self._duration = 1.45
        self._sparks: list[tuple[float, float, float, bool]] = []

        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)

    def trigger(self, kind: str = "power", label: str = "POWER ACTIVATED ⚡"):
        screen = QGuiApplication.primaryScreen()
        if screen:
            self.setGeometry(screen.geometry())

        self._label = (label or "JARVIS POWER ⚡").strip()[:44]
        if kind == "cancel":
            self._color = QColor(255, 76, 108)
            self._accent = QColor(255, 168, 76)
        elif kind == "coding":
            self._color = QColor(255, 192, 34)
            self._accent = QColor(0, 235, 255)
        else:
            self._color = QColor(0, 232, 255)
            self._accent = QColor(64, 255, 196)

        rng = random.Random()
        self._sparks = [
            (
                rng.uniform(0, math.tau),
                rng.uniform(220.0, 860.0),
                rng.uniform(2.0, 5.2),
                (i % 3 == 0),
            )
            for i in range(32)
        ]

        self._start_ts = time.perf_counter()
        self.show()
        self.raise_()
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def _tick(self):
        if (time.perf_counter() - self._start_ts) >= self._duration:
            self._timer.stop()
            self.hide()
            return
        self.update()

    def paintEvent(self, event):
        elapsed = time.perf_counter() - self._start_ts
        p = min(1.0, max(0.0, elapsed / self._duration))
        ease = 1.0 - (1.0 - p) ** 3
        ease_fast = 1.0 - (1.0 - min(1.0, p * 1.45)) ** 3
        fade = math.sin(min(1.0, p / 0.14) * (math.pi / 2)) * (1.0 - max(0.0, (p - 0.56) / 0.44))
        fade = max(0.0, min(1.0, fade))

        w = float(self.width())
        h = float(self.height())
        ox = w * 0.84
        oy = h * 0.56

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        # 1. Soft radial energy bloom around origin
        bloom_r = 90.0 + 420.0 * ease_fast
        bloom_alpha = int(115 * (1.0 - p))
        if bloom_alpha > 2:
            rad = QRadialGradient(QPointF(ox, oy), bloom_r)
            rad.setColorAt(0.0, QColor(255, 255, 255, int(bloom_alpha * 0.75)))
            rad.setColorAt(0.28, QColor(self._color.red(), self._color.green(), self._color.blue(), bloom_alpha))
            rad.setColorAt(0.68, QColor(self._accent.red(), self._accent.green(), self._accent.blue(), int(bloom_alpha * 0.35)))
            rad.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.setPen(Qt.NoPen)
            painter.setBrush(rad)
            painter.drawEllipse(QPointF(ox, oy), bloom_r, bloom_r)

        # 2. Screen edge glow + cinematic corner HUD brackets
        edge_a = int(150 * fade)
        if edge_a > 2:
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(self._color.red(), self._color.green(), self._color.blue(), int(edge_a * 0.35)), 8.0))
            painter.drawRoundedRect(QRectF(5, 5, w - 10, h - 10), 16, 16)
            painter.setPen(QPen(QColor(self._color.red(), self._color.green(), self._color.blue(), edge_a), 2.2))
            painter.drawRoundedRect(QRectF(5, 5, w - 10, h - 10), 16, 16)

            c_len = 46.0
            painter.setPen(QPen(QColor(self._accent.red(), self._accent.green(), self._accent.blue(), int(235 * fade)), 3.2))
            for (cx, cy, dx, dy) in (
                (16.0, 16.0, 1, 1),
                (w - 16.0, 16.0, -1, 1),
                (16.0, h - 16.0, 1, -1),
                (w - 16.0, h - 16.0, -1, -1),
            ):
                painter.drawLine(QPointF(cx, cy), QPointF(cx + dx * c_len, cy))
                painter.drawLine(QPointF(cx, cy), QPointF(cx, cy + dy * c_len))

        # 3. Triple layered shockwave rings + rotating holographic arc segments
        max_r = math.hypot(w, h) * 0.68
        for (offset, width_px, col, alpha_mul) in (
            (0.0, 4.2, self._color, 185),
            (-75.0, 2.2, self._accent, 145),
            (-145.0, 1.4, QColor(255, 255, 255), 115),
        ):
            rr = 32.0 + max_r * ease + offset
            aa = int(alpha_mul * (1.0 - p))
            if rr > 12.0 and aa > 2:
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor(col.red(), col.green(), col.blue(), aa), width_px))
                painter.drawEllipse(QPointF(ox, oy), rr, rr)

        arc_r = 72.0 + 180.0 * ease_fast
        arc_a = int(205 * (1.0 - p))
        if arc_a > 3:
            arc_rect = QRectF(ox - arc_r, oy - arc_r, arc_r * 2, arc_r * 2)
            base_deg = elapsed * 210.0
            painter.setPen(QPen(QColor(self._accent.red(), self._accent.green(), self._accent.blue(), arc_a), 3.0))
            for i in range(4):
                painter.drawArc(arc_rect, int((base_deg + i * 90.0) * 16), 42 * 16)

        # 4. Flying energy sparks with motion trails
        spark_fade = max(0.0, 1.0 - p * 1.15)
        if spark_fade > 0.02:
            for ang, spd, sz, use_accent in self._sparks:
                dist = spd * ease_fast
                sx = ox + math.cos(ang) * dist
                sy = oy + math.sin(ang) * dist
                tx = ox + math.cos(ang) * max(0.0, dist - 26.0)
                ty = oy + math.sin(ang) * max(0.0, dist - 26.0)
                col = self._accent if use_accent else self._color
                painter.setPen(QPen(QColor(col.red(), col.green(), col.blue(), int(190 * spark_fade)), sz * 0.55))
                painter.drawLine(QPointF(tx, ty), QPointF(sx, sy))
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(255, 255, 255, int(235 * spark_fade)))
                painter.drawEllipse(QPointF(sx, sy), sz * 0.6, sz * 0.6)

        # 5. Cinematic dual holographic sweep beam
        scan_y = h * ease
        grad = QLinearGradient(0, scan_y - 54, 0, scan_y + 10)
        grad.setColorAt(0.0, QColor(self._color.red(), self._color.green(), self._color.blue(), 0))
        grad.setColorAt(0.78, QColor(self._color.red(), self._color.green(), self._color.blue(), int(52 * fade)))
        grad.setColorAt(0.95, QColor(255, 255, 255, int(150 * fade)))
        grad.setColorAt(1.0, QColor(self._accent.red(), self._accent.green(), self._accent.blue(), 0))
        painter.fillRect(QRectF(0, scan_y - 54, w, 64), grad)

        # 6. Sleek floating top action banner with glow bar
        if self._label and fade > 0.04:
            font = QFont("Nirmala UI", 11, QFont.Bold)
            painter.setFont(font)
            fm = painter.fontMetrics()
            tw = fm.horizontalAdvance(self._label)
            pill_w = max(230.0, tw + 68.0)
            pill_h = 44.0
            px = (w - pill_w) / 2.0
            py = 28.0 + (1.0 - min(1.0, p / 0.18)) * -24.0

            pill_rect = QRectF(px, py, pill_w, pill_h)
            painter.setBrush(QColor(4, 14, 24, int(232 * fade)))
            painter.setPen(QPen(QColor(self._color.red(), self._color.green(), self._color.blue(), int(225 * fade)), 1.8))
            painter.drawRoundedRect(pill_rect, 22, 22)

            bar_w = (pill_w - 44.0) * ease_fast
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(self._accent.red(), self._accent.green(), self._accent.blue(), int(230 * fade)))
            painter.drawRoundedRect(QRectF(px + 22.0, py + pill_h - 4.0, bar_w, 2.5), 1.2, 1.2)

            painter.setPen(QColor(240, 252, 255, int(252 * fade)))
            painter.drawText(pill_rect, Qt.AlignCenter, self._label)

        painter.end()


class CodeForgeOverlay(QWidget):
    """Cinematic 'LIVE CODE FORGE' dashboard with glowing reactor, live bars & syntax stream."""

    STAGES = ("PLAN", "BACKEND", "UI / 3D", "BUILD", "LAUNCH")

    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.resize(476, 356)

        self._active = False
        self._title = "JARVIS CODE FORGE"
        self._status = "আর্কিটেকচার সাজাচ্ছি..."
        self._stage_idx = 0
        self._start_ts = 0.0
        self._angle = 0.0
        self._tick_n = 0
        self._lines_written = 0
        self._visible_lines: deque[tuple[int, str]] = deque(maxlen=13)
        self._pending_lines: deque[str] = deque(maxlen=450)
        self._drag_pos: QPoint | None = None
        self._close_rect = QRectF(438, 13, 26, 26)

        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._tick)

    def _place_on_screen(self):
        screen = QGuiApplication.primaryScreen()
        if not screen:
            return
        geo = screen.availableGeometry()
        self.move(geo.left() + 26, geo.bottom() - self.height() - 28)

    def start_forge(self, title: str = "JARVIS CODE FORGE"):
        self._active = True
        self._title = (title or "JARVIS CODE FORGE").strip()[:36]
        self._status = "ডিজাইন ও আর্কিটেকচার প্ল্যান করছি..."
        self._stage_idx = 0
        self._start_ts = time.perf_counter()
        self._lines_written = 0
        self._visible_lines.clear()
        self._pending_lines.clear()
        self._enqueue_lines([
            "// MARK XIII :: CINEMATIC CODE FORGE ONLINE",
            "const studio = new JarvisEngine({ mode: 'production', fps: 60 });",
            "await studio.boot({ runtime: 'next16', db: 'node:sqlite' });",
        ])
        self._place_on_screen()
        self.show()
        self.raise_()
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def update_step(self, status_text: str):
        if not status_text:
            return
        self._status = status_text.strip()[:62]
        low = self._status.lower()
        if any(w in low for w in ("প্ল্যান", "plan", "ছবি", "photo")):
            self._stage_idx = max(self._stage_idx, 0)
        elif any(w in low for w in ("ব্যাকএন্ড", "backend", "sqlite", "express")):
            self._stage_idx = max(self._stage_idx, 1)
        elif any(w in low for w in ("পেজ", "নেভিগেশন", "ফুটার", "প্যাকেজ", "tailwind", "এডিট", "কোড")):
            self._stage_idx = max(self._stage_idx, 2)
        elif any(w in low for w in ("বিল্ড", "build", "ঠিক করছি", "যাচাই")):
            self._stage_idx = max(self._stage_idx, 3)
        elif any(w in low for w in ("চালু", "localhost", "টানেল", "cloudflare", "রেডি")):
            self._stage_idx = 4

        if not self._active:
            self.start_forge("JARVIS LIVE FORGE")
        self._enqueue_lines([f"/* >> {self._status} */"])
        self.update()

    def push_code(self, label: str, code_blob: str):
        if not code_blob:
            return
        if not self._active:
            self.start_forge(label or "JARVIS CODE FORGE")
        raw_lines = [ln.rstrip() for ln in str(code_blob).splitlines() if ln.strip()]
        picked = [f"// === {label} ==="]
        for ln in raw_lines[:115]:
            picked.append(ln[:68])
        self._enqueue_lines(picked)

    def end_forge(self, final_label: str = "COMPLETE ✅"):
        self._status = f"সম্পন্ন! ({final_label})"
        self._stage_idx = 4
        self._enqueue_lines(["// BUILD VERIFIED :: READY TO LAUNCH ✓"])
        self.update()
        QTimer.singleShot(2800, self._close_if_done)

    def _close_if_done(self):
        self._active = False
        self._timer.stop()
        self.hide()

    def _enqueue_lines(self, lines: list[str]):
        for ln in lines:
            self._pending_lines.append(ln)

    def _tick(self):
        self._tick_n += 1
        self._angle = (self._angle + 6.0) % 360.0

        burst = 2 if len(self._pending_lines) > 22 else 1
        if self._pending_lines and (self._tick_n % 2 == 0 or burst > 1):
            for _ in range(min(burst, len(self._pending_lines))):
                ln = self._pending_lines.popleft()
                self._lines_written += 1
                self._visible_lines.append((self._lines_written, ln))
        elif self._active and self._tick_n % 32 == 0:
            pulse_msgs = (
                "await forge.synthesizeUI({ motion: 'gsap', shadows: 'soft' });",
                "verifyContracts({ sqlite: 'node:sqlite', zeroErrors: true });",
                "optimizeBundle({ fps: 60, responsive: true });",
                "compileModules({ studioTheme: true, audio: 'webaudio' });",
            )
            self._lines_written += 1
            self._visible_lines.append((self._lines_written, pulse_msgs[(self._tick_n // 32) % len(pulse_msgs)]))

        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            if self._close_rect.contains(event.position()):
                self._active = False
                self._timer.stop()
                self.hide()
                return
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

    def _line_color(self, txt: str) -> QColor:
        s = txt.strip()
        if s.startswith("//") or s.startswith("/*"):
            return QColor(94, 234, 212)
        if re.match(r"^(import|export|const|let|function|return|async|await|class|if|for)\b", s):
            return QColor(125, 211, 252)
        if s.startswith("<") or "className=" in s:
            return QColor(253, 224, 71)
        if "===FILE:" in s or "===END_FILE===" in s:
            return QColor(251, 146, 60)
        return QColor(220, 240, 252)

    def paintEvent(self, event):
        w, h = float(self.width()), float(self.height())
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        # Dark holographic glass base
        bg = QLinearGradient(0, 0, w, h)
        bg.setColorAt(0.0, QColor(4, 13, 24, 242))
        bg.setColorAt(1.0, QColor(8, 22, 38, 238))
        p.setBrush(bg)
        p.setPen(QPen(QColor(0, 232, 255, 185), 1.6))
        p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 20, 20)

        # Glowing animated top highlight bar
        top_g = QLinearGradient(20, 0, w - 20, 0)
        top_g.setColorAt(0.0, QColor(0, 232, 255, 0))
        top_g.setColorAt(0.5, QColor(0, 232, 255, 220))
        top_g.setColorAt(1.0, QColor(255, 198, 42, 0))
        p.fillRect(QRectF(24, 1.5, w - 48, 2.5), top_g)

        # Counter-rotating dual reactor ring
        ring_outer = QRectF(15, 14, 30, 30)
        ring_inner = QRectF(20, 19, 20, 20)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(0, 232, 255, 80), 2.0))
        p.drawEllipse(ring_outer)
        p.setPen(QPen(QColor(255, 198, 42, 245), 2.6))
        p.drawArc(ring_outer, int(self._angle * 16), 115 * 16)
        p.setPen(QPen(QColor(0, 235, 255, 235), 2.0))
        p.drawArc(ring_inner, int((-self._angle * 1.6) * 16), 140 * 16)

        # Title + live equalizer bars + timer
        elapsed = int(max(0.0, time.perf_counter() - self._start_ts)) if self._start_ts else 0
        mm, ss = divmod(elapsed, 60)
        p.setFont(QFont("Nirmala UI", 10, QFont.Bold))
        p.setPen(QColor(242, 252, 255))
        p.drawText(QRectF(54, 12, 245, 22), Qt.AlignVCenter | Qt.AlignLeft, self._title)

        # Mini live activity bars
        for b in range(6):
            bh = 4.0 + abs(math.sin(self._tick_n * 0.22 + b * 0.85)) * 12.0
            p.fillRect(QRectF(302 + b * 5.5, 29 - bh, 3.2, bh), QColor(0, 232, 255, 205))

        p.setFont(QFont("Consolas", 9, QFont.Bold))
        p.setPen(QColor(255, 200, 48))
        p.drawText(QRectF(342, 13, 86, 22), Qt.AlignVCenter | Qt.AlignRight, f"{mm:02d}:{ss:02d} ⚡")

        # Close button
        p.setBrush(QColor(255, 255, 255, 20))
        p.setPen(QPen(QColor(180, 220, 240, 95), 1.0))
        p.drawRoundedRect(self._close_rect, 7, 7)
        p.setPen(QColor(225, 244, 252))
        p.drawText(self._close_rect, Qt.AlignCenter, "✕")

        # Status subtitle
        p.setFont(QFont("Nirmala UI", 9))
        p.setPen(QColor(148, 226, 248))
        p.drawText(QRectF(54, 34, w - 74, 18), Qt.AlignVCenter | Qt.AlignLeft, self._status)

        # Progress bar + 5 stages
        prog_w = (w - 32.0) * ((self._stage_idx + 1) / len(self.STAGES))
        p.fillRect(QRectF(16, 56, w - 32, 3), QColor(255, 255, 255, 22))
        bar_g = QLinearGradient(16, 56, 16 + prog_w, 56)
        bar_g.setColorAt(0.0, QColor(0, 232, 255, 235))
        bar_g.setColorAt(1.0, QColor(255, 198, 42, 245))
        p.fillRect(QRectF(16, 56, prog_w, 3), bar_g)

        pill_y = 65.0
        pill_w = (w - 32.0 - 20.0) / len(self.STAGES)
        p.setFont(QFont("Segoe UI", 7, QFont.Bold))
        for idx, st in enumerate(self.STAGES):
            px = 16.0 + idx * (pill_w + 5.0)
            rect = QRectF(px, pill_y, pill_w, 21.0)
            if idx < self._stage_idx:
                p.setBrush(QColor(16, 185, 129, 55))
                p.setPen(QPen(QColor(52, 211, 153, 220), 1.1))
                txt_col = QColor(167, 243, 208)
                lbl = f"✓ {st}"
            elif idx == self._stage_idx:
                p.setBrush(QColor(255, 190, 24, 58))
                p.setPen(QPen(QColor(255, 204, 54, 245), 1.3))
                txt_col = QColor(255, 236, 170)
                lbl = f"⚡ {st}"
            else:
                p.setBrush(QColor(255, 255, 255, 10))
                p.setPen(QPen(QColor(100, 140, 170, 80), 1.0))
                txt_col = QColor(135, 165, 185)
                lbl = st
            p.drawRoundedRect(rect, 6, 6)
            p.setPen(txt_col)
            p.drawText(rect, Qt.AlignCenter, lbl)

        # Code terminal panel
        code_box = QRectF(14, 94, w - 28, h - 124)
        p.setBrush(QColor(2, 9, 17, 228))
        p.setPen(QPen(QColor(0, 220, 255, 85), 1.1))
        p.drawRoundedRect(code_box, 12, 12)

        p.setClipRect(code_box.adjusted(6, 4, -6, -4))
        font_mono = QFont("Consolas", 8)
        font_bn = QFont("Nirmala UI", 8)
        y = int(code_box.top()) + 18
        total_vis = len(self._visible_lines)
        for idx_l, (line_no, text) in enumerate(self._visible_lines):
            alpha_l = 125 if (total_vis >= 11 and idx_l == 0) else 245
            p.setFont(font_mono)
            p.setPen(QColor(72, 122, 150, alpha_l))
            p.drawText(22, y, f"{line_no:03d}")
            col = self._line_color(text)
            col.setAlpha(alpha_l)
            p.setPen(col)
            p.setFont(font_bn if any(ord(ch) > 127 for ch in text) else font_mono)
            p.drawText(52, y, text)
            y += 16

        if (self._tick_n // 9) % 2 == 0:
            p.fillRect(52, min(int(code_box.bottom()) - 12, y - 10), 7, 11, QColor(0, 240, 255, 225))
        p.setClipping(False)

        # Footer telemetry
        p.setFont(QFont("Consolas", 8))
        p.setPen(QColor(125, 192, 218))
        p.drawText(QRectF(18, h - 24, w - 36, 18), Qt.AlignVCenter | Qt.AlignLeft, f"STREAM: {self._lines_written} lines")
        p.setPen(QColor(52, 211, 153))
        p.drawText(QRectF(18, h - 24, w - 36, 18), Qt.AlignVCenter | Qt.AlignRight, "MARK XIII // CINEMATIC FORGE ●")

        p.end()


class _FxBridge(QObject):
    sig_power = Signal(str, str)
    sig_code_start = Signal(str)
    sig_code_step = Signal(str)
    sig_code_stream = Signal(str, str)
    sig_code_end = Signal(str)

    def __init__(self):
        super().__init__()
        self.power_ov = SuperpowerOverlay()
        self.code_ov = CodeForgeOverlay()
        self.sig_power.connect(self.power_ov.trigger)
        self.sig_code_start.connect(self.code_ov.start_forge)
        self.sig_code_step.connect(self.code_ov.update_step)
        self.sig_code_stream.connect(self.code_ov.push_code)
        self.sig_code_end.connect(self.code_ov.end_forge)

    def close_all(self):
        for w in (self.power_ov, self.code_ov):
            try:
                w.hide()
                w.close()
            except Exception:
                pass


_BRIDGE: _FxBridge | None = None


def ensure_initialized():
    global _BRIDGE
    if _BRIDGE is not None:
        return _BRIDGE
    app = QApplication.instance()
    if app is None:
        return None
    _BRIDGE = _FxBridge()
    app.aboutToQuit.connect(shutdown)
    return _BRIDGE


def shutdown():
    global _BRIDGE
    if _BRIDGE is not None:
        _BRIDGE.close_all()
        _BRIDGE = None


def trigger_power(kind: str = "power", label: str = "POWER ACTIVATED ⚡"):
    if _BRIDGE is not None:
        _BRIDGE.sig_power.emit(str(kind or "power"), str(label or ""))


def code_start(title: str = "JARVIS CODE FORGE"):
    if _BRIDGE is not None:
        _BRIDGE.sig_power.emit("coding", "⚡ CODE FORGE ENGAGED")
        _BRIDGE.sig_code_start.emit(str(title or "JARVIS CODE FORGE"))


def code_step(status_text: str):
    if _BRIDGE is not None:
        _BRIDGE.sig_code_step.emit(str(status_text or ""))


def stream_code(label: str, code_blob: str):
    if _BRIDGE is not None:
        _BRIDGE.sig_code_stream.emit(str(label or "CODE"), str(code_blob or ""))


def code_end(final_label: str = "DONE ✅"):
    if _BRIDGE is not None:
        _BRIDGE.sig_power.emit("power", "⚡ BUILD COMPLETE")
        _BRIDGE.sig_code_end.emit(str(final_label or "DONE ✅"))


def dispatch(fx_kind: str, label: str = ""):
    if fx_kind == "coding_start":
        code_start(label or "JARVIS CODE FORGE")
    elif fx_kind == "coding_end":
        code_end(label or "DONE ✅")
    elif fx_kind == "cancel":
        trigger_power("cancel", label or "TASK CANCELLED")
        if _BRIDGE is not None:
            _BRIDGE.sig_code_end.emit("CANCELLED")
    else:
        trigger_power(fx_kind, label or "POWER ACTIVATED ⚡")