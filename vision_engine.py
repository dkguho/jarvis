import os
import base64
import ctypes
import ctypes.wintypes as wintypes
import io
import json
import re
import threading
import time
from pathlib import Path

import numpy as np
import pyautogui
from PIL import Image, ImageDraw, ImageFont, ImageGrab

import pc_agent

_user32 = ctypes.windll.user32

# ---- 64-bit Windows Win32 SendInput (DPI-নিরপেক্ষ 0..65535 অ্যাবসলিউট ক্লিক) ----
INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_ABSOLUTE = 0x8000


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


def _send_mouse_event(norm_x: float, norm_y: float, flags: int) -> bool:
    ax = max(0, min(65535, int(round(norm_x * 65535.0))))
    ay = max(0, min(65535, int(round(norm_y * 65535.0))))
    inp = _INPUT()
    inp.type = INPUT_MOUSE
    inp.union.mi = _MOUSEINPUT(ax, ay, 0, flags, 0, 0)
    sent = _user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
    return sent == 1


def _win32_click_exact(norm_x: float, norm_y: float, click_type: str = "left") -> bool:
    """HUD এড়িয়ে নরমালাইজড (0..1) স্থানাঙ্কে Win32 SendInput দিয়ে নিখুঁত ক্লিক করে।"""
    own_hwnd = getattr(pc_agent.focus_tracker, "own_hwnd", 0)
    hud_hidden = False

    if own_hwnd and _user32.IsWindowVisible(own_hwnd):
        try:
            rect = wintypes.RECT()
            if _user32.GetWindowRect(own_hwnd, ctypes.byref(rect)):
                sw = max(1, _user32.GetSystemMetrics(0))
                sh = max(1, _user32.GetSystemMetrics(1))
                lx, ly = int(norm_x * sw), int(norm_y * sh)
                if rect.left - 10 <= lx <= rect.right + 10 and rect.top - 10 <= ly <= rect.bottom + 10:
                    _user32.ShowWindow(own_hwnd, 0)  # SW_HIDE
                    hud_hidden = True
                    time.sleep(0.08)
        except Exception:
            pass

    ok = False
    try:
        moved = _send_mouse_event(norm_x, norm_y, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE)
        time.sleep(0.06)

        if moved:
            ct = (click_type or "left").lower()
            if ct == "right":
                ok = _send_mouse_event(norm_x, norm_y, MOUSEEVENTF_RIGHTDOWN | MOUSEEVENTF_RIGHTUP | MOUSEEVENTF_ABSOLUTE)
            elif ct == "double":
                _send_mouse_event(norm_x, norm_y, MOUSEEVENTF_LEFTDOWN | MOUSEEVENTF_LEFTUP | MOUSEEVENTF_ABSOLUTE)
                time.sleep(0.07)
                ok = _send_mouse_event(norm_x, norm_y, MOUSEEVENTF_LEFTDOWN | MOUSEEVENTF_LEFTUP | MOUSEEVENTF_ABSOLUTE)
            else:
                ok = _send_mouse_event(norm_x, norm_y, MOUSEEVENTF_LEFTDOWN | MOUSEEVENTF_LEFTUP | MOUSEEVENTF_ABSOLUTE)

        if not ok:
            screen_w, screen_h = pyautogui.size()
            px = max(2, min(screen_w - 2, int(round(norm_x * screen_w))))
            py = max(2, min(screen_h - 2, int(round(norm_y * screen_h))))
            ct = (click_type or "left").lower()
            if ct == "right":
                pyautogui.rightClick(px, py)
            elif ct == "double":
                pyautogui.doubleClick(px, py)
            else:
                pyautogui.click(px, py)
            ok = True
    finally:
        if hud_hidden and own_hwnd:
            time.sleep(0.10)
            _user32.ShowWindow(own_hwnd, 8)  # SW_SHOWNA

    return ok


def _box_iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(1.0, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1.0, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / float(area_a + area_b - inter)


class ScreenVerifier:
    """Verify-Before-Next: অ্যাকশনের আগে ও পরে স্ক্রিন/উইন্ডো বদলাল কি না যাচাই করে।"""

    @staticmethod
    def snapshot() -> dict:
        title = pc_agent.focus_tracker.get_active_title()
        try:
            small = ImageGrab.grab(all_screens=False).convert("L").resize((64, 36))
            arr = np.asarray(small, dtype=np.float32)
        except Exception:
            arr = None
        return {"title": title, "arr": arr, "ts": time.monotonic()}

    @staticmethod
    def wait_for_change(before: dict, timeout: float = 2.6, min_wait: float = 0.25) -> bool:
        time.sleep(min_wait)
        t_end = time.monotonic() + max(0.2, timeout - min_wait)
        b_title = before.get("title", "")
        b_arr = before.get("arr", None)

        while time.monotonic() < t_end:
            now_title = pc_agent.focus_tracker.get_active_title()
            if now_title and now_title != b_title:
                time.sleep(0.25)
                return True
            if b_arr is not None:
                try:
                    cur = np.asarray(
                        ImageGrab.grab(all_screens=False).convert("L").resize((64, 36)),
                        dtype=np.float32,
                    )
                    mad = float(np.mean(np.abs(cur - b_arr)))
                    if mad > 3.2:
                        time.sleep(0.20)
                        return True
                except Exception:
                    pass
            time.sleep(0.16)
        return False


class OmniVisionEngine:
    """
    Universal Hybrid Vision Grounding:
    ১) Clean Screenshot-এ মডেল-ভিত্তিক Pixel বা 0..1000 Named Bounding Box
    ২) ছোট বাটন/আইকন/ইনপুটের জন্য RTX GPU OmniParser v2 Precision Micro-Snap!
    """

    def __init__(self, base_dir: Path):
        self.base_dir = base_dir
        self.model_dir = base_dir / "models" / "omniparser_v2"
        self.model_dir.mkdir(parents=True, exist_ok=True)
        self.debug_som_path = base_dir / "last_vision_som.jpg"

        self._lock = threading.Lock()
        self._dead_models: set[str] = set()
        self.yolo = None
        self.device = "cpu"
        self.ready = False
        self._load_attempted = False

    def start_prewarm(self):
        if os.environ.get("JARVIS_PRELOAD_VISION", "0").strip() == "1":
            threading.Thread(target=self._ensure_loaded, daemon=True).start()
        else:
            print("[JARVIS VISION] OmniParser v2 Lazy-Load READY (RAM/VRAM saved until screen vision is needed).")

    def _ensure_loaded(self) -> bool:
        if self.ready:
            return True
        with self._lock:
            if self.ready:
                return True
            if self._load_attempted:
                return False
            self._load_attempted = True

            try:
                import torch
                from huggingface_hub import hf_hub_download
                from ultralytics import YOLO

                if torch.cuda.is_available():
                    self.device = 0
                    gpu_name = torch.cuda.get_device_name(0)
                else:
                    self.device = "cpu"
                    gpu_name = "CPU"

                local_pt = self.model_dir / "icon_detect" / "model.pt"
                if not local_pt.exists():
                    print("[JARVIS VISION] Downloading Microsoft OmniParser v2 icon_detect model (~40MB)...")
                    downloaded = hf_hub_download(
                        repo_id="microsoft/OmniParser-v2.0",
                        filename="icon_detect/model.pt",
                        local_dir=str(self.model_dir),
                    )
                    local_pt = Path(downloaded)

                self.yolo = YOLO(str(local_pt))
                dummy = Image.new("RGB", (640, 360), (0, 0, 0))
                self.yolo.predict(dummy, imgsz=640, device=self.device, verbose=False)
                self.ready = True
                print(f"[JARVIS VISION] OmniParser v2 ONLINE on {gpu_name} ⚡")
                return True
            except ImportError as e:
                print(f"[JARVIS VISION] প্যাকেজ মিসিং ({e})। Clean Vision মোড চালু আছে।")
                return False
            except Exception as e:
                print(f"[JARVIS VISION] OmniParser v2 লোড এরর ({e})। Clean Vision মোড চালু আছে।")
                return False

    def detect_elements(self, img: Image.Image) -> list[dict]:
        w, h = img.size
        raw_boxes: list[tuple[int, int, int, int, float]] = []

        if self._ensure_loaded() and self.yolo is not None:
            try:
                res = self.yolo.predict(
                    img,
                    imgsz=1024,
                    conf=0.18,
                    iou=0.45,
                    device=self.device,
                    verbose=False,
                )
                if res and res[0].boxes is not None:
                    xyxy = res[0].boxes.xyxy.cpu().numpy()
                    confs = res[0].boxes.conf.cpu().numpy()
                    for box, conf in zip(xyxy, confs):
                        x1, y1, x2, y2 = int(box[0]), int(box[1]), int(box[2]), int(box[3])
                        bw, bh = x2 - x1, y2 - y1
                        if bw < 8 or bh < 8:
                            continue
                        if bw > w * 0.72 and bh > h * 0.65:
                            continue
                        raw_boxes.append((x1, y1, x2, y2, float(conf)))
            except Exception as e:
                print("[JARVIS VISION] YOLO predict error:", e)

        elements = []
        for idx, (x1, y1, x2, y2, conf) in enumerate(raw_boxes, start=1):
            elements.append({
                "id": idx,
                "box": (x1, y1, x2, y2),
                "cx": (x1 + x2) / 2.0,
                "cy": (y1 + y2) / 2.0,
                "conf": conf,
            })
        return elements

    def _snap_with_omniparser(
        self,
        img: Image.Image,
        llm_box: tuple[float, float, float, float],
        elements: list[dict],
    ) -> tuple[float, float, tuple[int, int, int, int] | None]:
        """
        ছোট/মাঝারি বাটন, আইকন বা ইনপুট বক্স হলে OmniParser-এর ঠিক বক্স কেন্দ্রে স্ন্যাপ করে।
        বড় ভিডিও থাম্বনেইল/কার্ড/চ্যাট রো হলে সরাসরি Vision বক্সের কেন্দ্র রাখে যাতে ভেতরের ছোট আইকন ক্লিক চুরি না করে।
        """
        w, h = img.size
        lx1, ly1, lx2, ly2 = llm_box
        cx = (lx1 + lx2) / 2.0
        cy = (ly1 + ly2) / 2.0

        bw_ratio = (lx2 - lx1) / max(1.0, float(w))
        bh_ratio = (ly2 - ly1) / max(1.0, float(h))

        # বড় কার্ড/থাম্বনেইল হলে সরাসরি তার কেন্দ্রেই ক্লিক করব
        if bw_ratio > 0.16 or bh_ratio > 0.14 or not elements:
            return cx, cy, None

        best_el = None
        best_score = 0.0
        for el in elements:
            eb = el["box"]
            iou = _box_iou(llm_box, eb)
            if iou >= 0.35 and iou > best_score:
                best_score = iou
                best_el = el

        if best_el is not None:
            return best_el["cx"], best_el["cy"], best_el["box"]
        return cx, cy, None

    def _get_font(self, size: int = 16):
        for fname in ("arialbd.ttf", "segoeui.ttf", "arial.ttf"):
            try:
                return ImageFont.truetype(fname, size)
            except Exception:
                continue
        return ImageFont.load_default()

    def _save_debug_visual(
        self,
        img: Image.Image,
        llm_box: tuple[float, float, float, float] | None,
        snapped_box: tuple[int, int, int, int] | None,
        cx: float | None,
        cy: float | None,
        caption: str = "",
    ):
        try:
            dbg = img.convert("RGB").copy()
            d = ImageDraw.Draw(dbg)
            font = self._get_font(18)

            if llm_box is not None:
                d.rectangle(list(llm_box), outline="#00ff66", width=4)
            if snapped_box is not None:
                d.rectangle(list(snapped_box), outline="#00e5ff", width=3)
            if cx is not None and cy is not None:
                r = 18
                d.ellipse([cx - r, cy - r, cx + r, cy + r], outline="#ff2222", width=4)
                d.line([(cx - 28, cy), (cx + 28, cy)], fill="#ff2222", width=4)
                d.line([(cx, cy - 28), (cx, cy + 28)], fill="#ff2222", width=4)
            if caption:
                d.rectangle([10, 10, min(dbg.width - 10, 950), 44], fill="#061420", outline="#00e5ff", width=2)
                d.text((18, 16), caption[:95], fill="#ffffff", font=font)

            dbg.save(self.debug_som_path, format="JPEG", quality=84)
        except Exception:
            pass

    def _extract_json(self, raw: str) -> dict:
        txt = re.sub(r"^```(?:json)?\s*", "", (raw or "").strip(), flags=re.IGNORECASE)
        txt = re.sub(r"\s*```$", "", txt).strip()
        try:
            obj = json.loads(txt)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
        s, e = txt.find("{"), txt.rfind("}")
        if s != -1 and e > s:
            try:
                obj = json.loads(txt[s : e + 1])
                if isinstance(obj, dict):
                    return obj
            except Exception:
                pass
        return {}

    def _ask_vision_model(
        self,
        client,
        vision_models: list[str],
        img: Image.Image,
        target_desc: str,
    ) -> tuple[dict, str, float, float]:
        send_img = img.convert("RGB").copy()
        send_img.thumbnail((1280, 1280))
        sw, sh = send_img.size

        buf = io.BytesIO()
        send_img.save(buf, format="JPEG", quality=85)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        if not hasattr(self, "_dead_models"):
            self._dead_models = set()

        last_err = None
        for m in vision_models:
            if not m or m in self._dead_models:
                continue

            # Qwen2.5-VL সরাসরি ইমেজ পিক্সেল কো-অর্ডিনেটে সবচেয়ে নিখুঁত; Gemini/Gemma/GPT 0..1000-এ নিখুঁত
            is_qwen_vl = "qwen2.5-vl" in m.lower() or "qwen-2.5-vl" in m.lower()
            if is_qwen_vl:
                coord_rule = (
                    f"1. Image resolution is {sw}x{sh} pixels. Return exact PIXEL coordinates "
                    f"(x from 0 to {sw}, y from 0 to {sh}).\n"
                )
                ex_box = '"x_min": 220, "y_min": 140, "x_max": 520, "y_max": 310'
                scale_x, scale_y = float(sw), float(sh)
            else:
                coord_rule = (
                    "1. Coordinate system is 0 to 1000: x=0 is left edge, x=1000 is right edge; "
                    "y=0 is top edge, y=1000 is bottom edge.\n"
                )
                ex_box = '"x_min": 180, "y_min": 190, "x_max": 430, "y_max": 390'
                scale_x, scale_y = 1000.0, 1000.0

            prompt = (
                "You are a precision Windows 11 GUI visual grounding engine.\n"
                f'User wants to click/interact with: "{target_desc}"\n\n'
                "CRITICAL SPATIAL RULES (Follow strictly for ALL websites & desktop apps):\n"
                + coord_rule +
                "2. When the user asks for an ordinal item (1st/2nd/3rd/4th video, card, post, file, email, chat, or search result):\n"
                "   - IGNORE browser tabs, address bar, top website header, search bar, filter/category pills (All/Music/Gaming), and the left navigation sidebar (unless explicitly requested).\n"
                "   - Count main content grid items strictly in reading order: Row 1 LEFT-to-RIGHT (1, 2, 3...), then Row 2 LEFT-to-RIGHT.\n"
                "   - If user specifies 'right sidebar', count TOP-to-BOTTOM in the right column. If 'left sidebar / chat list', count TOP-to-BOTTOM in the left column.\n"
                "   - Skip sponsored/ad cards unless requested.\n"
                "3. Return the tight bounding box of the clickable thumbnail/button/input itself.\n"
                "4. Return ONLY valid JSON (no markdown, no extra text):\n"
                '{"found": true, "reason": "Row 1, 1st video thumbnail on top-left of main grid", '
                + ex_box + ', "label": "short Bangla name"}\n'
                'If not visible on screen, return: {"found": false, "reason": "why not visible"}'
            )

            try:
                resp = client.chat.completions.create(
                    model=m,
                    timeout=16.0,
                    max_tokens=240,
                    temperature=0.0,
                    messages=[{
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                        ],
                    }],
                )
                raw = (resp.choices[0].message.content or "").strip()
                print(f"[JARVIS VISION API] Model={m} | Scale={int(scale_x)}x{int(scale_y)} | Raw={raw[:180]}")
                parsed = self._extract_json(raw)
                if parsed:
                    return parsed, m, scale_x, scale_y
            except Exception as e:
                last_err = e
                err_s = str(e)
                print(f"[JARVIS VISION MODEL ERR] {m}: {err_s[:160]}")
                if "404" in err_s or "no longer available" in err_s.lower():
                    self._dead_models.add(m)
                continue

        if last_err:
            raise last_err
        return {}, "", 1000.0, 1000.0

    def ground_and_interact(
        self,
        client,
        vision_models: list[str],
        img: Image.Image,
        target_desc: str,
        click_type: str = "left",
        type_text: str = "",
        press_enter: bool = False,
    ) -> tuple[bool, str]:
        if client is None:
            return False, "ভিশন মডেলের জন্য API Key পাওয়া যায়নি।"

        t0 = time.monotonic()
        elements = self.detect_elements(img)
        det_ms = int((time.monotonic() - t0) * 1000)

        try:
            ans, used_model, scale_x, scale_y = self._ask_vision_model(client, vision_models, img, target_desc)
        except Exception as e:
            self._save_debug_visual(img, None, None, None, None, f"API ERR: {str(e)[:60]}")
            return False, f"ভিশন মডেল কাজ করেনি (.env-এ OPENROUTER_VISION_MODEL চেক করো): {str(e)[:60]}"

        if not ans or not ans.get("found", False):
            self._save_debug_visual(img, None, None, None, None, f"NOT FOUND: {target_desc}")
            return False, f"স্ক্রিনে '{target_desc}' খুঁজে পাইনি।"

        x1 = y1 = x2 = y2 = None
        try:
            if all(k in ans for k in ("x_min", "y_min", "x_max", "y_max")):
                x1, y1, x2, y2 = float(ans["x_min"]), float(ans["y_min"]), float(ans["x_max"]), float(ans["y_max"])
            elif isinstance(ans.get("box_2d"), list) and len(ans["box_2d"]) == 4:
                b = [float(v) for v in ans["box_2d"]]
                y1, x1, y2, x2 = b[0], b[1], b[2], b[3]
            elif "x_pct" in ans and "y_pct" in ans:
                xp, yp = float(ans["x_pct"]), float(ans["y_pct"])
                scale_x, scale_y = 100.0, 100.0
                x1, y1, x2, y2 = max(0, xp - 2), max(0, yp - 2), min(100, xp + 2), min(100, yp + 2)
        except Exception:
            x1 = None

        if x1 is None:
            self._save_debug_visual(img, None, None, None, None, f"BAD COORDS: {target_desc}")
            return False, f"স্ক্রিনে '{target_desc}'-এর সঠিক অবস্থান পাওয়া যায়নি।"

        # 0..1000 স্কেলের মডেল যদি ভুল করে 1000-এর বেশি পিক্সেল দিয়ে ফেলে, স্বয়ংক্রিয় সেফটি ফিক্স
        if scale_x == 1000.0 and (max(x1, x2) > 1005.0 or max(y1, y2) > 1005.0):
            tmp = img.copy()
            tmp.thumbnail((1280, 1280))
            scale_x, scale_y = float(tmp.width), float(tmp.height)

        lx1 = max(0.0, min(1.0, min(x1, x2) / scale_x)) * img.width
        ly1 = max(0.0, min(1.0, min(y1, y2) / scale_y)) * img.height
        lx2 = max(0.0, min(1.0, max(x1, x2) / scale_x)) * img.width
        ly2 = max(0.0, min(1.0, max(y1, y2) / scale_y)) * img.height

        llm_box = (lx1, ly1, lx2, ly2)
        cx, cy, snapped_box = self._snap_with_omniparser(img, llm_box, elements)

        reason = str(ans.get("reason", "")).strip()
        self._save_debug_visual(
            img,
            llm_box,
            snapped_box,
            cx,
            cy,
            caption=f"{target_desc} | {reason}",
        )

        norm_x = cx / max(1.0, float(img.width))
        norm_y = cy / max(1.0, float(img.height))

        print(
            f"[JARVIS VISION] Target='{target_desc}' | Model={used_model} | "
            f"Snap={'YES' if snapped_box else 'CARD-CENTER'} | GPU={det_ms}ms | "
            f"Norm=({norm_x:.3f},{norm_y:.3f}) | Reason='{reason}'"
        )

        clicked = _win32_click_exact(norm_x, norm_y, click_type=click_type)
        if not clicked:
            return False, f"'{target_desc}'-এ মাউস ক্লিক পাঠানো যায়নি।"

        if type_text:
            time.sleep(0.24)
            pc_agent.set_windows_clipboard(type_text)
            time.sleep(0.06)
            pyautogui.hotkey("ctrl", "v")
            if press_enter:
                time.sleep(0.10)
                pyautogui.press("enter")

        label = str(ans.get("label", "")).strip() or target_desc
        return True, f"'{label}'-এ ঠিক জায়গায় কাজ করে দিয়েছি।"