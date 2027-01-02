try:
    import jarvis_cache_manager
except Exception:
    jarvis_cache_manager = None

import concurrent.futures
import atexit
try:
    import runtime_verifier
except Exception:
    runtime_verifier = None

try:
    import credit_tracker
except Exception:
    credit_tracker = None

try:
    import jarvis_fx
except Exception:
    jarvis_fx = None

import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import webbrowser
from pathlib import Path

import httpx
import requests
from openai import OpenAI

import web_architect as wa
import web_modules as wm

WIN_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

HIGH_QUALITY_WORDS = (
    "high", "best", "good", "pro", "premium", "max", "top", "excellent", "great",
    "হাই", "বেস্ট", "ভালো", "ভাল", "সেরা", "উচ্চ", "প্রিমিয়াম", "প্রিমিয়াম", "দারুণ",
)


def normalize_quality(quality: str) -> str:
    q = (quality or "").strip().lower()
    if any(w in q for w in HIGH_QUALITY_WORDS):
        return "high"
    return "medium"


class WebBuilder:
    """JARVIS V4.5 মাল্টি-পেজ ওয়েবসাইট বিল্ডার (ক্রেডিট-সেভার মডেল রাউটিং + জিরো-এম্পটি ডেটা + প্রিমিয়াম UI + লাইভ এডিট)।"""

    def __init__(self, callbacks: dict | None = None):
        self.cb = callbacks or {}
        self.api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()

        # লজিক কাজ (প্ল্যান/ব্যাকএন্ড/১ম ডিবাগ) সস্তা কিন্তু নিখুঁত মডেলে -> ৬০%+ ক্রেডিট বাঁচবে
        self.logic_model = os.environ.get("OPENROUTER_CODING_MODEL_LOGIC", "qwen/qwen3-coder-next").strip()
        self.medium_model = os.environ.get("OPENROUTER_CODING_MODEL_MEDIUM", "openai/gpt-5.1-codex-mini").strip()
        self.medium_fallback = os.environ.get("OPENROUTER_CODING_FALLBACK_MEDIUM", "qwen/qwen3-coder-next").strip()
        self.high_model = os.environ.get("OPENROUTER_CODING_MODEL_HIGH", "deepseek/deepseek-v4-pro").strip()
        self.high_fallback = os.environ.get("OPENROUTER_CODING_FALLBACK_HIGH", "openai/gpt-5.1-codex-mini").strip()
        self.general_fallback = os.environ.get("OPENROUTER_MODEL", "deepseek/deepseek-v4.1-flash").strip()

        self.pexels_api_key = os.environ.get("PEXELS_API_KEY", "").strip()

        custom_dir = os.environ.get("JARVIS_WEBSITES_DIR", "").strip()
        self.websites_dir = (
            Path(custom_dir).expanduser()
            if custom_dir
            else (Path.home() / "Desktop" / "JARVIS_Websites")
        )
        self._running_procs: list[subprocess.Popen] = []
        self._last_finish_reason: str = ""
        self.active_project_dir: Path | None = None
        self.active_front_port: int = 0
        self.active_back_port: int = 0

        self.client = None
        if self.api_key and len(self.api_key) > 12:
            self.client = OpenAI(
                base_url="https://openrouter.ai/api/v1",
                api_key=self.api_key,
                http_client=httpx.Client(timeout=130.0),
                timeout=130.0,
                max_retries=1,
                default_headers={
                    "HTTP-Referer": "http://localhost",
                    "X-Title": "JARVIS WebBuilder V4.5",
                },
            )
        atexit.register(self._stop_previous_servers)

    def get_models_for_quality(self, quality: str = "medium", role: str = "ui") -> tuple[str, list[str]]:
        tier = normalize_quality(quality)
        if role == "logic":
            # প্ল্যান, ব্যাকএন্ড আর ১ম চেষ্টার ডিবাগ: দ্রুত ও খুব কম খরচের নির্ভুল কোডার
            raw_list = [self.logic_model, self.medium_model, self.high_model, self.general_fallback]
        elif tier == "high":
            raw_list = [self.high_model, self.high_fallback, self.medium_model, self.logic_model]
        else:
            raw_list = [self.medium_model, self.medium_fallback, self.logic_model, self.general_fallback]

        unique = []
        for m in raw_list:
            if m and m not in unique:
                unique.append(m)
        return tier, unique

    # ---- HUD ও স্ট্যাটাস হেল্পার ----
    def _badge(self, text: str):
        fn = self.cb.get("badge")
        if callable(fn):
            try:
                fn(text)
            except Exception:
                pass

    def _subtitle(self, text: str):
        if jarvis_fx is not None:
            try:
                jarvis_fx.code_step(text)
            except Exception:
                pass
        fn = self.cb.get("subtitle")
        if callable(fn):
            try:
                fn(text)
            except Exception:
                pass
        print(f"[WEB_BUILDER V4] {text}")

    def _is_alive(self, sid: int | None = None, abort_ev: threading.Event | None = None) -> bool:
        if abort_ev is not None and abort_ev.is_set():
            return False
        fn = self.cb.get("is_current")
        if callable(fn) and sid is not None:
            try:
                return bool(fn(sid, abort_ev))
            except Exception:
                return True
        return True

    # ---- সিস্টেম কমান্ড ও Node চেকার ----
    def _resolve_tool(self, tool_name: str) -> str | None:
        if os.name == "nt":
            return (
                shutil.which(f"{tool_name}.cmd")
                or shutil.which(f"{tool_name}.exe")
                or shutil.which(tool_name)
            )
        return shutil.which(tool_name)

    def _run_cmd(self, args: list[str], cwd: Path | None = None, timeout: int = 180) -> tuple[bool, str]:
        if not args:
            return False, "Empty command"
        resolved = self._resolve_tool(args[0]) or args[0]
        cmd = [resolved, *args[1:]]
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(cwd) if cwd else None,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=WIN_NO_WINDOW if os.name == "nt" else 0,
            )
            out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
            return proc.returncode == 0, out.strip()
        except subprocess.TimeoutExpired:
            return False, f"কমান্ডটি {timeout} সেকেন্ডে শেষ হয়নি।"
        except Exception as e:
            return False, str(e)

    def _run_cmd_non_interactive(self, args: list[str], cwd: Path | None = None, timeout: int = 240) -> tuple[bool, str]:
        if not args:
            return False, "Empty command"
        resolved = self._resolve_tool(args[0]) or args[0]
        cmd = [resolved, *args[1:]]
        env = dict(os.environ)
        env["CI"] = "1"
        env["npm_config_yes"] = "true"
        env["NEXT_TELEMETRY_DISABLED"] = "1"
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(cwd) if cwd else None,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=WIN_NO_WINDOW if os.name == "nt" else 0,
            )
            out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
            return proc.returncode == 0, out.strip()
        except subprocess.TimeoutExpired:
            return False, f"কমান্ডটি {timeout} সেকেন্ডে শেষ হয়নি।"
        except Exception as e:
            return False, str(e)

    def check_node_toolchain(self) -> tuple[bool, str]:
        missing = [t for t in ("node", "npm", "npx") if not self._resolve_tool(t)]
        if missing:
            miss_txt = ", ".join(missing)
            return False, f"তোমার পিসিতে {miss_txt} পাওয়া যায়নি। nodejs.org থেকে Node.js 22 LTS ইনস্টল করো।"

        ok, ver_out = self._run_cmd(["node", "-v"], timeout=15)
        if not ok:
            return False, "Node.js ভার্সন চেক করা যায়নি।"

        m = re.search(r"v(\d+)\.(\d+)", ver_out)
        if m:
            major, minor = int(m.group(1)), int(m.group(2))
            if (major, minor) < (22, 5):
                return False, f"Node.js {ver_out.strip()} পুরোনো—SQLite এর জন্য 22.5 বা তার ওপরের ভার্সন লাগবে।"
        return True, ver_out.strip()

    # ---- ডায়নামিক খালি পোর্ট ----
    def _is_port_busy(self, port: int) -> bool:
        for host in ("127.0.0.1", "::1"):
            try:
                with socket.create_connection((host, port), timeout=0.25):
                    return True
            except OSError:
                pass
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("127.0.0.1", port))
            return False
        except OSError:
            return True

    def _pick_free_port(self, preferred: int = 0, default_start: int = 3000, exclude: set[int] | None = None) -> tuple[int, bool]:
        blocked = exclude or set()
        valid_pref = preferred if 1024 <= preferred <= 65000 else 0
        start = valid_pref or default_start

        for p in range(start, min(start + 80, 65500)):
            if p in blocked:
                continue
            if not self._is_port_busy(p):
                return p, bool(valid_pref and p != valid_pref)

        raise RuntimeError(f"{start}-এর আশেপাশে কোনো খালি পোর্ট পাওয়া যায়নি।")

    # ---- OpenRouter কোডিং কল (Smart Role Routing + Low Reasoning) ----
    def _call_coding_llm(
        self,
        system_prompt: str,
        user_prompt: str,
        quality: str = "medium",
        role: str = "ui",
        max_tokens: int = 14000,
        expect_json: bool = False,
        temperature: float = 0.3,
    ) -> str:
        if self.client is None:
            raise RuntimeError(".env ফাইলে সঠিক OPENROUTER_API_KEY পাওয়া যায়নি।")

        if credit_tracker is not None:
            over, spent, limit = credit_tracker.is_over_budget()
            if over:
                raise RuntimeError(
                    f"দৈনিক ক্রেডিট লিমিট (${limit:.2f}) শেষ হয়ে গেছে (আজ খরচ: ${spent:.2f})। "
                    ".env-এ JARVIS_DAILY_BUDGET বাড়ালে আবার চলবে।"
                )

        tier, models = self.get_models_for_quality(quality, role=role)
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        last_err = None
        for m in models:
            try:
                print(f"[WEB_BUILDER LLM] role={role.upper()} | tier={tier.upper()} | model={m}")
                kwargs = {
                    "model": m,
                    "messages": messages,
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                    "timeout": 125.0,
                    "extra_body": {"reasoning": {"effort": "none" if expect_json else "low"}},
                }
                if expect_json:
                    kwargs["response_format"] = {"type": "json_object"}
                try:
                    resp = self.client.chat.completions.create(**kwargs)
                except Exception as inner_e:
                    err_l = str(inner_e).lower()
                    if any(k in err_l for k in ("400", "response_format", "json", "reasoning", "extra_body")):
                        kwargs.pop("response_format", None)
                        kwargs.pop("extra_body", None)
                        resp = self.client.chat.completions.create(**kwargs)
                    else:
                        raise
                if credit_tracker is not None:
                    try:
                        credit_tracker.record_usage(m, getattr(resp, "usage", None), tag=f"web_{role}")
                    except Exception:
                        pass
                choice = resp.choices[0]
                self._last_finish_reason = str(getattr(choice, "finish_reason", "") or "")
                content = (choice.message.content or "").strip()
                if self._last_finish_reason == "length":
                    print(f"[WEB_BUILDER WARN] Output hit max_tokens ({max_tokens}) on {m}!")
                if content:
                    if jarvis_fx is not None:
                        try:
                            jarvis_fx.stream_code(f"{role.upper()} // {m}", content)
                        except Exception:
                            pass
                    return content
            except Exception as e:
                last_err = e
                print(f"[WEB_BUILDER LLM ERR] {m}: {e}")
                if credit_tracker is not None:
                    ek, ebn = credit_tracker.classify_api_error(e)
                    if ek in ("no_credit", "auth", "offline", "budget") and ebn:
                        raise RuntimeError(ebn) from e
                    if ek == "rate_limit":
                        time.sleep(2.5)
                continue

        raise RuntimeError(f"AI কোডিং মডেল উত্তর দেয়নি: {last_err}")


    # ---- ধাপ ১: মাল্টি-পেজ ব্লুপ্রিন্ট প্ল্যানিং (সস্তা Logic মডেলে) ----
    def generate_plan(
        self,
        prompt: str,
        site_name: str = "",
        style_hint: str = "",
        language: str = "auto",
        quality: str = "medium",
        owner_context: str = "",
    ) -> dict:
        tier = normalize_quality(quality)
        self._badge(f"PLAN ({tier.upper()}) 📐")
        self._subtitle(f"{'হাই/বেস্ট' if tier == 'high' else 'মিডিয়াম'} কোয়ালিটিতে মাল্টি-পেজ প্ল্যান সাজাচ্ছি...")

        owner_block = (
            f"Owner Profile (from JARVIS memory — MUST use this real name & facts for personal sites):\n{owner_context[:800]}\n\n"
            if owner_context else ""
        )
        user_msg = (
            f"{owner_block}"
            f"User request: {prompt}\n"
            f"Preferred brand/site name (optional): {site_name or 'use Owner Profile name if personal site, else invent a realistic business brand'}\n"
            f"Style hints (optional): {style_hint or 'premium editorial aesthetic matching the domain'}\n"
            f"Language preference: {language}\n"
            "Plan exact pages, SQLite tables, API routes, rich unique seed summaries, and studio-grade image_slots."
        )
        raw = self._call_coding_llm(
            system_prompt=wa.PLAN_SYSTEM_PROMPT,
            user_prompt=user_msg,
            quality=tier,
            role="logic",
            max_tokens=8500,
            expect_json=True,
            temperature=0.4,
        )
        bp = wa.extract_json_object(raw)
        if not bp:
            print(f"[WEB_BUILDER PLAN RETRY] Logic model JSON incomplete (finish={self._last_finish_reason}). Retrying...")
            self._subtitle("প্ল্যানটি বড় ছিল, আবার গুছিয়ে বানাচ্ছি...")
            raw2 = self._call_coding_llm(
                system_prompt=wa.PLAN_SYSTEM_PROMPT,
                user_prompt=user_msg + "\nKeep each purpose and seed_summary short (1-2 sentences) so JSON completes cleanly.",
                quality=tier,
                role="ui",
                max_tokens=8500,
                expect_json=True,
                temperature=0.3,
            )
            bp = wa.extract_json_object(raw2)
        if not bp:
            raise RuntimeError("ওয়েবসাইটের প্ল্যান JSON তৈরি করা যায়নি।")

        brand = str(bp.get("brand_name") or site_name or "Studio Craft").strip()
        bp["brand_name"] = brand
        bp["slug"] = wa.slugify_name(str(bp.get("slug") or brand or prompt), fallback="jarvis-site")
        bp["language"] = str(bp.get("language") or "en").lower()
        if bp["language"] not in ("bn", "en"):
            bp["language"] = "bn" if re.search(r"[\u0980-\u09FF]", prompt + brand) else "en"

        bp["needs_photos"] = bool(bp.get("needs_photos", False))
        bp["quality_tier"] = tier

        palette = bp.get("palette") if isinstance(bp.get("palette"), dict) else {}
        bp["palette"] = {
            "bg": palette.get("bg") or "#FAF8F5",
            "surface": palette.get("surface") or "#FFFFFF",
            "surface_alt": palette.get("surface_alt") or "#F2EFE9",
            "ink": palette.get("ink") or "#18181B",
            "muted": palette.get("muted") or "#52525B",
            "accent": palette.get("accent") or "#0F766E",
            "accent_ink": palette.get("accent_ink") or "#FFFFFF",
            "border": palette.get("border") or "#E4DFD7",
        }

        fonts = bp.get("fonts") if isinstance(bp.get("fonts"), dict) else {}
        if bp["language"] == "bn":
            bp["fonts"] = {"display": "Hind_Siliguri", "body": "Hind_Siliguri"}
        else:
            bp["fonts"] = {
                "display": fonts.get("display") or "Fraunces",
                "body": fonts.get("body") or "Plus_Jakarta_Sans",
            }

        raw_pages = bp.get("pages") if isinstance(bp.get("pages"), list) else []
        clean_pages = []
        seen_routes = set()
        for pg in raw_pages[:4]:
            if not isinstance(pg, dict):
                continue
            route = str(pg.get("route") or "/").strip()
            if not route.startswith("/"):
                route = "/" + route
            if route != "/":
                slug_part = wa.slugify_name(route.strip("/"), fallback="page")
                route = f"/{slug_part}"
            if route in seen_routes:
                continue
            seen_routes.add(route)
            target_file = "app/page.js" if route == "/" else f"app/{route.strip('/')}/page.js"
            clean_pages.append({
                "route": route,
                "file": target_file,
                "nav_label": str(pg.get("nav_label") or ("হোম" if route == "/" and bp["language"] == "bn" else route.strip("/").title() or "Home")),
                "purpose": str(pg.get("purpose") or "Interactive page tailored to the project"),
            })

        if "/" not in seen_routes:
            clean_pages.insert(0, {
                "route": "/",
                "file": "app/page.js",
                "nav_label": "হোম" if bp["language"] == "bn" else "Home",
                "purpose": f"Main landing and interactive experience for {brand}",
            })
        bp["pages"] = clean_pages[:4]

        if not isinstance(bp.get("image_slots"), list):
            bp["image_slots"] = []

        # ম্যাপ ও ফোল্ডার গ্যালারি অটো-ডিটেকশন (যাতে AI ভুলে না যায়)
        raw_feats = bp.get("features") if isinstance(bp.get("features"), list) else []
        feats = [str(f).strip().lower() for f in raw_feats if f]
        low_p = (prompt or "").lower()
        if any(w in low_p for w in ("map", "ম্যাপ", "মানচিত্র", "সিরাজগঞ্জ", "sirajganj", "location map", "district")):
            if "map" not in feats:
                feats.append("map")
        if any(w in low_p for w in ("folder", "ফোল্ডার", "ফাইল এর মত", "ফাইলের মত", "album", "অ্যালবাম", "my photos", "আমার ছবি")):
            if "folder_gallery" not in feats:
                feats.append("folder_gallery")
        bp["features"] = list(dict.fromkeys(feats))

        map_cfg = bp.get("map_config") if isinstance(bp.get("map_config"), dict) else {}
        if "map" in bp["features"]:
            map_cfg["enabled"] = True
            if not map_cfg.get("center_lat"):
                map_cfg["center_lat"] = 23.8103
                map_cfg["center_lng"] = 90.4125
                map_cfg["zoom"] = 7
            if not map_cfg.get("pins") and ("সিরাজগঞ্জ" in low_p or "sirajganj" in low_p):
                map_cfg["pins"] = [{
                    "name": "সিরাজগঞ্জ" if bp["language"] == "bn" else "Sirajganj",
                    "note": "বাংলাদেশের প্রাণকেন্দ্র — যমুনা নদীর তীরে" if bp["language"] == "bn" else "Highlighted district on the Jamuna river",
                    "lat": 24.4534,
                    "lng": 89.7007,
                    "radius_km": 24,
                    "is_primary": 1,
                }]
        bp["map_config"] = map_cfg

        print(
            f"[WEB_BUILDER PLAN] Brand='{brand}' | Kind={bp.get('project_kind')} "
            f"| Pages={[p['route'] for p in bp['pages']]} | Photos={bp['needs_photos']}"
        )
        if owner_context:
            bp["owner_context"] = owner_context[:600]
        return bp

    # ---- ধাপ ২: নিজস্ব ব্যাকএন্ড তৈরি + SQLite থেকে আসল Seed Data ডাম্প ----
    def _wire_admin_routes_into_server(self, server_code: str) -> str:
        code = (server_code or "").strip()
        code = re.sub(r"express\.json\(\s*\)", 'express.json({ limit: "15mb" })', code)
        if "registerAdminRoutes" not in code:
            inject_line = '\nrequire("./admin_routes").registerAdminRoutes(app, require("./db").db);\n'
            m = re.search(r"app\.use\(express\.json\([^)]*\)\);?", code)
            if m:
                code = code[: m.end()] + inject_line + code[m.end() :]
            else:
                m2 = re.search(r"app\.use\(cors\([^)]*\)\);?", code)
                if m2:
                    code = code[: m2.end()] + inject_line + code[m2.end() :]
                else:
                    code = code + inject_line
        return code + "\n"

    def _dump_sqlite_seed_data(self, backend_dir: Path) -> tuple[bool, dict, str]:
        dump_script = (
            "const { db } = require('./db.js');"
            "const tables = db.prepare(\"SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'\").all();"
            "const out = {};"
            "for (const t of tables) { out[t.name] = db.prepare('SELECT * FROM \"' + t.name + '\" LIMIT 12').all(); }"
            "console.log('__SEED_JSON__' + JSON.stringify(out));"
        )
        ok, out = self._run_cmd(["node", "-e", dump_script], cwd=backend_dir, timeout=20)
        if not ok:
            return False, {}, out
        marker = "__SEED_JSON__"
        idx = out.find(marker)
        if idx == -1:
            return True, {}, ""
        try:
            data = json.loads(out[idx + len(marker):].strip().splitlines()[0])
            return True, (data if isinstance(data, dict) else {}), ""
        except Exception:
            return True, {}, ""

    def build_backend(
        self,
        project_dir: Path,
        blueprint: dict,
        images: dict[str, str],
        quality: str = "medium",
        sid: int | None = None,
        abort_ev: threading.Event | None = None,
    ) -> tuple[bool, str, str, dict]:
        if not self._is_alive(sid, abort_ev):
            return False, "কাজটি বাতিল করা হয়েছে।", "", {}

        self._badge("BACKEND ⚙️")
        self._subtitle("নিজস্ব Express 5 ও SQLite ব্যাকএন্ড লিখছি...")

        backend_dir = project_dir / "backend"
        backend_dir.mkdir(parents=True, exist_ok=True)

        pkg = {
            "name": f"{blueprint['slug']}-backend",
            "version": "1.0.0",
            "private": True,
            "type": "commonjs",
            "main": "server.js",
            "scripts": {"start": "node server.js"},
            "dependencies": {"express": "^5.1.0", "cors": "^2.8.5"},
        }
        (backend_dir / "package.json").write_text(json.dumps(pkg, indent=2), encoding="utf-8")

        user_prompt = (
            f"Project Blueprint:\n{json.dumps(blueprint, ensure_ascii=False, indent=2)}\n\n"
            f"Available Images Map (assign these real URLs in seed rows when needs_photos is true):\n{json.dumps(images, ensure_ascii=False, indent=2)}\n\n"
            "Write complete, bug-free `backend/db.js` and `backend/server.js` using ===FILE: ...=== markers."
        )

        raw = self._call_coding_llm(
            system_prompt=wa.BACKEND_FILEBLOCK_PROMPT,
            user_prompt=user_prompt,
            quality=quality,
            role="logic",
            max_tokens=10000,
            expect_json=False,
            temperature=0.2,
        )
        parsed = wa.parse_file_blocks(raw)

        db_code = next((v for k, v in parsed.items() if k.lower().endswith("db.js")), "")
        server_code = next((v for k, v in parsed.items() if k.lower().endswith("server.js")), "")

        if not db_code:
            self._subtitle("db.js আলাদা করে তৈরি করছি...")
            raw_db = self._call_coding_llm(
                system_prompt=wa.BACKEND_FILEBLOCK_PROMPT,
                user_prompt=(
                    f"Blueprint:\n{json.dumps(blueprint, ensure_ascii=False, indent=2)}\n\n"
                    f"Images:\n{json.dumps(images, ensure_ascii=False, indent=2)}\n\n"
                    "Write ONLY `backend/db.js` (pure CommonJS using node:sqlite)."
                ),
                quality=quality,
                role="logic",
                max_tokens=5000,
                expect_json=False,
                temperature=0.15,
            )
            p_db = wa.parse_file_blocks(raw_db)
            db_code = next((v for k, v in p_db.items() if k.lower().endswith("db.js")), "") or wa.sanitize_code_for_path("backend/db.js", raw_db)

        if not server_code:
            self._subtitle("server.js আলাদা করে তৈরি করছি...")
            raw_srv = self._call_coding_llm(
                system_prompt=wa.BACKEND_FILEBLOCK_PROMPT,
                user_prompt=(
                    f"Blueprint:\n{json.dumps(blueprint, ensure_ascii=False, indent=2)}\n\n"
                    f"Already created backend/db.js:\n{db_code[:4500]}\n\n"
                    "Write ONLY `backend/server.js` (pure CommonJS Express 5 matching db.js)."
                ),
                quality=quality,
                role="logic",
                max_tokens=6000,
                expect_json=False,
                temperature=0.15,
            )
            p_srv = wa.parse_file_blocks(raw_srv)
            server_code = next((v for k, v in p_srv.items() if k.lower().endswith("server.js")), "") or wa.sanitize_code_for_path("backend/server.js", raw_srv)

        if not db_code.strip() or not server_code.strip():
            return False, "ব্যাকএন্ডের db.js বা server.js তৈরি করা যায়নি।", "", {}

        admin_routes_path = backend_dir / "admin_routes.js"
        admin_routes_path.write_text(
            wm.get_admin_routes_js(blueprint, images, blueprint.get("map_config")),
            encoding="utf-8",
        )
        server_code = self._wire_admin_routes_into_server(server_code)

        db_path = backend_dir / "db.js"
        server_path = backend_dir / "server.js"
        db_path.write_text(db_code, encoding="utf-8")
        server_path.write_text(server_code, encoding="utf-8")

        if not self._is_alive(sid, abort_ev):
            return False, "কাজটি বাতিল করা হয়েছে।", "", {}

        be_needed = ["express", "cors"]
        try:
            _be_pkg = json.loads((backend_dir / "package.json").read_text(encoding="utf-8"))
            be_needed = list((_be_pkg.get("dependencies") or {}).keys()) or be_needed
        except Exception:
            pass

        be_cached = False
        if jarvis_cache_manager is not None and jarvis_cache_manager.seed_backend_from_cache(backend_dir):
            be_missing = jarvis_cache_manager.get_missing_packages(backend_dir, be_needed)
            if not be_missing:
                be_cached = True
                self._subtitle("লোকাল ক্যাশ থেকে ১ সেকেন্ডে ব্যাকএন্ড প্যাকেজ রেডি করেছি ⚡")
            else:
                self._subtitle(f"ব্যাকএন্ডের বাড়তি প্যাকেজ ইনস্টল করছি ({', '.join(be_missing)})...")
                ok_npm, npm_out = self._run_cmd(["npm", "install", "--no-audit", "--no-fund"], cwd=backend_dir, timeout=180)
                if not ok_npm:
                    return False, f"ব্যাকএন্ড npm install ব্যর্থ হয়েছে: {npm_out[-180:]}", "", {}
                be_cached = True

        if not be_cached:
            self._subtitle("ব্যাকএন্ডের Express ও CORS প্যাকেজ ইনস্টল করছি...")
            ok_npm, npm_out = self._run_cmd(["npm", "install", "--no-audit", "--no-fund"], cwd=backend_dir, timeout=180)
            if not ok_npm:
                return False, f"ব্যাকএন্ড npm install ব্যর্থ হয়েছে: {npm_out[-180:]}", "", {}
            if jarvis_cache_manager is not None:
                jarvis_cache_manager.save_backend_cache(backend_dir)

        for attempt in range(3):
            if not self._is_alive(sid, abort_ev):
                return False, "কাজটি বাতিল করা হয়েছে।", "", {}

            errors = []
            for fname, fpath in (("backend/db.js", db_path), ("backend/server.js", server_path)):
                ok_chk, chk_out = self._run_cmd(["node", "--check", str(fpath)], cwd=backend_dir, timeout=20)
                if not ok_chk:
                    errors.append(f"[Syntax Error in {fname}]\n{chk_out}")
                else:
                    code_txt = fpath.read_text(encoding="utf-8")
                    if "db.pragma(" in code_txt:
                        errors.append(f"[Invalid Node 22 SQLite API in {fname}] `db.pragma(...)` does not exist in node:sqlite! Use `db.exec('PRAGMA ...')` instead.")
                    if "db.transaction(" in code_txt:
                        errors.append(f"[Invalid Node 22 SQLite API in {fname}] `db.transaction(...)` does not exist in node:sqlite! Run statements directly with `stmt.run(...)`.")

            seed_snapshot = {}
            if not errors:
                ok_db, seed_snapshot, db_err = self._dump_sqlite_seed_data(backend_dir)
                if not ok_db:
                    errors.append(f"[Runtime Error loading backend/db.js]\n{db_err}")

            if not errors:
                final_server = server_path.read_text(encoding="utf-8")
                table_counts = {k: len(v) for k, v in seed_snapshot.items() if isinstance(v, list)}
                print(f"[WEB_BUILDER V4] Backend verified! Seeded tables: {table_counts}")
                return True, "ব্যাকএন্ড তৈরি ও যাচাই সম্পন্ন।", final_server, seed_snapshot

            err_joined = "\n\n".join(errors)
            print(f"[WEB_BUILDER BACKEND ERR #{attempt + 1}]\n{err_joined[-1200:]}")

            if attempt == 2:
                return False, f"ব্যাকএন্ড ঠিক করা যায়নি: {err_joined[-280:]}", "", {}

            # ২য় চেষ্টায় অটো বড়/স্মার্ট মডেল দিয়ে ঠিক করা যাতে একই ভুল বারবার না হয়
            fix_role = "logic" if attempt == 0 else "ui"
            fix_tier = quality if attempt == 0 else "high"
            self._subtitle(f"ব্যাকএন্ডে ছোট এরর ধরা পড়েছে, ঠিক করছি ({attempt + 1}/2)...")
            sqlite_file = backend_dir / "database.sqlite"
            if sqlite_file.exists():
                try:
                    sqlite_file.unlink()
                except Exception:
                    pass

            fix_prompt = (
                "Fix the following Node.js 22 / Express 5 / `node:sqlite` backend error(s):\n\n"
                + err_joined[-2000:]
                + "\n\nCRITICAL Node 22 `node:sqlite` REMINDERS:\n"
                "- NEVER use `db.pragma(...)` -> use `db.exec('PRAGMA foreign_keys = ON;')`\n"
                "- NEVER use `db.transaction(...)` -> run `stmt.run(a, b, c)` directly in a normal for-loop\n"
                "- NEVER pass an array to `stmt.run([a, b])` -> pass separate args `stmt.run(a, b)`\n"
                f"\nCurrent backend/db.js:\n{db_path.read_text(encoding='utf-8')}\n\n"
                f"Current backend/server.js:\n{server_path.read_text(encoding='utf-8')}\n\n"
                "Return ONLY fixed file(s) using ===FILE: backend/...=== markers."
            )
            raw_fix = self._call_coding_llm(
                system_prompt=wa.DEBUG_FIX_PROMPT,
                user_prompt=fix_prompt,
                quality=fix_tier,
                role=fix_role,
                max_tokens=10000,
                expect_json=False,
                temperature=0.1,
            )
            fixed_files = wa.parse_file_blocks(raw_fix)
            for rel, content in fixed_files.items():
                if rel.endswith("db.js"):
                    db_path.write_text(content, encoding="utf-8")
                elif rel.endswith("server.js"):
                    server_path.write_text(self._wire_admin_routes_into_server(content), encoding="utf-8")

        return False, "ব্যাকএন্ড যাচাই করা যায়নি।", "", {}

    def _ensure_tailwind_v4(self, frontend_dir: Path):
        pkg_path = frontend_dir / "package.json"
        need_tw = True
        if pkg_path.exists():
            try:
                pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
                all_deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
                if "tailwindcss" in all_deps and "@tailwindcss/postcss" in all_deps:
                    need_tw = False
            except Exception:
                pass

        if need_tw:
            self._subtitle("Tailwind CSS v4 সেটআপ করছি...")
            self._run_cmd_non_interactive(
                ["npm", "install", "-D", "tailwindcss", "@tailwindcss/postcss", "--no-audit", "--no-fund"],
                cwd=frontend_dir,
                timeout=180,
            )

        postcss_mjs = frontend_dir / "postcss.config.mjs"
        postcss_js = frontend_dir / "postcss.config.js"
        if postcss_js.exists() and not postcss_mjs.exists():
            try:
                postcss_js.unlink()
            except Exception:
                pass

        postcss_mjs.write_text(
            'const config = {\n  plugins: {\n    "@tailwindcss/postcss": {},\n  },\n};\n\nexport default config;\n',
            encoding="utf-8",
        )

    def _write_next_and_jsconfig(self, frontend_dir: Path, has_src: bool):
        for old_cfg in ("next.config.ts", "next.config.js"):
            p = frontend_dir / old_cfg
            if p.exists():
                try:
                    p.unlink()
                except Exception:
                    pass

        next_cfg = """/** @type {import('next').NextConfig} */
const nextConfig = {
  images: {
    unoptimized: true,
  },
  turbopack: {
    root: import.meta.dirname,
  },
};

export default nextConfig;
"""
        (frontend_dir / "next.config.mjs").write_text(next_cfg, encoding="utf-8")

        alias_target = "./src/*" if has_src else "./*"
        jsconfig = {
            "compilerOptions": {
                "baseUrl": ".",
                "paths": {"@/*": [alias_target]},
            }
        }
        (frontend_dir / "jsconfig.json").write_text(json.dumps(jsconfig, indent=2), encoding="utf-8")

    def _write_globals_css(self, app_dir: Path, blueprint: dict):
        pal = blueprint["palette"]
        css = f"""@import "tailwindcss";

@theme {{
  --color-bg: {pal['bg']};
  --color-surface: {pal['surface']};
  --color-surface-alt: {pal['surface_alt']};
  --color-ink: {pal['ink']};
  --color-muted: {pal['muted']};
  --color-accent: {pal['accent']};
  --color-accent-ink: {pal['accent_ink']};
  --color-border: {pal['border']};
}}

:root {{
  --color-bg: {pal['bg']};
  --color-surface: {pal['surface']};
  --color-surface-alt: {pal['surface_alt']};
  --color-ink: {pal['ink']};
  --color-muted: {pal['muted']};
  --color-accent: {pal['accent']};
  --color-accent-ink: {pal['accent_ink']};
  --color-border: {pal['border']};
}}

html {{
  scroll-behavior: smooth;
}}

body {{
  background-color: var(--color-bg);
  color: var(--color-ink);
  font-family: var(--font-copy), system-ui, sans-serif;
  -webkit-font-smoothing: antialiased;
  overflow-x: hidden;
}}

.font-display {{
  font-family: var(--font-heading), Georgia, serif;
}}

/* প্রাণবন্ত স্টুডিও হোভার ও মাইক্রো-ইন্টারঅ্যাকশন */
.studio-card {{
  transition: transform 0.32s cubic-bezier(0.22, 1, 0.36, 1),
              box-shadow 0.32s cubic-bezier(0.22, 1, 0.36, 1),
              border-color 0.28s ease;
}}
.studio-card:hover {{
  transform: translateY(-5px);
  box-shadow: 0 18px 38px -20px rgba(15, 23, 42, 0.18);
  border-color: color-mix(in srgb, var(--color-accent) 42%, var(--color-border));
}}

.studio-btn {{
  transition: transform 0.22s cubic-bezier(0.22, 1, 0.36, 1),
              box-shadow 0.25s ease,
              background-color 0.22s ease,
              opacity 0.22s ease;
}}
.studio-btn:hover {{
  transform: translateY(-2px);
  box-shadow: 0 10px 24px -12px color-mix(in srgb, var(--color-accent) 55%, transparent);
}}
.studio-btn:active {{
  transform: translateY(0) scale(0.97);
}}

.studio-link {{
  position: relative;
  display: inline-flex;
  align-items: center;
}}
.studio-link::after {{
  content: "";
  position: absolute;
  left: 0;
  bottom: -2px;
  width: 100%;
  height: 1.5px;
  background-color: var(--color-accent);
  transform: scaleX(0);
  transform-origin: right center;
  transition: transform 0.3s cubic-bezier(0.22, 1, 0.36, 1);
}}
.studio-link:hover::after {{
  transform: scaleX(1);
  transform-origin: left center;
}}

/* বাংলা অক্ষর যেন কোনো অবস্থাতেই ভেঙে না যায় */
html[lang="bn"],
html[lang="bn"] *,
html[lang="bn"] *::before,
html[lang="bn"] *::after {{
  letter-spacing: 0 !important;
  font-variant-ligatures: normal !important;
}}

html[lang="bn"] h1,
html[lang="bn"] h2,
html[lang="bn"] h3 {{
  line-height: 1.36;
}}
"""
        (app_dir / "globals.css").write_text(css, encoding="utf-8")

    def _write_layout_js(self, app_dir: Path, blueprint: dict):
        for old_f in ("layout.tsx", "page.tsx", "page.module.css"):
            p = app_dir / old_f
            if p.exists():
                try:
                    p.unlink()
                except Exception:
                    pass

        bn_sample = f"{blueprint.get('brand_name', '')} {blueprint.get('tagline', '')}"
        is_bn = (blueprint.get("language") == "bn") or bool(re.search(r"[\u0980-\u09FF]", bn_sample))
        fonts = blueprint.get("fonts") or {}
        disp_name, disp_cfg = wa.resolve_font_config(fonts.get("display", ""), is_bn=is_bn, is_display=True)
        body_name, body_cfg = wa.resolve_font_config(fonts.get("body", ""), is_bn=is_bn, is_display=False)

        unique_imports = list(dict.fromkeys([disp_name, body_name]))
        import_line = f'import {{ {", ".join(unique_imports)} }} from "next/font/google";'

        title_json = json.dumps(blueprint.get("brand_name", "JARVIS Site"), ensure_ascii=False)
        desc_json = json.dumps(blueprint.get("tagline", "Built with JARVIS Mark XIII"), ensure_ascii=False)
        lang_attr = "bn" if is_bn else "en"

        is_game_layout = (
            bool(blueprint.get("is_game", False))
            or ("game" in str(blueprint.get("project_kind", "")).lower())
            or str(blueprint.get("game_mode", "none")).lower() not in ("", "none")
        )
        nav_import = "" if is_game_layout else 'import Navbar from "@/components/Navbar";\nimport Footer from "@/components/Footer";\n'
        nav_el = "" if is_game_layout else "        <Navbar />\n"
        foot_el = "" if is_game_layout else "        <Footer />\n"

        layout_code = f"""{import_line}
import "./globals.css";
{nav_import}import MotionStudio from "@/components/MotionStudio";

const headingFont = {disp_name}({{
  subsets: {json.dumps(disp_cfg['subsets'])},
  weight: {json.dumps(disp_cfg['weights'])},
  variable: "--font-heading",
  display: "swap",
}});

const copyFont = {body_name}({{
  subsets: {json.dumps(body_cfg['subsets'])},
  weight: {json.dumps(body_cfg['weights'])},
  variable: "--font-copy",
  display: "swap",
}});

export const metadata = {{
  title: {title_json},
  description: {desc_json},
}};

export default function RootLayout({{ children }}) {{
  return (
    <html lang="{lang_attr}" suppressHydrationWarning className={{`${{headingFont.variable}} ${{copyFont.variable}}`}}>
      <body suppressHydrationWarning className="min-h-screen flex flex-col bg-[var(--color-bg)] text-[var(--color-ink)] antialiased selection:bg-[var(--color-accent)] selection:text-[var(--color-accent-ink)]">
{nav_el}        <MotionStudio>{{children}}</MotionStudio>
{foot_el}      </body>
    </html>
  );
}}
"""
        (app_dir / "layout.js").write_text(layout_code, encoding="utf-8")

    def _map_frontend_path(self, rel_path: str, frontend_dir: Path, has_src: bool) -> Path:
        clean = wa.normalize_rel_path(rel_path)
        if clean.startswith("frontend/"):
            clean = clean[len("frontend/"):]
        if clean.startswith("src/"):
            clean = clean[len("src/"):]

        if clean.startswith("public/"):
            return frontend_dir / clean

        root = (frontend_dir / "src") if has_src else frontend_dir
        if clean.startswith(("app/", "components/", "lib/")):
            return root / clean
        if clean in ("Navbar.jsx", "Footer.jsx"):
            return root / "components" / clean
        return root / clean

    def _write_parsed_frontend_files(self, parsed: dict[str, str], frontend_dir: Path, has_src: bool) -> list[str]:
        written = []
        for rel, content in parsed.items():
            if rel.startswith("backend/"):
                continue
            target = self._map_frontend_path(rel, frontend_dir, has_src)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            written.append(str(target.relative_to(frontend_dir)).replace("\\", "/"))
        return written

    def _clean_build_error(self, build_out: str, max_chars: int = 2800) -> str:
        s = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", build_out or "")
        clean_lines = []
        for ln in s.splitlines():
            stripped = ln.strip()
            if re.match(r"^at\s+", stripped):
                continue
            if stripped.startswith("node:internal/") or "turbopack-build" in stripped:
                continue
            clean_lines.append(ln)
        joined = "\n".join(clean_lines).strip()
        return joined[-max_chars:] if len(joined) > max_chars else joined

    def _get_installed_lucide_icons(self, frontend_dir: Path) -> set[str]:
        """ইনস্টল থাকা lucide-react থেকে সব আসল আইকনের নাম পড়ে নেয় ($0 খরচ)।"""
        import subprocess
        if not (frontend_dir / "node_modules" / "lucide-react").exists():
            return set()
        try:
            res = subprocess.run(
                [
                    self._resolve_tool("node"),
                    "-e",
                    "import('lucide-react').then(m=>console.log(JSON.stringify(Object.keys(m)))).catch(()=>console.log('[]'))",
                ],
                cwd=str(frontend_dir),
                capture_output=True,
                text=True,
                timeout=12,
                creationflags=0x08000000,
            )
            if res.returncode == 0 and res.stdout.strip():
                arr = json.loads(res.stdout.strip().splitlines()[-1])
                return set(arr) if isinstance(arr, list) else set()
        except Exception:
            pass
        return set()

    def _local_zero_credit_autofix(
        self,
        frontend_dir: Path,
        has_src: bool,
        blueprint: dict,
        build_err: str = "",
    ) -> int:
        """পেইড AI ডাকার আগেই পিসিতে $0 খরচে কমন ভুলগুলো (AbortError, আইকন, ইমপোর্ট, গেম layout) ঠিক করে।"""
        root = (frontend_dir / "src") if has_src else frontend_dir
        fixed_count = 0
        valid_icons = self._get_installed_lucide_icons(frontend_dir)

        # যদি build_err থেকে সরাসরি কোনো অচেনা lucide আইকনের নাম পাওয়া যায়
        bad_icons_from_err = set()
        if build_err and "lucide-react" in build_err:
            for m in re.finditer(r"Export\s+([A-Z][A-Za-z0-9_]*)\s+doesn't exist", build_err):
                bad_icons_from_err.add(m.group(1))

        is_game = (
            bool(blueprint.get("is_game", False))
            or ("game" in str(blueprint.get("project_kind", "")).lower())
            or str(blueprint.get("game_mode", "none")).lower() not in ("", "none")
        )

        # ১. গেম মোডে layout.js-এ যদি Navbar/Footer থেকে যায় এবং ফাইল না থাকে, সরিয়ে দেওয়া
        layout_p = root / "app" / "layout.js"
        if layout_p.exists():
            ltxt = layout_p.read_text(encoding="utf-8")
            orig_l = ltxt
            if is_game or not (root / "components" / "Navbar.jsx").exists():
                ltxt = re.sub(r"^\s*import\s+Navbar\s+from\s+['\"][^'\"]+['\"];?\s*\r?\n", "", ltxt, flags=re.M)
                ltxt = re.sub(r"\s*<Navbar\s*/?>\s*\r?\n?", "\n", ltxt)
            if is_game or not (root / "components" / "Footer.jsx").exists():
                ltxt = re.sub(r"^\s*import\s+Footer\s+from\s+['\"][^'\"]+['\"];?\s*\r?\n", "", ltxt, flags=re.M)
                ltxt = re.sub(r"\s*<Footer\s*/?>\s*\r?\n?", "\n", ltxt)
            if ltxt != orig_l:
                layout_p.write_text(ltxt, encoding="utf-8")
                fixed_count += 1

        # ২. সব পেজ ও কম্পোনেন্টে কমন বাগ অটো-ফিক্স
        for folder in ("app", "components", "lib"):
            base = root / folder
            if not base.exists():
                continue
            for fp in base.rglob("*"):
                if not fp.is_file() or fp.suffix.lower() not in (".js", ".jsx"):
                    continue
                if "node_modules" in fp.parts or ".next" in fp.parts:
                    continue
                try:
                    txt = fp.read_text(encoding="utf-8")
                except Exception:
                    continue
                orig = txt

                # 2a. ভাঙা রিলেটিভ পাথ (./components/ -> @/components/)
                txt = re.sub(r"""from\s+(['"])\./(components|lib)/""", r"from \1@/\2/", txt)

                # 2b. seedData বনাম SEED_DATA ইমপোর্ট অমিল ফিক্স
                txt = re.sub(
                    r"""import\s*\{\s*seedData\s*\}\s*from\s*(['"])@/lib/seedData\1""",
                    r"import { SEED_DATA as seedData } from \1@/lib/seedData\1",
                    txt,
                )

                # 2c. AbortError ক্র্যাশ ফিক্স (try/catch এবং .catch() দুটোতেই, যাতে /admin ক্লিক করলে লাল এরর না আসে)
                if ("AbortController" in txt or ".abort()" in txt) and "AbortError" not in txt:
                    def _guard_try_catch(m):
                        v = m.group(1)
                        return f"catch ({v}) {{\n      if ({v}?.name === 'AbortError') return;"

                    def _guard_dot_catch_arrow(m):
                        v = m.group(1) or m.group(2)
                        return f".catch(({v}) => {{\n      if ({v}?.name === 'AbortError') return;"

                    def _guard_dot_catch_fn(m):
                        v = m.group(1)
                        return f".catch(function ({v}) {{\n      if ({v}?.name === 'AbortError') return;"

                    def _guard_dot_catch_expr(m):
                        v = m.group(1) or m.group(2)
                        expr = m.group(3)
                        return f".catch(({v}) => {{ if ({v}?.name === 'AbortError') return; {expr}; }})"

                    txt = re.sub(r"(?<!\.)\bcatch\s*\(\s*([A-Za-z_$][\w$]*)\s*\)\s*\{", _guard_try_catch, txt)
                    txt = re.sub(r"\.catch\s*\(\s*(?:\(\s*([A-Za-z_$][\w$]*)\s*\)|([A-Za-z_$][\w$]*))\s*=>\s*\{", _guard_dot_catch_arrow, txt)
                    txt = re.sub(r"\.catch\s*\(\s*function\s*\(\s*([A-Za-z_$][\w$]*)\s*\)\s*\{", _guard_dot_catch_fn, txt)
                    txt = re.sub(r"\.catch\s*\(\s*(?:\(\s*([A-Za-z_$][\w$]*)\s*\)|([A-Za-z_$][\w$]*))\s*=>\s*(console\.(?:error|warn)\([^)]*\))\s*\)", _guard_dot_catch_expr, txt)

                # 2d. অচেনা lucide-react আইকন $0 খরচে নিরাপদ Sparkles আইকনে অ্যালিয়াস করা
                if "lucide-react" in txt and (valid_icons or bad_icons_from_err):
                    def _fix_lucide_block(m):
                        inner = m.group(1)
                        quote = m.group(2)
                        parts = [p.strip() for p in inner.split(",") if p.strip()]
                        new_parts = []
                        changed_here = False
                        for p in parts:
                            if " as " in p:
                                src_n, alias_n = [x.strip() for x in p.split(" as ", 1)]
                            else:
                                src_n, alias_n = p, p
                            is_bad = (src_n in bad_icons_from_err) or (bool(valid_icons) and src_n not in valid_icons)
                            if is_bad:
                                new_parts.append(f"Sparkles as {alias_n}")
                                changed_here = True
                            else:
                                new_parts.append(p)
                        if not changed_here:
                            return m.group(0)
                        return f'import {{ {", ".join(new_parts)} }} from {quote}lucide-react{quote}'

                    txt = re.sub(
                        r"""import\s*\{([^}]+)\}\s*from\s*(['"])lucide-react\2""",
                        _fix_lucide_block,
                        txt,
                    )

                # 2e. ফোনে Wi-Fi দিয়ে সাইট খুললেও যেন localhost:5000-এর বদলে ল্যাপটপের IP পায়
                if "NEXT_PUBLIC_API_URL" in txt and "window.location.hostname" not in txt:
                    def _make_lan_api(m):
                        q = m.group(1)
                        fb = m.group(2)
                        return (
                            f'const API_BASE = (typeof window !== "undefined" && window.location.hostname '
                            f'&& window.location.hostname !== "localhost" && window.location.hostname !== "127.0.0.1") '
                            f'? (process.env.NEXT_PUBLIC_API_URL || {q}{fb}{q}).replace("localhost", window.location.hostname).replace("127.0.0.1", window.location.hostname) '
                            f': (process.env.NEXT_PUBLIC_API_URL || {q}{fb}{q});'
                        )
                    txt = re.sub(
                        r"""const\s+API_BASE\s*=\s*process\.env\.NEXT_PUBLIC_API_URL\s*\|\|\s*(['"])(http://localhost:\d+)\1\s*;""",
                        _make_lan_api,
                        txt,
                    )

                if txt != orig:
                    fp.write_text(txt, encoding="utf-8")
                    fixed_count += 1

        if fixed_count > 0:
            print(f"[WEB_BUILDER $0 AUTOFIX] Fixed {fixed_count} file(s) locally with $0 credits!")
        return fixed_count

    def _extract_error_files(self, build_out: str, frontend_dir: Path, has_src: bool) -> list[Path]:
        clean_err = self._clean_build_error(build_out, max_chars=4200)
        # Import traces বাদ দিয়ে আসল এররের অংশটুকু আলাদা করা যাতে ভালো ফাইল অযথা টার্গেট না হয়
        primary_err = re.sub(r"Import traces:[\s\S]*?(?=\n\./|\nError:|\Z)", "\n", clean_err)
        root = (frontend_dir / "src") if has_src else frontend_dir

        protected_core = {
            "components/SiteImage.jsx",
            "components/InteractiveMap.jsx",
            "components/InteractiveMapClient.jsx",
            "components/FolderGallery.jsx",
            "components/MotionStudio.jsx",
            "components/ThreeStage.jsx",
            "components/ThreeStageClient.jsx",
            "components/GameLobby.jsx",
            "app/admin/page.js",
        }

        all_files: list[tuple[str, Path]] = []
        for folder in ("app", "components", "lib"):
            base = root / folder
            if not base.exists():
                continue
            for f in base.rglob("*"):
                if f.is_file() and f.suffix.lower() in (".js", ".jsx", ".css"):
                    if "node_modules" in f.parts or ".next" in f.parts:
                        continue
                    rel = str(f.relative_to(root)).replace("\\", "/")
                    all_files.append((rel, f))

        scored: list[tuple[int, Path]] = []
        for rel, fpath in all_files:
            # প্রি-বিল্ট নিরাপদ মডিউলগুলোকে কেবল তখনই ধরবে যখন সরাসরি সেটির লাইনে এরর দেখায়
            if rel in protected_core:
                if f"./{rel}:" not in primary_err and f"{rel}:" not in primary_err:
                    continue

            score = 0
            if f"./{rel}:" in primary_err or f"{rel}:" in primary_err:
                score += 200
            elif rel in primary_err or f"./{rel}" in primary_err:
                score += 130
            elif rel in clean_err:
                score += 40

            bname = fpath.name
            if bname == "page.js":
                parent = fpath.parent.name
                if parent != "app" and (f"/{parent}" in primary_err or f"{parent}/page.js" in primary_err):
                    score += 140
                elif "./app/page.js" in primary_err or 'prerendering page "/"' in primary_err:
                    score += 120
            elif bname == "layout.js" and ("./app/layout.js" in primary_err or "app/layout.js" in primary_err):
                score += 120

            if score > 0:
                scored.append((score, fpath))

        scored.sort(key=lambda x: -x[0])
        picked: list[Path] = []
        for sc, p in scored:
            if p not in picked:
                picked.append(p)
            # ক্রেডিট বাঁচাতে: যদি ১টা স্পষ্ট ফাইল ধরা পড়ে (>=200), সর্বোচ্চ ২টা ফাইলই নেবে
            if len(picked) >= 2:
                break

        if not picked:
            for fb in ("app/page.js", "app/layout.js"):
                c = root / fb
                if c.exists():
                    picked.append(c)
        return picked[:2]

    def _check_lucide_imports(self, frontend_dir: Path, has_src: bool) -> tuple[str, list[Path]]:
        root = (frontend_dir / "src") if has_src else frontend_dir
        file_icons: dict[Path, list[str]] = {}
        all_icons: set[str] = set()
        imp_re = re.compile(r'import\s*\{([^}]+)\}\s*from\s*["\']lucide-react["\']')

        for folder in ("app", "components", "lib"):
            base = root / folder
            if not base.exists():
                continue
            for f in base.rglob("*"):
                if not (f.is_file() and f.suffix.lower() in (".js", ".jsx")):
                    continue
                try:
                    code = f.read_text(encoding="utf-8")
                except Exception:
                    continue
                icons = []
                for m in imp_re.finditer(code):
                    for part in m.group(1).split(","):
                        tok = part.strip().split(" as ")[0].strip()
                        if tok and re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", tok):
                            icons.append(tok)
                            all_icons.add(tok)
                if icons:
                    file_icons[f] = icons

        if not all_icons:
            return "", []

        js_script = (
            "import * as L from 'lucide-react';"
            "const names = JSON.parse(process.argv[1]);"
            "const bad = names.filter((n) => !(n in L));"
            "console.log(JSON.stringify(bad));"
        )
        ok, out = self._run_cmd(
            ["node", "--input-type=module", "-e", js_script, json.dumps(sorted(all_icons))],
            cwd=frontend_dir,
            timeout=20,
        )
        if not ok or not out:
            return "", []

        try:
            bad_list = json.loads(out.splitlines()[-1].strip())
            bad_set = set(bad_list) if isinstance(bad_list, list) else set()
        except Exception:
            return "", []

        if not bad_set:
            return "", []

        issues = []
        bad_paths: list[Path] = []
        for fpath, icons in file_icons.items():
            invalid = sorted(set(i for i in icons if i in bad_set))
            if invalid:
                rel = str(fpath.relative_to(root)).replace("\\", "/")
                issues.append(
                    f"File `{rel}` imports invalid lucide-react icon(s): {', '.join(invalid)}. "
                    "Replace them with valid icons (Globe, ArrowUpRight, Mail, Link2, ExternalLink, Code)."
                )
                bad_paths.append(fpath)

        return "\n".join(issues), bad_paths

    # ---- ধাপ ৩: মাল্টি-পেজ ফ্রন্টএন্ড তৈরি + জিরো-এম্পটি ডেটা + ১-বাই-১ ডিবাগার ----
    def build_frontend(
        self,
        project_dir: Path,
        blueprint: dict,
        images: dict[str, str],
        server_code: str,
        seed_snapshot: dict,
        quality: str = "medium",
        sid: int | None = None,
        abort_ev: threading.Event | None = None,
    ) -> tuple[bool, str, bool]:
        # [V7.2 SAFE GAME INIT]
        is_game = bool(blueprint.get('is_game', False)) or ('game' in str(blueprint.get('project_kind', '')).lower())
        game_mode = str(blueprint.get('game_mode') or ('single_2d' if is_game else 'none')).lower()
        is_3d_game = game_mode.endswith('_3d')
        is_multi_game = game_mode.startswith('multi_')
        is_bn_site = (blueprint.get('language') == 'bn')
        if not self._is_alive(sid, abort_ev):
            return False, "কাজটি বাতিল করা হয়েছে।", False

        self._badge("NEXT.JS ⚡")
        frontend_dir = project_dir / "frontend"
        seeded_from_cache = False

        if jarvis_cache_manager is not None and jarvis_cache_manager.has_frontend_cache():
            self._subtitle("লোকাল ক্যাশ থেকে ৫ সেকেন্ডে Next.js 16 প্রজেক্ট রেডি করছি ⚡")
            seeded_from_cache = jarvis_cache_manager.seed_frontend_from_cache(frontend_dir)

        if not seeded_from_cache:
            self._subtitle("Next.js 16 (JavaScript) মাল্টি-পেজ প্রজেক্ট তৈরি করছি...")
            ok_cna, cna_out = self._run_cmd_non_interactive(
                [
                    "npx", "--yes", "create-next-app@latest", "frontend",
                    "--js", "--tailwind", "--no-eslint", "--app", "--yes",
                ],
                cwd=project_dir,
                timeout=240,
            )
            if not ok_cna or not frontend_dir.exists():
                ok_cna2, cna_out2 = self._run_cmd_non_interactive(
                    ["npx", "--yes", "create-next-app@latest", "frontend", "--js", "--yes"],
                    cwd=project_dir,
                    timeout=240,
                )
                if not ok_cna2 or not frontend_dir.exists():
                    return False, f"Next.js প্রজেক্ট তৈরি করা যায়নি: {(cna_out2 or cna_out)[-200:]}", False

        if not self._is_alive(sid, abort_ev):
            return False, "কাজটি বাতিল করা হয়েছে।", False

        features = blueprint.get("features") or []
        has_map = ("map" in features) or bool((blueprint.get("map_config") or {}).get("enabled"))
        npm_pkgs = ["gsap", "motion", "lucide-react"] + (["leaflet"] if has_map else [])

        if jarvis_cache_manager is not None:
            missing_pkgs = jarvis_cache_manager.get_missing_packages(frontend_dir, npm_pkgs)
        else:
            missing_pkgs = list(npm_pkgs)

        if missing_pkgs:
            self._subtitle(f"প্যাকেজ ইনস্টল করছি ({', '.join(missing_pkgs)})...")
            ok_deps, deps_out = self._run_cmd_non_interactive(
                ["npm", "install", *missing_pkgs, "--no-audit", "--no-fund"],
                cwd=frontend_dir,
                timeout=180,
            )
            if not ok_deps:
                return False, f"motion/lucide-react ইনস্টল হয়নি: {deps_out[-180:]}", False
        else:
            print("[JARVIS CACHE] All required frontend packages already present (0s npm install)!")

        if not seeded_from_cache and jarvis_cache_manager is not None:
            jarvis_cache_manager.save_frontend_cache(frontend_dir)
        self._ensure_tailwind_v4(frontend_dir)

        has_src = (frontend_dir / "src" / "app").exists()
        root_dir = (frontend_dir / "src") if has_src else frontend_dir
        app_dir = root_dir / "app"
        lib_dir = root_dir / "lib"
        app_dir.mkdir(parents=True, exist_ok=True)
        (root_dir / "components").mkdir(parents=True, exist_ok=True)
        lib_dir.mkdir(parents=True, exist_ok=True)

        self._write_next_and_jsconfig(frontend_dir, has_src=has_src)
        self._write_globals_css(app_dir, blueprint)
        self._write_layout_js(app_dir, blueprint)

        # আসল SQLite ডেটা ও ছবির ম্যাপ ফ্রন্টএন্ডে যুক্ত করা (যাতে কখনো ফাঁকা পেজ না আসে!)
        (lib_dir / "seedData.js").write_text(
            f"export const SEED_DATA = {wa.js_safe_json(seed_snapshot or {})};\n",
            encoding="utf-8",
        )
        (lib_dir / "siteImages.js").write_text(
            f"export const SITE_IMAGES = {wa.js_safe_json(images or {})};\n",
            encoding="utf-8",
        )

        # V5 প্রি-টেস্টেড মডিউল বসানো (0 AI ক্রেডিট, 0 এরর): Admin Panel + SiteImage + FolderGallery + Map
        is_bn_site = blueprint.get("language") == "bn"
        comp_dir = root_dir / "components"
        (comp_dir / "SiteImage.jsx").write_text(wm.get_site_image_jsx(), encoding="utf-8")
        (comp_dir / "MotionStudio.jsx").write_text(wm.get_motion_studio_jsx(), encoding="utf-8")
        (comp_dir / "FolderGallery.jsx").write_text(wm.get_folder_gallery_jsx(is_bn=is_bn_site), encoding="utf-8")
        admin_dir = app_dir / "admin"
        admin_dir.mkdir(parents=True, exist_ok=True)
        (admin_dir / "page.js").write_text(wm.get_admin_page_jsx(is_bn=is_bn_site), encoding="utf-8")
        if has_map:
            (comp_dir / "InteractiveMap.jsx").write_text(wm.get_interactive_map_jsx(), encoding="utf-8")
            (comp_dir / "InteractiveMapClient.jsx").write_text(wm.get_interactive_map_client_jsx(), encoding="utf-8")
        print(f"[WEB_BUILDER V5 MODULES] Admin=/admin | SiteImage=ON | FolderGallery=ON | Map={has_map}")

        # সংক্ষিপ্ত API Contract (পুরো server.js না পাঠিয়ে ৭০% ক্রেডিট বাঁচানো)
        api_contract = wa.extract_api_contract(server_code)
        seed_schema = wa.build_seed_schema_preview(seed_snapshot)
        compact_bp = {
            "brand_name": blueprint.get("brand_name"),
            "tagline": blueprint.get("tagline"),
            "language": blueprint.get("language"),
            "project_kind": blueprint.get("project_kind"),
            "needs_photos": blueprint.get("needs_photos"),
            "uses_live_public_api": blueprint.get("uses_live_public_api"),
            "layout_direction": blueprint.get("layout_direction"),
            "pages": blueprint.get("pages"),
            "owner_context": blueprint.get("owner_context", ""),
            "features": features,
            "map_config": blueprint.get("map_config") or {},
        }

        tier = normalize_quality(quality)
        self._badge(f"UI ({tier.upper()}) 🎨")

        # ৩ক. শেয়ার করা Navbar ও Footer
        if not is_game:
            self._subtitle("নেভিগেশন বার ও ফুটার ডিজাইন করছি...")
            shared_raw = self._call_coding_llm(
                system_prompt=wa.get_shared_ui_prompt(),
                user_prompt=(
                    f"Brand & Pages:\n{json.dumps(compact_bp, ensure_ascii=False, indent=2)}\n\n"
                    "Build `components/Navbar.jsx` and `components/Footer.jsx` (neither takes required props)."
                ),
                quality=tier,
                role="ui",
                max_tokens=10000,
                expect_json=False,
                temperature=0.35,
            )
            shared_files = wa.parse_file_blocks(shared_raw)
            print(f"[WEB_BUILDER SHARED UI] Written: {self._write_parsed_frontend_files(shared_files, frontend_dir, has_src)}")

            for req_comp in ("components/Navbar.jsx", "components/Footer.jsx"):
                comp_path = self._map_frontend_path(req_comp, frontend_dir, has_src)
                if not comp_path.exists():
                    retry_raw = self._call_coding_llm(
                        system_prompt=wa.get_shared_ui_prompt(),
                        user_prompt=f"Write ONLY `{req_comp}` for:\n{json.dumps(compact_bp, ensure_ascii=False, indent=2)}",
                        quality=tier,
                        role="ui",
                        max_tokens=6000,
                        expect_json=False,
                        temperature=0.2,
                    )
                    rp = wa.parse_file_blocks(retry_raw)
                    if not rp and retry_raw.strip():
                        rp = {req_comp: wa.sanitize_code_for_path(req_comp, retry_raw)}
                    self._write_parsed_frontend_files(rp, frontend_dir, has_src)

        # ৩খ. প্রতিটি পেজ আলাদা করে তৈরি (কম্প্যাক্ট কনটেক্সট + Instant Seed Data + Real Images)
        pages = blueprint.get("pages", [])
        total_pages = len(pages)
        img_keys = list((images or {}).keys())


        # [V7.4 PARALLEL MULTI-PAGE BUILD — একই কোয়ালিটি, ৩ গুণ দ্রুত]
        def _build_single_page_task(idx: int, pg: dict):
            if not self._is_alive(sid, abort_ev):
                return None
            target_file = pg["file"]
            route = pg["route"]
            widget_hints = ""
            if has_map and route == "/":
                widget_hints += "- MAP ENABLED: Import `InteractiveMap from '@/components/InteractiveMap'` and render `<InteractiveMap title=\"...\" subtitle=\"...\" />` on this page!\n"
            if "folder_gallery" in features and idx == 1:
                widget_hints += "- FOLDER ALBUM ENABLED: Import `FolderGallery from '@/components/FolderGallery'` and render `<FolderGallery title=\"...\" subtitle=\"...\" />` on this page!\n"

            page_user_prompt = (
                f"Generate `{target_file}` for route `{route}`.\n"
                f"Page purpose: {pg['purpose']}\n\n"
                f"Brand & Direction:\n{json.dumps(compact_bp, ensure_ascii=False, indent=2)}\n\n"
                f"Available `@/lib/siteImages` keys (SITE_IMAGES): {json.dumps(img_keys)}\n\n"
                f"Available `@/lib/seedData` tables & sample rows (SEED_DATA):\n{seed_schema}\n\n"
                f"{api_contract}\n\n"
                "REMINDERS:\n"
                "- Import `{ SEED_DATA } from '@/lib/seedData'` for instant initial state (NEVER render empty 'will appear here' boxes!).\n"
                "- If needs_photos is true, import `SiteImage from '@/components/SiteImage'` and use `<SiteImage slot=\"...\" alt=\"...\" className=\"...\" />` so /admin uploads update live!\n"
                f"{widget_hints}"
                "- Do NOT render Navbar or Footer (RootLayout already renders them).\n"
                f"Output using ===FILE: {target_file}=== ... ===END_FILE=== markers."
            )

            page_raw = self._call_coding_llm(
                system_prompt=wa.get_page_prompt(target_file),
                user_prompt=page_user_prompt,
                quality=tier,
                role="ui",
                max_tokens=14000,
                expect_json=False,
                temperature=0.35,
            )
            page_files = wa.parse_file_blocks(page_raw)
            if not page_files and page_raw.strip():
                page_files = {target_file: wa.sanitize_code_for_path(target_file, page_raw)}
            return idx, route, page_files

        if total_pages <= 1:
            for idx, pg in enumerate(pages, start=1):
                if not self._is_alive(sid, abort_ev):
                    return False, "কাজটি বাতিল করা হয়েছে।", has_src
                self._subtitle(f"প্রিমিয়াম পেজ তৈরি করছি ({idx}/{total_pages}): {pg['route']} ...")
                res_p = _build_single_page_task(idx, pg)
                if res_p is None:
                    return False, "কাজটি বাতিল করা হয়েছে।", has_src
                p_idx, p_route, p_files = res_p
                written_pg = self._write_parsed_frontend_files(p_files, frontend_dir, has_src)
                print(f"[WEB_BUILDER PAGE {p_idx}/{total_pages}] {p_route} -> {written_pg}")
        else:
            self._subtitle(f"একসাথে {total_pages}টি প্রিমিয়াম পেজ তৈরি করছি (প্যারালাল টার্বো)...")
            done_cnt = 0
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, total_pages)) as pg_pool:
                futs = [pg_pool.submit(_build_single_page_task, idx, pg) for idx, pg in enumerate(pages, start=1)]
                for fut in concurrent.futures.as_completed(futs):
                    if not self._is_alive(sid, abort_ev):
                        return False, "কাজটি বাতিল করা হয়েছে।", has_src
                    res_p = fut.result()
                    if res_p is None:
                        return False, "কাজটি বাতিল করা হয়েছে।", has_src
                    p_idx, p_route, p_files = res_p
                    written_pg = self._write_parsed_frontend_files(p_files, frontend_dir, has_src)
                    done_cnt += 1
                    self._subtitle(f"পেজ তৈরি সম্পন্ন ({done_cnt}/{total_pages}): {p_route}")
                    print(f"[WEB_BUILDER PARALLEL PAGE {p_idx}/{total_pages}] {p_route} -> {written_pg}")

        # ৩গ. ১-বাই-১ স্মার্ট অটো-ডিবাগার (API Contract-সহ!)
        debug_context = f"{api_contract}\n\nSEED_DATA tables:\n{seed_schema}\nSITE_IMAGES keys: {json.dumps(img_keys)}"
        ok_dbg, dbg_msg = self._build_and_debug_frontend(
            frontend_dir=frontend_dir,
            has_src=has_src,
            blueprint=blueprint,
            quality=tier,
            debug_context=debug_context,
            sid=sid,
            abort_ev=abort_ev,
        )
        if not ok_dbg:
            return False, dbg_msg, has_src

        return True, "মাল্টি-পেজ ফ্রন্টএন্ড তৈরি ও যাচাই সম্পন্ন।", has_src

    def _build_and_debug_frontend(
        self,
        frontend_dir: Path,
        has_src: bool,
        blueprint: dict,
        quality: str = "medium",
        debug_context: str = "",
        sid: int | None = None,
        abort_ev: threading.Event | None = None,
    ) -> tuple[bool, str]:
        self._badge("VERIFY ✅")
        self._subtitle("পিসিতেই $0 অটো-চেক ও Next.js বিল্ড যাচাই করছি...")

        # বিল্ডের আগেই $0 খরচে কমন ভুল (AbortError, অচেনা আইকন, ইমপোর্ট, গেম layout) ঠিক করা
        self._local_zero_credit_autofix(frontend_dir, has_src, blueprint)

        # যদি এখনো কোনো ভুয়া lucide আইকন থাকে, তবেই কেবল শেষ উপায়ে Logic মডেলে যাবে
        icon_err, icon_files = self._check_lucide_imports(frontend_dir, has_src)
        if icon_err and icon_files:
            # আগে আরেকবার $0 ফিক্সার চালিয়ে চেক করা
            self._local_zero_credit_autofix(frontend_dir, has_src, blueprint, build_err=icon_err)
            icon_err, icon_files = self._check_lucide_imports(frontend_dir, has_src)
        if icon_err and icon_files:
            print(f"[WEB_BUILDER ICON CHECK]\n{icon_err}")
            self._subtitle("অচেনা আইকন ধরা পড়েছে, ঠিক করছি...")
            for fp in icon_files[:2]:
                rel = str(fp.relative_to(frontend_dir)).replace("\\", "/")
                if rel.startswith("src/"):
                    rel = rel[len("src/"):]
                raw_ifx = self._call_coding_llm(
                    system_prompt=wa.DEBUG_FIX_PROMPT,
                    user_prompt=(
                        f"Fix invalid lucide-react icon imports ONLY in `{rel}`:\n{icon_err}\n\n"
                        f"--- CURRENT FILE: {rel} ---\n{fp.read_text(encoding='utf-8')}\n\n"
                        f"Return ONLY the complete fixed `{rel}` using ===FILE: {rel}=== ... ===END_FILE=== markers."
                    ),
                    quality=quality,
                    role="logic",
                    max_tokens=10000,
                    expect_json=False,
                    temperature=0.1,
                )
                fixed_i = wa.parse_file_blocks(raw_ifx)
                if fixed_i:
                    self._write_parsed_frontend_files(fixed_i, frontend_dir, has_src)
                elif raw_ifx.strip():
                    fp.write_text(wa.sanitize_code_for_path(rel, raw_ifx), encoding="utf-8")

        paid_retries = 0
        for attempt in range(4):
            if not self._is_alive(sid, abort_ev):
                return False, "কাজটি বাতিল করা হয়েছে।"

            ok_build, build_out = self._run_cmd_non_interactive(["npm", "run", "build"], cwd=frontend_dir, timeout=180)
            if ok_build:
                print(f"[WEB_BUILDER V4] Frontend build PASSED (attempt {attempt + 1}, paid_fixes={paid_retries}).")
                return True, "বিল্ড সফল।"

            clean_err = self._clean_build_error(build_out, max_chars=2400)
            print(f"[WEB_BUILDER BUILD FAIL #{attempt + 1}]\n{clean_err[-1400:]}")

            # ১ম চেষ্টা: পেইড AI না ডেকে আগে $0 লোকাল অটো-ফিক্সার চালানো!
            if self._local_zero_credit_autofix(frontend_dir, has_src, blueprint, build_err=clean_err) > 0:
                self._subtitle("লোকাল অটো-ফিক্সার এরর ধরেছে ($0 খরচ), আবার বিল্ড দিচ্ছি...")
                continue

            if paid_retries >= 2 or attempt == 3:
                return False, f"বিল্ড এরর ঠিক হয়নি: {clean_err[-240:]}"

            paid_retries += 1
            # ১ম পেইড ফিক্সে সস্তা logic মডেল, ২য় বারেই কেবল high UI মডেল
            debug_role = "logic" if paid_retries == 1 else "ui"
            debug_tier = quality if paid_retries == 1 else "high"
            self._badge(f"DEBUG ({paid_retries}/2) 🔧")

            err_files = self._extract_error_files(build_out, frontend_dir, has_src)
            if paid_retries == 1 and len(err_files) > 1:
                err_files = err_files[:1]
            print(f"[WEB_BUILDER DEBUG TARGETS] {[p.name for p in err_files]} | role={debug_role} | tier={debug_tier}")

            for f_idx, fpath in enumerate(err_files, start=1):
                if not self._is_alive(sid, abort_ev):
                    return False, "কাজটি বাতিল করা হয়েছে।"

                rel = str(fpath.relative_to(frontend_dir)).replace("\\", "/")
                if rel.startswith("src/"):
                    rel = rel[len("src/"):]

                self._subtitle(f"{rel} ঠিক করছি ({f_idx}/{len(err_files)})...")
                current_code = fpath.read_text(encoding="utf-8")

                fix_prompt = (
                    f"Fix the Next.js 16 (JavaScript) error ONLY in `{rel}` for '{blueprint.get('brand_name')}'.\n"
                    "Keep all `@/lib/seedData`, `@/lib/siteImages`, and API calls working.\n\n"
                    f"PROJECT DATA & API CONTEXT:\n{debug_context[:1800]}\n\n"
                    f"BUILD ERROR:\n{clean_err}\n\n"
                    f"--- CURRENT BROKEN FILE: {rel} ---\n{current_code}\n\n"
                    f"Return ONLY the complete, fixed `{rel}` wrapped in ===FILE: {rel}=== ... ===END_FILE=== markers."
                )
                raw_fix = self._call_coding_llm(
                    system_prompt=wa.DEBUG_FIX_PROMPT,
                    user_prompt=fix_prompt,
                    quality=debug_tier,
                    role=debug_role,
                    max_tokens=12000,
                    expect_json=False,
                    temperature=0.1,
                )
                fixed_blocks = wa.parse_file_blocks(raw_fix)
                if fixed_blocks:
                    patched = self._write_parsed_frontend_files(fixed_blocks, frontend_dir, has_src)
                    print(f"[WEB_BUILDER DEBUG PATCH #{paid_retries}] Fixed {rel} -> {patched}")
                elif raw_fix.strip():
                    fpath.write_text(wa.sanitize_code_for_path(rel, raw_fix), encoding="utf-8")
                    print(f"[WEB_BUILDER DEBUG PATCH #{paid_retries}] Direct fixed {rel}")

        return False, "ফ্রন্টএন্ড বিল্ড সফল হয়নি।"

    def repair_and_launch(self, project_query: str = "", quality: str = "medium", port: int = 0) -> tuple[bool, str]:
        project_dir = self._find_project_dir(project_query)
        if project_dir is None:
            return False, "কোনো ওয়েবসাইট প্রজেক্ট পাওয়া যায়নি।"

        frontend_dir = project_dir / "frontend"
        has_src = (frontend_dir / "src" / "app").exists()
        bp = {"brand_name": project_dir.name}
        bp_path = project_dir / "blueprint.json"
        if bp_path.exists():
            try:
                bp = json.loads(bp_path.read_text(encoding="utf-8"))
            except Exception:
                pass

        srv_path = project_dir / "backend" / "server.js"
        api_contract = wa.extract_api_contract(srv_path.read_text(encoding="utf-8")) if srv_path.exists() else ""

        ok_dbg, msg_dbg = self._build_and_debug_frontend(
            frontend_dir, has_src, bp, quality=quality, debug_context=api_contract
        )
        if not ok_dbg:
            return False, msg_dbg
        return self.launch_project(project_query=project_dir.name, port=port)

    # ---- ম্যানিফেস্ট, লঞ্চার ও পোর্ট সিঙ্ক ----
    def _save_manifest(self, project_dir: Path, blueprint: dict, images: dict[str, str], has_src: bool, front_port: int = 3000, back_port: int = 5000):
        manifest = {
            "blueprint": blueprint,
            "images": images,
            "has_src": has_src,
            "last_front_port": front_port,
            "last_back_port": back_port,
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        (project_dir / "project_manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (project_dir / "blueprint.json").write_text(
            json.dumps(blueprint, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _write_launcher_and_readme(self, project_dir: Path, blueprint: dict, frontend_port: int = 3000, backend_port: int = 5000):
        slug = blueprint.get("slug") or project_dir.name
        admin_pin = os.environ.get("JARVIS_ADMIN_PIN", "1234").strip() or "1234"
        brand = blueprint.get("brand_name") or slug
        pages_list = "\n".join(f"- {p['route']} ({p['nav_label']})" for p in blueprint.get("pages", []))

        bat = f"""@echo off
set FRONT_PORT=%1
if "%FRONT_PORT%"=="" set FRONT_PORT={frontend_port}
set BACK_PORT=%2
if "%BACK_PORT%"=="" set BACK_PORT={backend_port}

title JARVIS Website Launcher - {slug}
echo ======================================================
echo   Starting {slug} (Backend :%BACK_PORT% + Frontend :%FRONT_PORT%)
echo ======================================================

> "%~dp0frontend\\.env.local" echo NEXT_PUBLIC_API_URL=http://localhost:%BACK_PORT%
start "Backend - {slug}" cmd /k "cd /d %~dp0backend && set PORT=%BACK_PORT% && set JARVIS_ADMIN_PIN={admin_pin} && node server.js"
timeout /t 2 /nobreak >nul
start "Frontend - {slug}" cmd /k "cd /d %~dp0frontend && set NEXT_PUBLIC_API_URL=http://localhost:%BACK_PORT% && npm run dev -- -p %FRONT_PORT%"
timeout /t 4 /nobreak >nul
start "" "http://localhost:%FRONT_PORT%"
"""
        (project_dir / "start_site.bat").write_text(bat, encoding="utf-8")

        readme = f"""# {brand}

Generated by **J.A.R.V.I.S (Mark XIII — V4.5 Multi-Page Builder)**
- Quality Tier: {blueprint.get('quality_tier', 'medium')}
- Pages:
{pages_list}

## Quick Start (Windows)
Double-click **start_site.bat** to launch both servers and open the site.
Custom ports: start_site.bat 3015 5015
"""
        (project_dir / "README.md").write_text(readme, encoding="utf-8")

    def _sync_frontend_api_url(self, project_dir: Path, backend_port: int):
        frontend_dir = project_dir / "frontend"
        api_url = f"http://localhost:{backend_port}"
        (frontend_dir / ".env.local").write_text(f"NEXT_PUBLIC_API_URL={api_url}\n", encoding="utf-8")

    def _wait_for_backend(self, proc: subprocess.Popen, port: int, timeout: float = 12.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if proc.poll() is not None:
                return False
            try:
                r = requests.get(f"http://127.0.0.1:{port}/api/health", timeout=1.0)
                if r.status_code == 200:
                    return True
            except Exception:
                pass
            time.sleep(0.4)
        return False

    def _wait_for_frontend(self, proc: subprocess.Popen, port: int, timeout: float = 35.0) -> tuple[bool, int]:
        deadline = time.time() + timeout
        last_status = 0
        while time.time() < deadline:
            if proc.poll() is not None:
                return False, last_status
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    r = requests.get(f"http://127.0.0.1:{port}", timeout=10.0)
                    last_status = r.status_code
                    if r.status_code == 200:
                        return True, 200
                    if r.status_code >= 500:
                        return False, r.status_code
            except Exception:
                pass
            time.sleep(0.6)
        return False, last_status

    def shutdown(self):
        self._stop_previous_servers()

    def _stop_previous_servers(self):
        for p in self._running_procs:
            try:
                if p.poll() is None:
                    if os.name == "nt":
                        subprocess.run(
                            ["taskkill", "/F", "/T", "/PID", str(p.pid)],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            creationflags=WIN_NO_WINDOW,
                            timeout=5,
                        )
                    else:
                        p.terminate()
            except Exception:
                pass
        self._running_procs.clear()

        # আগের কোনো সেশন থেকে JARVIS_Websites ফোল্ডারের পুরোনো Node সার্ভার আটকে থাকলে তাও পরিষ্কার করা
        try:
            import psutil

            my_pid = os.getpid()
            killed = 0
            for proc in psutil.process_iter(["pid", "name", "cmdline", "cwd"]):
                try:
                    if proc.info["pid"] == my_pid:
                        continue
                    nm = (proc.info.get("name") or "").lower()
                    if nm not in ("node.exe", "node"):
                        continue
                    cmd = " ".join(proc.info.get("cmdline") or []).lower()
                    cwd = (proc.info.get("cwd") or "").lower()
                    if "jarvis_websites" in cmd or "jarvis_websites" in cwd:
                        proc.kill()
                        killed += 1
                except Exception:
                    continue
            if killed > 0:
                print(f"[WEB_BUILDER CLEANUP] Closed {killed} leftover JARVIS_Websites node server(s).")
        except Exception:
            pass

        time.sleep(0.4)

    def _list_project_dirs_sorted(self) -> list[Path]:
        """ডেস্কটপের JARVIS_Websites-এর সব সাইট নতুন থেকে পুরোনো ক্রমে দেয়।"""
        root = (
            getattr(self, "projects_root", None)
            or getattr(self, "websites_dir", None)
            or (Path.home() / "Desktop" / "JARVIS_Websites")
        )
        if not root.exists():
            return []
        dirs = [
            d for d in root.iterdir()
            if d.is_dir() and ((d / "frontend").exists() or (d / "backend").exists())
        ]
        dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return dirs

    def _find_project_dir(self, query: str = "") -> Path | None:
        """নাম, 'আগেরটা/previous', 'শেষ থেকে ৩ নাম্বার/third-last', বা 'সবচেয়ে পুরোনো/oldest' — সব নিখুঁতভাবে খুঁজে দেয়।"""
        projs = self._list_project_dirs_sorted()
        if not projs:
            return None

        raw_q = (query or "").strip()
        if not raw_q:
            return projs[0]

        low = raw_q.lower().strip()
        bn_trans = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
        low_num = low.translate(bn_trans)

        # ১. একদম সঠিক ফোল্ডার নাম মিললে সরাসরি সেটাই (যেমন auntora-bhadra-portfolio-2)
        for d in projs:
            if d.name.lower() == low:
                return d

        # বর্তমানে চালু থাকা সাইটের ইনডেক্স বের করা (যদি থাকে)
        active_idx = -1
        act = getattr(self, "active_project_dir", None)
        if act is not None:
            try:
                act_res = Path(act).resolve()
                for idx, d in enumerate(projs):
                    if d.resolve() == act_res:
                        active_idx = idx
                        break
            except Exception:
                pass

        # ২. সংখ্যা বা ক্রম (যেমন third-last, 3rd, ৩ নাম্বার, দুই নাম্বার, চতুর্থ)
        ord_words = [
            (("second", "2nd", "দ্বিতীয়", "দ্বিতীয়", "দুই"), 2),
            (("third", "3rd", "তৃতীয়", "তৃতীয়", "তিন"), 3),
            (("fourth", "4th", "চতুর্থ", "চার"), 4),
            (("fifth", "5th", "পঞ্চম", "পাঁচ"), 5),
            (("sixth", "6th", "ষষ্ঠ", "ছয়", "ছয়"), 6),
            (("seventh", "7th", "সপ্তম", "সাত"), 7),
            (("eighth", "8th", "অষ্টম", "আট"), 8),
            (("ninth", "9th", "নবম", "নয়", "নয়"), 9),
            (("tenth", "10th", "দশম", "দশ"), 10),
        ]
        ord_context_cues = (
            "last", "latest", "recent", "from last", "previous", "before", "older",
            "নম্বর", "নাম্বার", "তম", "শেষ থেকে", "আগের", "আগে", "nd", "rd", "th",
        )
        has_ord_cue = any(c in low_num for c in ord_context_cues)

        picked_rank = None
        for keys, val in ord_words:
            if any(k in low_num for k in keys):
                picked_rank = val
                break

        if picked_rank is None:
            m_pure = re.fullmatch(r"#?(\d{1,2})", low_num)
            if m_pure:
                picked_rank = int(m_pure.group(1))
            elif has_ord_cue:
                m_any = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\b", low_num)
                if m_any:
                    picked_rank = int(m_any.group(1))

        if picked_rank is not None and picked_rank >= 1:
            # 'first / প্রথম' (without last) মানে সবচেয়ে পুরোনো, নাহলে নতুন দিক থেকে N-তম
            if picked_rank == 1 and any(k in low_num for k in ("oldest", "সবচেয়ে পুরোনো", "সবচেয়ে পুরোনো", "একদম প্রথম")):
                return projs[-1]
            target_idx = min(picked_rank - 1, len(projs) - 1)
            return projs[target_idx]

        # ৩. 'আগেরটা / previous / তার আগের সাইট' -> বর্তমানে চালু সাইটের ঠিক আগেরটা (নাহলে ২ নাম্বার)
        prev_cues = (
            "previous", "prev", "before", "earlier", "prior", "older",
            "আগের", "তার আগের", "এর আগের", "আগেরটা", "আগেরটি",
        )
        if any(c in low_num for c in prev_cues):
            if active_idx >= 0:
                return projs[min(active_idx + 1, len(projs) - 1)]
            return projs[min(1, len(projs) - 1)]

        # ৪. 'পরেরটা / next' -> বর্তমানে চালু সাইটের ঠিক পরের নতুনটা
        if any(c in low_num for c in ("next", "newer", "পরের", "পরেরটা", "পরেরটি")):
            if active_idx > 0:
                return projs[active_idx - 1]
            return projs[0]

        # ৫. 'সবচেয়ে পুরোনো / oldest / প্রথমটা'
        if any(c in low_num for c in ("oldest", "earliest", "first-ever", "সবচেয়ে পুরোনো", "সবচেয়ে পুরোনো", "একদম প্রথম", "প্রথম সাইট")):
            return projs[-1]

        # ৬. 'সর্বশেষ / latest / newest'
        if any(c in low_num for c in ("latest", "newest", "last", "সর্বশেষ", "শেষের", "সবচেয়ে নতুন", "সবচেয়ে নতুন")):
            return projs[0]

        # ৭. নামের অংশ বা টোকেন মিলিয়ে খোঁজা (বাংলা-ইংরেজি ম্যাপসহ)
        bn_to_en = {
            "পোর্টফোলিও": "portfolio",
            "রেস্টুরেন্ট": "restaurant",
            "নিউজ": "news",
            "টিক-ট্যাক-টো": "tictactoe",
            "টিকট্যাকটো": "tictactoe",
            "কফি": "coffee",
            "ওয়েদার": "weather",
            "ওয়েদার": "weather",
            "অন্তরা": "auntora",
        }
        norm_q = low
        for bk, ev in bn_to_en.items():
            norm_q = norm_q.replace(bk, ev)

        # সরাসরি সাবস্ট্রিং ম্যাচ
        for d in projs:
            if norm_q in d.name.lower():
                return d

        tokens = [t for t in re.split(r"[^a-z0-9]+", norm_q) if len(t) >= 2]
        if tokens:
            best_dir = None
            best_score = 0
            for d in projs:
                dn = d.name.lower()
                score = sum(1 for t in tokens if t in dn)
                if score > best_score:
                    best_score = score
                    best_dir = d
            if best_dir is not None and best_score > 0:
                return best_dir

        return projs[0]

    def launch_project(
        self,
        project_query: str = "",
        port: int = 0,
        backend_port: int = 0,
        sid: int | None = None,
        abort_ev: threading.Event | None = None,
    ) -> tuple[bool, str]:
        project_dir = self._find_project_dir(project_query)
        if project_dir is None:
            return False, "ডেস্কটপের JARVIS_Websites ফোল্ডারে এখনো কোনো ওয়েবসাইট প্রজেক্ট পাওয়া যায়নি।"

        if not self._is_alive(sid, abort_ev):
            return False, "কাজটি বাতিল করা হয়েছে।"

        self._badge("LAUNCH 🚀")
        self._stop_previous_servers()

        try:
            chosen_front, front_shifted = self._pick_free_port(preferred=port, default_start=3000)
            chosen_back, _ = self._pick_free_port(
                preferred=backend_port,
                default_start=5000,
                exclude={chosen_front},
            )
        except Exception as e:
            return False, f"খালি পোর্ট খুঁজে পাওয়া যায়নি: {str(e)[:100]}"

        self._subtitle(f"'{project_dir.name}' চালু করছি (Frontend :{chosen_front}, Backend :{chosen_back})...")
        self._sync_frontend_api_url(project_dir, chosen_back)

        bp_data = {}
        bp_path = project_dir / "blueprint.json"
        if bp_path.exists():
            try:
                bp_data = json.loads(bp_path.read_text(encoding="utf-8"))
            except Exception:
                bp_data = {}
        self._write_launcher_and_readme(
            project_dir,
            bp_data or {"slug": project_dir.name, "brand_name": project_dir.name},
            frontend_port=chosen_front,
            backend_port=chosen_back,
        )

        node_bin = self._resolve_tool("node") or "node"
        npm_bin = self._resolve_tool("npm") or "npm"
        spawn_flags = WIN_NO_WINDOW if os.name == "nt" else 0

        # পুরোনো আটকে থাকা Next.js লক ফাইল থাকলে মুছে ফেলা (নাহলে next dev সাথে সাথে বন্ধ হয়ে যায়)
        for stale_lock in (
            project_dir / "frontend" / ".next" / "dev" / "lock",
            project_dir / "frontend" / ".next" / "lock",
        ):
            if stale_lock.exists():
                try:
                    stale_lock.unlink()
                    print(f"[WEB_BUILDER CLEANUP] Removed stale lock: {stale_lock.name}")
                except Exception:
                    pass

        back_env = dict(os.environ)
        back_env["PORT"] = str(chosen_back)
        back_env["JARVIS_ADMIN_PIN"] = os.environ.get("JARVIS_ADMIN_PIN", "1234").strip() or "1234"

        front_env = dict(os.environ)
        front_env["PORT"] = str(chosen_front)
        front_env["NEXT_PUBLIC_API_URL"] = f"http://localhost:{chosen_back}"

        be_log = project_dir / ".jarvis_backend.log"
        fe_log = project_dir / ".jarvis_frontend.log"

        def _tail_log(lp: Path, max_lines: int = 12) -> str:
            try:
                if lp.exists():
                    ls = lp.read_text(encoding="utf-8", errors="ignore").splitlines()
                    return "\n".join(ls[-max_lines:]).strip()
            except Exception:
                pass
            return ""

        try:
            with open(be_log, "w", encoding="utf-8", errors="ignore") as bf:
                p_back = subprocess.Popen(
                    [node_bin, "server.js"],
                    cwd=str(project_dir / "backend"),
                    env=back_env,
                    stdout=bf,
                    stderr=subprocess.STDOUT,
                    creationflags=spawn_flags,
                )
            self._running_procs.append(p_back)

            if not self._wait_for_backend(p_back, chosen_back, timeout=14.0):
                b_tail = _tail_log(be_log)
                if b_tail:
                    print(f"[WEB_BUILDER BACKEND LOG]\n{b_tail}")
                self._stop_previous_servers()
                return False, f"ব্যাকএন্ড সার্ভার পোর্ট {chosen_back}-এ চালু হতে পারেনি।"

            with open(fe_log, "w", encoding="utf-8", errors="ignore") as ff:
                p_front = subprocess.Popen(
                    [npm_bin, "run", "dev", "--", "-p", str(chosen_front)],
                    cwd=str(project_dir / "frontend"),
                    env=front_env,
                    stdout=ff,
                    stderr=subprocess.STDOUT,
                    creationflags=spawn_flags,
                )
            self._running_procs.append(p_front)

            self._subtitle(f"http://localhost:{chosen_front} রেডি হওয়ার জন্য অপেক্ষা করছি...")
            ok_front, status_code = self._wait_for_frontend(p_front, chosen_front, timeout=45.0)
            if not ok_front:
                f_tail = _tail_log(fe_log)
                if f_tail:
                    print(f"[WEB_BUILDER FRONTEND LOG]\n{f_tail}")
                self._stop_previous_servers()
                if status_code >= 500:
                    return False, f"ফ্রন্টএন্ড পেজে কোড এরর (HTTP {status_code}) পাওয়া গেছে।"
                return False, f"ফ্রন্টএন্ড সার্ভার পোর্ট {chosen_front}-এ চালু হতে পারেনি।"

            self.active_project_dir = project_dir
            self.active_front_port = chosen_front
            self.active_back_port = chosen_back

            url = f"http://localhost:{chosen_front}"
            if runtime_verifier is not None:
                is_game_site = (
                    bool((bp_data or {}).get("is_game", False))
                    or ("game" in str((bp_data or {}).get("project_kind", "")).lower())
                    or str((bp_data or {}).get("game_mode", "none")).lower() not in ("", "none")
                )
                self._subtitle("ব্রাউজারে খোলার আগে হোম ও অ্যাডমিন পেজ যাচাই করছি ($0)...")
                ok_rt, rt_issues = runtime_verifier.verify_live_site(
                    url,
                    f"http://localhost:{chosen_back}",
                    is_game=is_game_site,
                )
                if ok_rt:
                    print(f"[WEB_BUILDER HEALTH CHECK] PASS -> {url} (game={is_game_site})")
                else:
                    print(f"[WEB_BUILDER HEALTH WARN] {rt_issues}")
                    fe_dir = project_dir / "frontend"
                    has_src_chk = (fe_dir / "src" / "app").exists()
                    if self._local_zero_credit_autofix(fe_dir, has_src_chk, bp_data or {}) > 0:
                        time.sleep(2.0)
                        ok_rt, rt_issues = runtime_verifier.verify_live_site(
                            url,
                            f"http://localhost:{chosen_back}",
                            is_game=is_game_site,
                        )
                        print(f"[WEB_BUILDER HEALTH RECHECK] ok={ok_rt} issues={rt_issues}")
                    if not ok_rt and any("Page / " in x for x in rt_issues):
                        self._stop_previous_servers()
                        return False, f"পেজ চালুর সময় রানটাইম এরর ধরা পড়েছে: {rt_issues[0]}"
            webbrowser.open(url)

            if front_shifted and port:
                return True, f"পোর্ট {port} ব্যস্ত ছিল, তাই খালি পোর্ট {chosen_front}-এ '{project_dir.name}' চালু করে ব্রাউজারে খুলে দিয়েছি।"
            if not port and chosen_front != 3000:
                return True, f"পোর্ট 3000 ব্যস্ত থাকায় খালি পোর্ট {chosen_front}-এ '{project_dir.name}' চালু করে ব্রাউজারে খুলে দিয়েছি।"
            return True, f"'{project_dir.name}' ওয়েবসাইট পোর্ট {chosen_front}-এ চালু করে ব্রাউজারে খুলে দিয়েছি।"
        except Exception as e:
            self._stop_previous_servers()
            return False, f"ওয়েবসাইট চালু করতে সমস্যা হয়েছে: {str(e)[:120]}"

    def build_website(
        self,
        prompt: str,
        site_name: str = "",
        style_hint: str = "",
        language: str = "auto",
        quality: str = "medium",
        auto_launch: bool = True,
        port: int = 0,
        backend_port: int = 0,
        owner_context: str = "",
        sid: int | None = None,
        abort_ev: threading.Event | None = None,
    ) -> tuple[bool, str]:
        ok_node, node_msg = self.check_node_toolchain()
        if not ok_node:
            return False, node_msg

        if not self._is_alive(sid, abort_ev):
            return False, "কাজটি বাতিল করা হয়েছে।"

        tier = normalize_quality(quality)

        try:
            blueprint = self.generate_plan(
                prompt=prompt,
                site_name=site_name,
                style_hint=style_hint,
                language=language,
                quality=tier,
                owner_context=owner_context,
            )
        except Exception as e:
            return False, f"ওয়েবসাইট প্ল্যান করতে সমস্যা হয়েছে: {str(e)[:120]}"

        self.websites_dir.mkdir(parents=True, exist_ok=True)
        base_slug = blueprint["slug"]
        project_dir = self.websites_dir / base_slug
        counter = 2
        while project_dir.exists():
            project_dir = self.websites_dir / f"{base_slug}-{counter}"
            counter += 1
        blueprint["slug"] = project_dir.name
        project_dir.mkdir(parents=True, exist_ok=True)

        needs_photos = bool(blueprint.get("needs_photos", False))
        if needs_photos:
            self._badge("IMAGES 🖼️")
            self._subtitle("ওয়েবসাইটের জন্য মানানসই ছবি সংগ্রহ করছি...")
        images = wa.fetch_project_images(
            slug=blueprint["slug"],
            image_slots=blueprint.get("image_slots", []),
            needs_photos=needs_photos,
            pexels_api_key=self.pexels_api_key,
        )

        ok_back, back_msg, server_code, seed_snapshot = self.build_backend(
            project_dir, blueprint, images, quality=tier, sid=sid, abort_ev=abort_ev
        )
        if not ok_back:
            return False, back_msg

        ok_front, front_msg, has_src = self.build_frontend(
            project_dir,
            blueprint,
            images,
            server_code=server_code,
            seed_snapshot=seed_snapshot,
            quality=tier,
            sid=sid,
            abort_ev=abort_ev,
        )
        if not ok_front:
            return False, front_msg

        self._save_manifest(project_dir, blueprint, images, has_src=has_src)
        self._write_launcher_and_readme(project_dir, blueprint)
        self.active_project_dir = project_dir

        brand = blueprint["brand_name"]
        tier_bn = "হাই" if tier == "high" else "মিডিয়াম"
        page_count = len(blueprint.get("pages", []))

        if auto_launch and self._is_alive(sid, abort_ev):
            ok_launch, launch_msg = self.launch_project(
                project_query=project_dir.name,
                port=port,
                backend_port=backend_port,
                sid=sid,
                abort_ev=abort_ev,
            )
            if ok_launch:
                self._save_manifest(
                    project_dir,
                    blueprint,
                    images,
                    has_src=has_src,
                    front_port=self.active_front_port,
                    back_port=self.active_back_port,
                )
                return True, f"{tier_bn} কোয়ালিটিতে {brand}-এর {page_count} পেজের ওয়েবসাইট তৈরি হয়ে গেছে। {launch_msg}"
            return True, (
                f"{tier_bn} কোয়ালিটিতে {brand}-এর ওয়েবসাইট তৈরি হয়েছে, তবে অটো-লঞ্চে সমস্যা হয়েছে ({launch_msg})। "
                "ফোল্ডারের start_site.bat ক্লিক করে চালু করতে পারো।"
            )

        return True, (
            f"{tier_bn} কোয়ালিটিতে {brand}-এর {page_count} পেজের ওয়েবসাইট তৈরি করে "
            f"ডেস্কটপের JARVIS_Websites/{project_dir.name} ফোল্ডারে সেভ করেছি।"
        )

    def edit_website(
        self,
        instruction: str,
        project_query: str = "",
        image_query: str = "",
        local_image: str = "",
        quality: str = "medium",
        sid: int | None = None,
        abort_ev: threading.Event | None = None,
    ) -> tuple[bool, str]:
        import web_editor
        return web_editor.edit_website_live(
            builder=self,
            instruction=instruction,
            project_query=project_query,
            image_query=image_query,
            local_image=local_image,
            quality=quality,
            sid=sid,
            abort_ev=abort_ev,
        )

    def undo_last_edit(self, project_query: str = "") -> tuple[bool, str]:
        import web_editor
        return web_editor.undo_last_website_edit(builder=self, project_query=project_query)
    def export_project_zip(self, project_query: str = "") -> tuple[bool, str]:
        """node_modules ও .next বাদ দিয়ে হালকা, শেয়ার করার মতো ZIP ফাইল ডেস্কটপে সেভ করে ($0 খরচ)।"""
        import zipfile

        project_dir = self._find_project_dir(project_query)
        if project_dir is None:
            return False, "এক্সপোর্ট করার মতো কোনো ওয়েবসাইট প্রজেক্ট পাওয়া যায়নি।"

        out_dir = Path.home() / "Desktop" / "JARVIS_Exports"
        out_dir.mkdir(parents=True, exist_ok=True)
        zip_path = out_dir / f"{project_dir.name}.zip"

        skip_dirs = {"node_modules", ".next", ".git", ".jarvis_backups", "__pycache__", "dist", "build"}
        file_cnt = 0
        try:
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for fp in project_dir.rglob("*"):
                    if not fp.is_file():
                        continue
                    rel = fp.relative_to(project_dir)
                    if any(part in skip_dirs for part in rel.parts):
                        continue
                    zf.write(fp, arcname=str(Path(project_dir.name) / rel))
                    file_cnt += 1
            size_kb = max(1, int(zip_path.stat().st_size / 1024))
            return True, (
                f"'{project_dir.name}' প্রজেক্টের {file_cnt}টি ফাইল নিয়ে মাত্র {size_kb} কিলোবাইটের "
                f"হালকা জিপ ফাইল ডেস্কটপের JARVIS_Exports ফোল্ডারে সেভ করে দিয়েছি।"
            )
        except Exception as e:
            return False, f"জিপ বানাতে একটু সমস্যা হয়েছে: {str(e)[:100]}"

    def get_phone_share_info(self) -> tuple[bool, str]:
        """একই Wi-Fi-এ ফোন বা অন্য ডিভাইস থেকে চালু থাকা সাইট দেখার লিংক বের করে ($0 খরচ)।"""
        import socket

        if not getattr(self, "active_front_port", 0):
            return False, "এখন কোনো ওয়েবসাইট চালু নেই। আগে কোনো সাইট চালু করো, তারপর ফোনের লিংক দিচ্ছি।"

        lan_ip = "127.0.0.1"
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            lan_ip = s.getsockname()[0]
            s.close()
        except Exception:
            pass

        port = int(self.active_front_port)
        url = f"http://{lan_ip}:{port}"
        proj_name = self.active_project_dir.name if getattr(self, "active_project_dir", None) else "সাইটটি"
        print(f"[JARVIS PHONE SHARE] {proj_name} -> {url}")
        return True, f"একই ওয়াই-ফাইয়ে থাকা ফোনের ব্রাউজারে {url} লিখলেই '{proj_name}' সরাসরি দেখতে পারবে। লিংকটা স্ক্রিনেও দেখিয়ে দিয়েছি।"

    def list_saved_projects(self) -> tuple[bool, str]:
        """ডেস্কটপের JARVIS_Websites ফোল্ডারে সেভ থাকা সব সাইটের তালিকা দেয় ($0 খরচ)।"""
        root = getattr(self, "projects_root", None) or (Path.home() / "Desktop" / "JARVIS_Websites")
        if not root.exists():
            return False, "ডেস্কটপের JARVIS_Websites ফোল্ডারে এখনো কোনো ওয়েবসাইট সেভ করা নেই।"

        projs = [
            d for d in sorted(root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
            if d.is_dir() and ((d / "frontend").exists() or (d / "backend").exists())
        ]
        if not projs:
            return False, "এখনো কোনো ওয়েবসাইট প্রজেক্ট তৈরি করা হয়নি।"

        names = [p.name for p in projs[:6]]
        print("[JARVIS SAVED PROJECTS]", ", ".join(p.name for p in projs))
        joined = ", ".join(names)
        extra = f" (আরও {len(projs) - 6}টি আছে)" if len(projs) > 6 else ""
        return True, f"তোমার ডেস্কটপে মোট {len(projs)}টি সাইট সেভ আছে: {joined}{extra}। যেকোনোটার নাম বলে চালু করতে বললেই খুলে দেবো।"


