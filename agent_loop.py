import base64
import io
import json
import re
import threading
import time

import pyautogui

import browser_engine
import pc_agent
from cdp_engine import cdp
from vision_engine import ScreenVerifier, _win32_click_exact

RISKY_KEYWORDS = (
    "delete", "remove permanently", "pay now", "place order", "confirm order",
    "checkout", "buy now", "transfer", "send money", "format", "shutdown",
    "ডিলিট", "মুছে ফেল", "পেমেন্ট", "অর্ডার কনফার্ম",
)


def _clean_reply(s: str) -> str:
    s = re.sub(r"[*_`#~>|]", "", s or "")
    return re.sub(r"\s+", " ", s).strip()


class UniversalGUIAgent:
    """
    Universal Closed-Loop Computer-Use Agent (Observe -> Decide 1 Action -> Execute -> Verify):
    কোনো নির্দিষ্ট ওয়েবসাইট বা অ্যাপের হার্ডকোড ছাড়াই যেকোনো Windows অ্যাপ ও ওয়েবসাইটে
    বহু-ধাপের কাজ স্ক্রিন দেখে নিজেই সম্পন্ন করে এবং ভুল হলে পরের ধাপে নিজেকে শোধরায়।
    """

    def __init__(self, vision_engine, client, get_vision_models_cb, callbacks: dict):
        self.vision = vision_engine
        self.client = client
        self.get_vision_models = get_vision_models_cb
        self.cb = callbacks

    def _ask_next_action(
        self,
        img,
        goal: str,
        step_num: int,
        max_steps: int,
        history: list[dict],
        active_title: str,
        cdp_ctx: str,
    ) -> tuple[dict, str, float, float]:
        send_img = img.convert("RGB").copy()
        send_img.thumbnail((1366, 1366))
        sw, sh = send_img.size

        buf = io.BytesIO()
        send_img.save(buf, format="JPEG", quality=85)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        hist_lines = []
        for h in history[-5:]:
            ch = "screen CHANGED" if h.get("changed") else "screen DID NOT CHANGE"
            hist_lines.append(
                f"- Step {h['step']}: {h['action']} ({h.get('thought', '')[:70]}) -> {ch}"
            )
        hist_text = "\n".join(hist_lines) if hist_lines else "(None yet — this is step 1)"

        stuck_warning = ""
        if len(history) >= 2 and (not history[-1].get("changed")) and (not history[-2].get("changed")):
            stuck_warning = (
                "\nWARNING: The last 2 actions did NOT change the screen! "
                "Do NOT repeat the same click. Either return action='done' if the target info is already visible, "
                "or try a clearly different action (scroll, Escape, or another control).\n"
            )

        vision_models = self.get_vision_models()
        last_err = None

        for m in vision_models:
            if not m or m in getattr(self.vision, "_dead_models", set()):
                continue

            is_qwen_vl = "qwen2.5-vl" in m.lower() or "qwen-2.5-vl" in m.lower()
            if is_qwen_vl:
                coord_rule = f"Coordinate system: exact PIXELS of this {sw}x{sh} image (x: 0..{sw}, y: 0..{sh})."
                ex_box = '"x_min": 210, "y_min": 140, "x_max": 480, "y_max": 290'
                scale_x, scale_y = float(sw), float(sh)
            else:
                coord_rule = "Coordinate system: normalized 0 to 1000 (x: 0..1000 left->right, y: 0..1000 top->bottom)."
                ex_box = '"x_min": 180, "y_min": 190, "x_max": 420, "y_max": 370'
                scale_x, scale_y = 1000.0, 1000.0

            prompt = (
                "You are JARVIS, a universal Windows 11 Computer-Use Agent with a built-in Bangla voice (TTS).\n"
                f"USER GOAL: {goal}\n"
                f"STEP: {step_num}/{max_steps}\n"
                f"ACTIVE WINDOW: {active_title}\n"
                + (f"{cdp_ctx}\n" if cdp_ctx else "")
                + f"PREVIOUS ACTIONS:\n{hist_text}\n"
                + stuck_warning
                + "\n"
                + coord_rule + "\n\n"
                "LOOK AT THE CURRENT SCREENSHOT and choose EXACTLY ONE next primitive action:\n"
                "Allowed actions:\n"
                f'1. click: {{"action":"click", "thought":"why", {ex_box}, "click_type":"left|double|right", "needs_confirm":false}}\n'
                f'2. type: {{"action":"type", "thought":"click input & type", {ex_box}, "text":"text to type", "clear_first":false, "press_enter":true, "needs_confirm":false}}\n'
                '   (If cursor is already in the right box, you may omit x_min..y_max)\n'
                '3. scroll: {"action":"scroll", "thought":"why", "direction":"down|up", "amount":600}\n'
                '4. hotkey: {"action":"hotkey", "thought":"why", "keys":["ctrl","s"]}\n'
                '5. press_key: {"action":"press_key", "thought":"why", "key":"enter|escape|tab|backspace|space|f5"}\n'
                '6. navigate: {"action":"navigate", "thought":"open URL in active browser tab", "url":"https://..."}\n'
                '7. wait: {"action":"wait", "thought":"wait for page/app to load", "sec":1.5}\n'
                '8. done: {"action":"done", "thought":"goal is visibly completed", "reply":"স্বাভাবিক কথ্য বাংলায় উত্তর বা পড়ে শোনানো বিষয়বস্তু (মার্কডাউন ছাড়া)"}\n'
                '9. fail: {"action":"fail", "thought":"why impossible", "reply":"স্বাভাবিক কথ্য বাংলায় কারণ"}\n\n'
                "CRITICAL RULES:\n"
                "- VOICE OUTPUT RULE: Whatever you write in done.reply IS AUTOMATICALLY SPOKEN ALOUD to the user! "
                "If the goal asks to read, read aloud, check, or summarize an email/message/page/document: "
                "as soon as the content is visibly open on screen, DO NOT select text, DO NOT press Ctrl+A, and DO NOT look for a read-aloud button! "
                "IMMEDIATELY return action='done' and write the actual sender, subject, and clear summary/content in natural spoken Bangla inside 'reply'.\n"
                "- Works for ANY website or desktop app. Dismiss blocking popups/cookie banners only if they block the goal.\n"
                "- For ordinal items in grids/lists (1st/2nd/3rd video/product/card/email/file): IGNORE top nav/header/filter pills/left sidebar unless requested; count main content Row 1 left-to-right, then Row 2.\n"
                "- Set needs_confirm=true before deleting files/messages, buying/paying, or sending irreversible forms.\n"
                "- Minimize steps to save cost: return action='done' the moment the goal is achieved.\n"
                "- Output ONLY valid JSON, no markdown or extra prose."
            )

            try:
                resp = self.client.chat.completions.create(
                    model=m,
                    timeout=18.0,
                    max_tokens=550,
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
                print(f"[JARVIS AGENT R{step_num}] Model={m} | Raw={raw[:200]}")
                parsed = self.vision._extract_json(raw)
                if parsed and parsed.get("action"):
                    return parsed, m, scale_x, scale_y
            except Exception as e:
                last_err = e
                err_s = str(e)
                print(f"[JARVIS AGENT MODEL ERR] {m}: {err_s[:150]}")
                if "404" in err_s or "no longer available" in err_s.lower():
                    self.vision._dead_models.add(m)
                continue

        if last_err:
            raise last_err
        return {}, "", 1000.0, 1000.0

    def _resolve_box_and_click(
        self,
        img,
        ans: dict,
        elements: list[dict],
        scale_x: float,
        scale_y: float,
        click_type: str = "left",
        caption: str = "",
    ) -> bool:
        x1 = y1 = x2 = y2 = None
        try:
            if all(k in ans for k in ("x_min", "y_min", "x_max", "y_max")):
                x1, y1, x2, y2 = float(ans["x_min"]), float(ans["y_min"]), float(ans["x_max"]), float(ans["y_max"])
            elif isinstance(ans.get("box_2d"), list) and len(ans["box_2d"]) == 4:
                b = [float(v) for v in ans["box_2d"]]
                y1, x1, y2, x2 = b[0], b[1], b[2], b[3]
        except Exception:
            x1 = None

        if x1 is None:
            return False

        if scale_x == 1000.0 and (max(x1, x2) > 1005.0 or max(y1, y2) > 1005.0):
            tmp = img.copy()
            tmp.thumbnail((1366, 1366))
            scale_x, scale_y = float(tmp.width), float(tmp.height)

        lx1 = max(0.0, min(1.0, min(x1, x2) / scale_x)) * img.width
        ly1 = max(0.0, min(1.0, min(y1, y2) / scale_y)) * img.height
        lx2 = max(0.0, min(1.0, max(x1, x2) / scale_x)) * img.width
        ly2 = max(0.0, min(1.0, max(y1, y2) / scale_y)) * img.height

        llm_box = (lx1, ly1, lx2, ly2)
        cx, cy, snapped_box = self.vision._snap_with_omniparser(img, llm_box, elements)
        self.vision._save_debug_visual(img, llm_box, snapped_box, cx, cy, caption=caption)

        norm_x = cx / max(1.0, float(img.width))
        norm_y = cy / max(1.0, float(img.height))
        print(
            f"[JARVIS AGENT CLICK] Snap={'YES' if snapped_box else 'CENTER'} | "
            f"Norm=({norm_x:.3f},{norm_y:.3f}) | {caption[:70]}"
        )
        return _win32_click_exact(norm_x, norm_y, click_type=click_type)

    def run(self, goal: str, sid: int, abort_ev: threading.Event, max_steps: int = 8) -> tuple[bool, str]:
        if self.client is None:
            return False, "ভিশন এজেন্টের জন্য API Key পাওয়া যায়নি।"

        history: list[dict] = []
        capped_steps = max(2, min(10, int(max_steps or 8)))

        for step_num in range(1, capped_steps + 1):
            if not self.cb["is_current"](sid, abort_ev):
                return False, "কাজটি বাতিল করা হয়েছে।"

            self.cb["badge"](f"AGENT {step_num}/{capped_steps} 👁️")
            self.cb["subtitle"](f"ধাপ {step_num}: স্ক্রিন দেখে পরের কাজ ঠিক করছি...")

            img = self.cb["capture_screen"]()
            elements = self.vision.detect_elements(img)
            active_title = pc_agent.focus_tracker.get_active_title()
            cdp_ctx = cdp.get_page_context()
            if cdp_ctx:
                dom_hint = cdp.get_visible_dom_summary(max_items=18)
                if dom_hint:
                    cdp_ctx = f"{cdp_ctx}\n{dom_hint}"

            try:
                ans, _, scale_x, scale_y = self._ask_next_action(
                    img=img,
                    goal=goal,
                    step_num=step_num,
                    max_steps=capped_steps,
                    history=history,
                    active_title=active_title,
                    cdp_ctx=cdp_ctx,
                )
            except Exception as e:
                return False, f"ভিশন এজেন্টে সমস্যা হয়েছে: {str(e)[:70]}"

            act = str(ans.get("action", "")).strip().lower()
            thought = str(ans.get("thought", "")).strip()

            if not act:
                return False, "স্ক্রিন দেখে পরের ধাপ নির্ধারণ করা যায়নি।"

            if act == "done":
                reply = _clean_reply(str(ans.get("reply", ""))) or "কাজটি পুরোপুরি সম্পন্ন করে দিয়েছি।"
                return True, reply

            if act == "fail":
                reply = _clean_reply(str(ans.get("reply", ""))) or "স্ক্রিনে কাজটি সম্পন্ন করা সম্ভব হয়নি।"
                return False, reply

            # ঝুঁকিপূর্ণ অ্যাকশনে ইউজারের অনুমতি যাচাই
            needs_confirm = bool(ans.get("needs_confirm", False))
            low_check = f"{thought} {ans.get('text', '')}".lower()
            if not needs_confirm and any(rk in low_check for rk in RISKY_KEYWORDS):
                needs_confirm = True
            if act == "hotkey" and set(str(k).lower() for k in (ans.get("keys") or [])) == {"alt", "f4"}:
                needs_confirm = True

            if needs_confirm:
                if not self.cb["ask_confirm"](f"আমি কি এটা করব: {thought[:55]}?", sid):
                    return False, "তোমার অনুমতি না থাকায় কাজটি থামিয়ে দিয়েছি।"

            before_fp = ScreenVerifier.snapshot()
            executed = False

            if act == "click":
                ct = str(ans.get("click_type", "left")).lower()
                executed = self._resolve_box_and_click(
                    img, ans, elements, scale_x, scale_y, click_type=ct, caption=f"Step {step_num}: {thought}"
                )

            elif act == "type":
                txt = str(ans.get("text", ""))
                has_box = all(k in ans for k in ("x_min", "y_min", "x_max", "y_max")) or bool(ans.get("box_2d"))
                if has_box:
                    self._resolve_box_and_click(
                        img, ans, elements, scale_x, scale_y, click_type="left", caption=f"Type {step_num}: {thought}"
                    )
                    time.sleep(0.22)
                if bool(ans.get("clear_first", False)):
                    pyautogui.hotkey("ctrl", "a")
                    time.sleep(0.05)
                    pyautogui.press("backspace")
                    time.sleep(0.05)
                if txt:
                    pc_agent.set_windows_clipboard(txt)
                    time.sleep(0.06)
                    pyautogui.hotkey("ctrl", "v")
                if bool(ans.get("press_enter", False)):
                    time.sleep(0.10)
                    pyautogui.press("enter")
                executed = True

            elif act == "scroll":
                direction = str(ans.get("direction", "down")).lower()
                amt = abs(int(ans.get("amount", 600) or 600))
                signed = -amt if direction == "down" else amt
                pc_agent.scroll_target(max(-2000, min(2000, signed)))
                executed = True

            elif act == "hotkey":
                keys = [str(k).strip().lower() for k in (ans.get("keys") or []) if k]
                if keys:
                    pc_agent.send_hotkey_to_target(*keys)
                    executed = True

            elif act == "press_key":
                key = str(ans.get("key", "")).strip().lower()
                if key:
                    pc_agent.press_key_on_target(key)
                    executed = True

            elif act == "navigate":
                url = str(ans.get("url", "")).strip()
                if url:
                    ok_nav, _ = browser_engine.open_url_smart_reusing_tab(url, force_same_tab=True)
                    executed = ok_nav

            elif act == "wait":
                sec = min(max(float(ans.get("sec", 1.2) or 1.2), 0.3), 4.0)
                time.sleep(sec)
                executed = True

            changed = ScreenVerifier.wait_for_change(before_fp, timeout=2.2, min_wait=0.25) if executed else False
            history.append({
                "step": step_num,
                "action": act,
                "thought": thought,
                "changed": changed,
            })

        return True, "কাজটির প্রধান ধাপগুলো এগিয়ে দিয়েছি—একবার স্ক্রিন দেখে জানাও আর কিছু লাগবে কি না।"