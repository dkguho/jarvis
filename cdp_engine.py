import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

try:
    import websocket
except ImportError:
    websocket = None

BASE_DIR = Path(__file__).resolve().parent


class ChromeCDPEngine:
    """
    Universal Chrome DevTools Protocol (CDP) Engine:
    যেকোনো ওয়েবসাইটের (YouTube, Netflix, Facebook, Udemy, Coursera, Vimeo, Drive ইত্যাদি)
    আসল HTML5 <video> কন্ট্রোল, সেম-ট্যাব নেভিগেশন ও লাইভ পেজ কনটেক্সট দেয়।
    CDP চালু না থাকলে নীরবে False ফেরত দেয়, যাতে Vision + Keyboard ব্যাকআপ নির্বিঘ্নে চলে।
    """

    def __init__(self, port: int = 9222):
        self.port = port
        self.base_url = f"http://127.0.0.1:{port}"
        self._last_check_ts = 0.0
        self._last_ok = False

    def _list_pages(self, timeout: float = 0.45) -> list[dict]:
        try:
            r = httpx.get(f"{self.base_url}/json/list", timeout=timeout)
            if r.status_code != 200:
                return []
            items = r.json()
            pages = [
                t for t in items
                if isinstance(t, dict)
                and t.get("type") == "page"
                and t.get("webSocketDebuggerUrl")
                and not str(t.get("url", "")).startswith(("devtools://", "chrome-extension://"))
            ]
            return pages
        except Exception:
            return []

    def is_available(self, force: bool = False) -> bool:
        if websocket is None:
            return False
        now = time.monotonic()
        if not force and (now - self._last_check_ts) < 1.8:
            return self._last_ok
        self._last_check_ts = now
        self._last_ok = bool(self._list_pages(timeout=0.35))
        return self._last_ok

    def _active_page(self) -> dict | None:
        pages = self._list_pages(timeout=0.6)
        return pages[0] if pages else None

    def _find_page_by_domain(self, url: str) -> dict | None:
        try:
            host = (urlparse(url).netloc or "").lower().replace("www.", "")
        except Exception:
            host = ""
        if not host:
            return None
        for p in self._list_pages(timeout=0.6):
            phost = (urlparse(str(p.get("url", ""))).netloc or "").lower().replace("www.", "")
            if phost == host or phost.endswith("." + host) or host.endswith("." + phost):
                return p
        return None

    def _send_cdp(self, ws_url: str, method: str, params: dict | None = None, timeout: float = 3.5) -> dict:
        if websocket is None:
            return {}
        ws = None
        try:
            ws = websocket.create_connection(ws_url, timeout=timeout, suppress_origin=True)
            req_id = 1
            payload = {"id": req_id, "method": method, "params": params or {}}
            ws.send(json.dumps(payload))
            t_end = time.monotonic() + timeout
            while time.monotonic() < t_end:
                raw = ws.recv()
                msg = json.loads(raw)
                if msg.get("id") == req_id:
                    return msg
            return {}
        except Exception as e:
            print(f"[JARVIS CDP ERR] {method}: {e}")
            return {}
        finally:
            if ws is not None:
                try:
                    ws.close()
                except Exception:
                    pass

    def eval_js(self, expr: str, ws_url: str = "", user_gesture: bool = True):
        if not ws_url:
            page = self._active_page()
            if not page:
                return None
            ws_url = page["webSocketDebuggerUrl"]

        res = self._send_cdp(
            ws_url,
            "Runtime.evaluate",
            {
                "expression": expr,
                "returnByValue": True,
                "awaitPromise": True,
                "userGesture": user_gesture,
            },
        )
        return (((res.get("result") or {}).get("result") or {}).get("value"))

    def navigate(self, url: str, match_domain: bool = False) -> tuple[bool, str]:
        if not self.is_available():
            return False, ""
        page = self._find_page_by_domain(url) if match_domain else self._active_page()
        if not page:
            return False, ""
        ws_url = page["webSocketDebuggerUrl"]
        self._send_cdp(ws_url, "Page.bringToFront")
        res = self._send_cdp(ws_url, "Page.navigate", {"url": url})
        if res and not res.get("error"):
            print(f"[JARVIS CDP] Navigated directly -> {url[:80]}")
            return True, "ব্রাউজার ট্যাবেই পেজটি লোড করে দিয়েছি।"
        return False, ""

    def get_page_context(self) -> str:
        """সক্রিয় Chrome ট্যাবের URL, টাইটেল এবং কোনো ভিডিও চললে তার সময় AI Brain-কে জানায়।"""
        if not self.is_available():
            return ""
        page = self._active_page()
        if not page:
            return ""
        url = str(page.get("url", ""))[:110]
        title = str(page.get("title", ""))[:65]
        info = self.eval_js(
            """(() => {
                const collect = (doc) => {
                    let list = Array.from(doc.querySelectorAll('video'));
                    for (const f of doc.querySelectorAll('iframe')) {
                        try { if (f.contentDocument) list = list.concat(Array.from(f.contentDocument.querySelectorAll('video'))); } catch(e) {}
                    }
                    return list;
                };
                const vids = collect(document).filter(v => v.readyState > 0 || v.duration > 0);
                if (!vids.length) return null;
                vids.sort((a,b) => ((!a.paused?1:0) - (!b.paused?1:0)) || ((b.clientWidth*b.clientHeight) - (a.clientWidth*a.clientHeight)));
                const v = vids[0];
                return {cur: Math.floor(v.currentTime||0), dur: Math.floor(v.duration||0), paused: !!v.paused, rate: v.playbackRate||1};
            })()""",
            ws_url=page["webSocketDebuggerUrl"],
            user_gesture=False,
        )
        line = f"- Chrome CDP অ্যাক্টিভ ট্যাব: {title} ({url})"
        if isinstance(info, dict) and info.get("dur", 0) > 0:
            cm, cs = divmod(int(info["cur"]), 60)
            dm, ds = divmod(int(info["dur"]), 60)
            st = "পজ" if info.get("paused") else "চলছে"
            line += f" | ভিডিও {st}: {cm}:{cs:02d}/{dm}:{ds:02d} (স্পিড {info.get('rate', 1)}x)"
        return line

    def get_visible_dom_summary(self, max_items: int = 24) -> str:
        """বর্তমান ওয়েবপেজের দৃশ্যমান বাটন/ইনপুট/লিঙ্কের সংক্ষিপ্ত তালিকা দেয় (যেকোনো সাইটে কাজ করে)।"""
        if not self.is_available():
            return ""
        page = self._active_page()
        if not page:
            return ""
        items = self.eval_js(
            f"""(() => {{
                const out = [];
                const sel = 'button, a[href], input, textarea, [role="button"], [contenteditable="true"]';
                for (const el of document.querySelectorAll(sel)) {{
                    if (out.length >= {int(max_items)}) break;
                    const r = el.getBoundingClientRect();
                    if (r.width < 12 || r.height < 12 || r.bottom < 0 || r.top > window.innerHeight || r.right < 0 || r.left > window.innerWidth) continue;
                    const label = (el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.innerText || el.value || '').replace(/\\s+/g,' ').trim();
                    if (!label) continue;
                    out.push(el.tagName.toLowerCase() + ': ' + label.slice(0, 38));
                }}
                return out;
            }})()""",
            ws_url=page["webSocketDebuggerUrl"],
            user_gesture=False,
        )
        if isinstance(items, list) and items:
            return "Visible web controls: " + " | ".join(items[:max_items])
        return ""

    def control_html5_media(
        self,
        cmd: str,
        seconds: int = 5,
        timestamp_sec: int | None = None,
        percent: int | None = None,
    ) -> tuple[bool, str]:
        """
        পৃথিবীর যেকোনো ওয়েবসাইটের HTML5 <video>/<audio> প্লেয়ারে (YouTube, Netflix, Facebook,
        Udemy, Coursera, Vimeo, Google Drive ইত্যাদি) পেজ রিলোড না করেই ১০০% নিখুঁত কন্ট্রোল চালায়।
        """
        if not self.is_available():
            return False, ""
        page = self._active_page()
        if not page:
            return False, ""

        c = (cmd or "").strip().lower()
        sec = max(1, min(3600, int(seconds or 5)))
        ts_val = -1 if timestamp_sec is None else max(0, int(timestamp_sec))
        pct_val = -1 if percent is None else max(0, min(100, int(percent)))

        js = f"""(() => {{
            const collect = (doc) => {{
                let list = Array.from(doc.querySelectorAll('video, audio'));
                for (const f of doc.querySelectorAll('iframe')) {{
                    try {{ if (f.contentDocument) list = list.concat(Array.from(f.contentDocument.querySelectorAll('video, audio'))); }} catch(e) {{}}
                }}
                return list;
            }};
            const all = collect(document).filter(el => el.readyState > 0 || el.duration > 0 || el.clientWidth > 80);
            if (!all.length) return {{ok: false, reason: 'no_media'}};
            all.sort((a, b) => {{
                const pa = a.paused ? 0 : 1, pb = b.paused ? 0 : 1;
                if (pb !== pa) return pb - pa;
                return (b.clientWidth * b.clientHeight) - (a.clientWidth * a.clientHeight);
            }});
            const v = all[0];
            const cmd = {json.dumps(c)};
            const sec = {sec};
            const ts = {ts_val};
            const pct = {pct_val};
            const dur = isFinite(v.duration) && v.duration > 0 ? v.duration : 1e9;

            if (cmd === 'forward') {{
                v.currentTime = Math.min(dur, (v.currentTime || 0) + sec);
                return {{ok: true, cur: Math.floor(v.currentTime), msg: 'forward'}};
            }}
            if (cmd === 'backward') {{
                v.currentTime = Math.max(0, (v.currentTime || 0) - sec);
                return {{ok: true, cur: Math.floor(v.currentTime), msg: 'backward'}};
            }}
            if (cmd === 'seek_abs' && ts >= 0) {{
                v.currentTime = Math.min(dur, ts);
                return {{ok: true, cur: Math.floor(v.currentTime), msg: 'seek_abs'}};
            }}
            if (cmd === 'percent' && pct >= 0 && dur < 1e8) {{
                v.currentTime = (dur * pct) / 100.0;
                return {{ok: true, cur: Math.floor(v.currentTime), msg: 'percent'}};
            }}
            if (cmd === 'restart') {{
                v.currentTime = 0;
                return {{ok: true, cur: 0, msg: 'restart'}};
            }}
            if (cmd === 'play_pause') {{
                if (v.paused) {{ v.play(); return {{ok: true, msg: 'played'}}; }}
                else {{ v.pause(); return {{ok: true, msg: 'paused'}}; }}
            }}
            if (cmd === 'mute') {{
                v.muted = !v.muted;
                return {{ok: true, muted: v.muted, msg: 'mute'}};
            }}
            if (cmd === 'speed_up') {{
                v.playbackRate = Math.min(4.0, Math.round((v.playbackRate + 0.25) * 100) / 100);
                return {{ok: true, rate: v.playbackRate, msg: 'speed'}};
            }}
            if (cmd === 'speed_down') {{
                v.playbackRate = Math.max(0.25, Math.round((v.playbackRate - 0.25) * 100) / 100);
                return {{ok: true, rate: v.playbackRate, msg: 'speed'}};
            }}
            if (cmd === 'captions') {{
                const tracks = v.textTracks || [];
                if (tracks.length > 0) {{
                    const anyOn = Array.from(tracks).some(t => t.mode === 'showing');
                    for (let i = 0; i < tracks.length; i++) tracks[i].mode = (!anyOn && i === 0) ? 'showing' : 'disabled';
                    return {{ok: true, msg: 'captions'}};
                }}
                return {{ok: false, reason: 'no_tracks'}};
            }}
            if (cmd === 'fullscreen') {{
                if (document.fullscreenElement) {{
                    document.exitFullscreen();
                }} else if (v.requestFullscreen) {{
                    v.requestFullscreen();
                }}
                return {{ok: true, msg: 'fullscreen'}};
            }}
            return {{ok: false, reason: 'unsupported'}};
        }})()"""

        res = self.eval_js(js, ws_url=page["webSocketDebuggerUrl"], user_gesture=True)
        if not isinstance(res, dict) or not res.get("ok"):
            return False, ""

        msg_code = res.get("msg", "")
        if msg_code == "forward":
            return True, f"ভিডিও {sec} সেকেন্ড সামনে নিয়ে গেছি।"
        if msg_code == "backward":
            return True, f"ভিডিও {sec} সেকেন্ড পেছনে নিয়ে গেছি।"
        if msg_code == "seek_abs":
            cur = int(res.get("cur", ts_val))
            hh, rem = divmod(cur, 3600)
            mm, ss = divmod(rem, 60)
            lbl = f"{hh}:{mm:02d}:{ss:02d}" if hh else f"{mm}:{ss:02d}"
            return True, f"পেজ রিলোড ছাড়াই ভিডিওটা ঠিক {lbl}-এ নিয়ে গেছি।"
        if msg_code == "percent":
            return True, f"ভিডিওর {pct_val}% জায়গায় চলে গেছি।"
        if msg_code == "restart":
            return True, "ভিডিওর একদম শুরুতে নিয়ে গেছি।"
        if msg_code == "played":
            return True, "ভিডিও প্লে করেছি।"
        if msg_code == "paused":
            return True, "ভিডিও পজ করেছি।"
        if msg_code == "mute":
            return True, "ভিডিও মিউট করেছি।" if res.get("muted") else "ভিডিও আনমিউট করেছি।"
        if msg_code == "speed":
            return True, f"প্লেব্যাক স্পিড {res.get('rate', 1)}x করে দিয়েছি।"
        if msg_code == "captions":
            return True, "সাবটাইটেল টগল করে দিয়েছি।"
        if msg_code == "fullscreen":
            return True, "ফুলস্ক্রিন টগল করে দিয়েছি।"
        return True, "ভিডিও কন্ট্রোল হয়ে গেছে।"

    def launch_debug_chrome(self, url: str = "") -> tuple[bool, str]:
        """JARVIS-এর জন্য আলাদা ডেডিকেটেড প্রোফাইলে CDP-সক্ষম Chrome চালু করে।"""
        if self.is_available(force=True):
            if url:
                self.navigate(url, match_domain=False)
            return True, "JARVIS CDP Chrome আগে থেকেই চালু আছে।"

        chrome_candidates = [
            shutil.which("chrome"),
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        ]
        exe = next((p for p in chrome_candidates if p and os.path.exists(p)), None)
        if not exe:
            return False, "পিসিতে Google Chrome খুঁজে পাইনি।"

        profile_dir = BASE_DIR / "chrome_cdp_profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            exe,
            f"--remote-debugging-port={self.port}",
            "--remote-allow-origins=*",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if url:
            cmd.append(url)
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(15):
                time.sleep(0.25)
                if self.is_available(force=True):
                    return True, "Universal CDP মোডে Chrome চালু করে দিয়েছি—এখন যেকোনো সাইটে ফুল কন্ট্রোল চলবে।"
            return True, "CDP মোডে Chrome চালু হয়েছে।"
        except Exception as e:
            return False, f"CDP Chrome চালু করতে সমস্যা হয়েছে: {e}"


cdp = ChromeCDPEngine(port=9222)