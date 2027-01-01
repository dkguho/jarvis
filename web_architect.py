import json
import os
import re
import shutil
import time
from pathlib import Path

import requests

SAFE_GOOGLE_FONTS = {
    "Hind_Siliguri": {"weights": ["400", "500", "600", "700"], "subsets": ["bengali", "latin"]},
    "Fraunces": {"weights": ["400", "500", "600", "700"], "subsets": ["latin"]},
    "Playfair_Display": {"weights": ["400", "500", "600", "700"], "subsets": ["latin"]},
    "Plus_Jakarta_Sans": {"weights": ["400", "500", "600", "700"], "subsets": ["latin"]},
    "DM_Sans": {"weights": ["400", "500", "600", "700"], "subsets": ["latin"]},
    "Inter": {"weights": ["400", "500", "600", "700"], "subsets": ["latin"]},
    "Manrope": {"weights": ["400", "500", "600", "700"], "subsets": ["latin"]},
    "Space_Grotesk": {"weights": ["400", "500", "600", "700"], "subsets": ["latin"]},
    "Syne": {"weights": ["500", "600", "700", "800"], "subsets": ["latin"]},
    "Lora": {"weights": ["400", "500", "600", "700"], "subsets": ["latin"]},
    "Outfit": {"weights": ["400", "500", "600", "700"], "subsets": ["latin"]},
    "Sora": {"weights": ["400", "500", "600", "700"], "subsets": ["latin"]},
}

SAFE_LUCIDE_ICONS = (
    "ArrowLeft, ArrowRight, ArrowUpRight, Award, Bell, BookOpen, Calendar, Check, CheckCircle2, "
    "ChevronDown, ChevronLeft, ChevronRight, Circle, Clock, Cloud, CloudDrizzle, CloudLightning, "
    "CloudRain, CloudSnow, Code, Coffee, Compass, Droplets, ExternalLink, Eye, Filter, Flame, Gauge, "
    "Globe, Heart, Home, Layers, LayoutGrid, Link2, ListChecks, Mail, MapPin, Menu, Minus, Moon, "
    "Phone, Plus, RefreshCw, Search, Send, Settings, ShieldCheck, ShoppingBag, SlidersHorizontal, "
    "Sparkles, Star, Sun, Sunrise, Sunset, Tag, Thermometer, Trash2, TrendingUp, Users, Wind, X, Zap"
)

CLIENT_CODE_CUES = (
    "useState", "useEffect", "useRef", "useMemo", "useCallback",
    "usePathname", "useRouter", "useSearchParams",
    "motion/react", "AnimatePresence", "onClick=", "onChange=", "onSubmit=",
)

PLAN_SYSTEM_PROMPT = """You are a world-class creative director and full-stack software architect.
Plan a bespoke, premium, studio-grade multi-page website or web app for ANY domain the user asks for.
Return ONLY a single valid JSON object. No markdown fences, no text outside JSON.

CORE RULES (FOR ALL WEBSITE TYPES):
1. OWNER IDENTITY vs BUSINESS BRAND (CRITICAL):
   - You will receive an `Owner Profile` from JARVIS memory.
   - If the request is for a PERSONAL site (portfolio, personal blog, resume, personal dashboard/planner, or says "my / আমার"), ALWAYS use the real user's name and real saved facts from `Owner Profile`—NEVER invent a stranger's name like "Arpan Roy" or "Nadia Reyes"!
   - If the request is for a BUSINESS / store / cafe / clinic / SaaS / event without a given name, invent a grounded, realistic brand name (NEVER use cliches like Nexus, Aura, Lumina, Aether, Nova).
2. DYNAMIC DOMAIN ARCHITECTURE (NO FIXED TEMPLATES):
   - Match layout, pages, tables, and features 100% to the requested industry:
     * Store / Bakery / Restaurant -> visual hero, category filters, working cart/order or booking in SQLite, craft story, contact.
     * Portfolio / Studio / Agency -> editorial hero, asymmetric Bento project gallery with case-study modal, real skills/services, contact form.
     * Utility / Weather / Task / Budget / Habit App -> zero marketing fluff, zero stock photos; open directly into a crisp interactive app with live stats, working CRUD in SQLite (or free Open-Meteo API for weather).
     * Clinic / Salon / Gym / Course / Event / Blog / SaaS -> domain-specific schedules, packages, reader modals, or interactive calculators/toggles saved in SQLite.
3. PAGE COUNT & CLEAN STRUCTURE:
   - Brand sites, stores, hospitality, portfolios, clinics, courses, blogs: 3 to 4 clean App Router pages (`/` plus 2-3 natural routes).
   - Utility apps (weather, task, expense tracker): 1 to 2 focused pages.
   - Keep the Home page (`/`) focused on 3-4 strong sections; put full lists, deep stories, and forms on their own pages so nothing feels crammed.
4. STRICT LANGUAGE PURITY & NATURAL COPY:
   - Bengali request -> `language="bn"`, fonts `Hind_Siliguri`, currency `"৳"`. Every brand line, nav label, heading, and seed row MUST be warm, natural everyday Bengali (never robotic literal translations, never English mixed into Bengali footers/headings).
   - English request -> `language="en"`, strong Google Font pairing from allowed list, currency `"$"`.
   - Allowed Google Fonts ONLY: Hind_Siliguri, Fraunces, Playfair_Display, Plus_Jakarta_Sans, DM_Sans, Inter, Manrope, Space_Grotesk, Syne, Lora, Outfit, Sora.
5. PHOTOS & COLOR DISCIPLINE:
   - Pick a refined 60-30-10 palette with crisp contrast. NEVER use default purple/indigo/pink gradients or neon glow unless asked.
   - `needs_photos=false` for utility apps, weather apps, task/budget trackers, calculators, and pure dashboards.
   - `needs_photos=true` for portfolios, cafes, bakeries, restaurants, stores, clinics, travel, salons, gyms, blogs, and events. Provide 6 to 8 clean, studio-grade English `image_slots`.

Return EXACTLY this JSON structure:
{
  "slug": "short-kebab-case-name",
  "brand_name": "Real User Name (for personal sites) OR Realistic Brand Name",
  "tagline": "Short crisp natural tagline",
  "language": "bn or en",
  "project_kind": "e.g. bakery, ecommerce, weather_app, task_app, portfolio, clinic, saas, blog",
  "needs_photos": true,
  "uses_live_public_api": "none or description e.g. Open-Meteo free weather API",
  "layout_direction": "2-3 sentences describing the bespoke layout rhythm, visual depth, and key interactions for this exact domain",
  "palette": {
    "bg": "#FAF7F2",
    "surface": "#FFFFFF",
    "surface_alt": "#F2ECE3",
    "ink": "#1C1917",
    "muted": "#57534E",
    "accent": "#9A3412",
    "accent_ink": "#FFFFFF",
    "border": "#E5DDD3"
  },
  "fonts": {
    "display": "Fraunces",
    "body": "Plus_Jakarta_Sans"
  },
  "pages": [
    {
      "route": "/",
      "file": "app/page.js",
      "nav_label": "Home",
      "purpose": "Exact 3-4 rich sections and interactions on this page"
    }
  ],
  "database_tables": [
    {
      "name": "table_name",
      "columns": ["id INTEGER PRIMARY KEY AUTOINCREMENT", "title TEXT NOT NULL"],
      "seed_summary": "5-6 realistic, unique, complete sample rows (every row must have its own distinct description)"
    }
  ],
  "api_routes": [
    "GET /api/health",
    "GET /api/...",
    "POST /api/...",
    "PATCH /api/.../:id",
    "DELETE /api/.../:id"
  ],
  "image_slots": [
    {"key": "hero", "query": "clean studio english photo search query", "width": 1400, "height": 1000}
  ]
}"""

BACKEND_FILEBLOCK_PROMPT = """You are a senior Node.js 22 backend engineer.
Generate `backend/db.js` and `backend/server.js` for Express 5 + built-in `node:sqlite`.

OUTPUT FORMAT (CRITICAL):
Wrap each file cleanly using these exact markers. Output NOTHING outside markers:

===FILE: backend/db.js===
// complete CommonJS code
===END_FILE===

===FILE: backend/server.js===
// complete CommonJS code
===END_FILE===

STRICT TECHNICAL RULES:
1. Pure CommonJS (`require`, `module.exports`). NO ES modules, NO TypeScript.
2. Only use Node built-ins (`path`, `node:sqlite`, global `fetch`) plus `express` and `cors`.
3. In `backend/db.js`:
   - Initialize SQLite exactly like this:
     const path = require("path");
     const sqlite = require("node:sqlite");
     const SqliteDB = sqlite.Database || sqlite.DatabaseSync;
     const db = new SqliteDB(path.join(__dirname, "database.sqlite"));
   - Create every table from the blueprint using `CREATE TABLE IF NOT EXISTS`.
   - Auto-seed 5 to 6 RICH, realistic, UNIQUE rows in every main table (NEVER repeat the same placeholder text across rows!).
   - Match the exact language of the blueprint (`bn` -> natural everyday Bengali; `en` -> natural English).
   - If `needs_photos` is true, assign real URLs from the provided Images map into `image_url`.
   - Export `{ db }`.
4. In `backend/server.js`:
   - Require `express`, `cors`, and `{ db } = require("./db")`.
   - Use `app.use(cors())` and `app.use(express.json())`.
   - EXPRESS 5 SAFETY: NEVER use bare `*` routes.
   - Include `GET /api/health` returning `{ ok: true, brand: "...", timestamp: new Date().toISOString() }`.
   - Implement ALL API routes cleanly (`GET`, `POST`, `PATCH`, `DELETE`).
   - ALWAYS wrap `Number(result.lastInsertRowid)` and `Number(result.changes || 0)` — NEVER send raw BigInt to JSON!
   - Add 404 and 500 JSON handlers and listen on `const PORT = Number(process.env.PORT) || 5000;`."""

SHARED_UI_FILEBLOCK_PROMPT = """You are an award-winning UI designer and senior Next.js 16 engineer.
Build the shared navigation and footer components for a multi-page Next.js 16 (App Router, pure JavaScript) site:
1. `components/Navbar.jsx`
2. `components/Footer.jsx`

OUTPUT FORMAT (CRITICAL):
Output ONLY these two file blocks with no text outside:

===FILE: components/Navbar.jsx===
"use client";
// code
===END_FILE===

===FILE: components/Footer.jsx===
"use client";
// code
===END_FILE===

STRICT RULES:
1. Pure JavaScript ONLY. NO TypeScript syntax. Line 1 MUST be `"use client";`.
2. Import `Link` from `"next/link"` and `usePathname` from `"next/navigation"`.
3. Import animations ONLY from `"motion/react"`. NEVER import from `"framer-motion"`.
4. Only import icons from `"lucide-react"` using ONLY this safe list:
   __SAFE_ICONS__
5. LANGUAGE & TYPOGRAPHY DISCIPLINE:
   - Use ONE consistent language across both Navbar and Footer matching `blueprint.language`.
   - If `language === "bn"`: NEVER use Tailwind `tracking-wide`, `tracking-wider`, or `tracking-widest` (letter spacing breaks Bengali script!). NEVER write meta-tags like "BN LANGUAGE" or "Crafted with care - EN".
6. DESIGN POLISH:
   - Use our theme variables (`bg-[var(--color-bg)]`, `bg-[var(--color-surface)]`, `bg-[var(--color-surface-alt)]`, `text-[var(--color-ink)]`, `text-[var(--color-muted)]`, `bg-[var(--color-accent)]`, `text-[var(--color-accent)]`, `text-[var(--color-accent-ink)]`, `border-[var(--color-border)]`, `font-display`).
   - `Navbar.jsx`: single clean sticky translucent bar (`backdrop-blur-md`), distinctive brand lockup, ALL blueprint pages with animated active indicator (`layoutId="activeNavLink"`), one clear CTA button, and smooth mobile menu (`AnimatePresence`).
   - `Footer.jsx`: clean multi-column editorial footer in the EXACT same language as the site, with brand summary, page links, and real copyright row.
   - Neither component takes required props (`export default function Navbar()` / `export default function Footer()`).
   - Keep each file clean and complete (70-130 lines)."""

PAGE_FILEBLOCK_PROMPT = """You are an award-winning creative director and senior Next.js 16 frontend engineer.
Write ONE extraordinary, studio-grade, deeply interactive Next.js App Router page file in pure JavaScript (NO TypeScript) for ANY domain.

OUTPUT FORMAT (CRITICAL):
Output ONLY the requested file block with NO text outside markers:

===FILE: __TARGET_FILE__===
"use client";
// complete React page code
===END_FILE===

UNIVERSAL PREMIUM QUALITY RULES (APPLY TO EVERY WEBSITE TYPE):
1. ZERO EMPTY SECTIONS — INSTANT REAL DATA:
   - ALWAYS import `{ SEED_DATA } from "@/lib/seedData";` and initialize every list state directly from its exact table key in `SEED_DATA` (e.g., `useState(SEED_DATA.items || [])` using the EXACT keys shown in `SEED_DATA` schema).
   - ALSO fetch live updates from `${API_BASE}/api/...` inside `useEffect`, only replacing state when the API returns a non-empty array or valid object.
   - NEVER show empty placeholder messages like "will appear here" or empty sections on initial load!
2. ZERO DUPLICATE HEADERS OR CLUTTER:
   - RootLayout ALREADY renders the site `Navbar` and `Footer`.
   - NEVER render a second `<header>`, `<nav>`, sticky sub-navbar, fake dark-mode bar, or random floating back-to-top/chat buttons inside any page!
3. REAL PHOTOGRAPHY vs CLEAN APP UI:
   - If `blueprint.needs_photos` is true, import `{ SITE_IMAGES } from "@/lib/siteImages";` and render real `<img src={...} alt={...} className="h-full w-full object-cover ..." />` frames in the Hero and cards. NEVER draw empty boxes or big letter monograms in place of photos.
   - If `blueprint.needs_photos` is false (apps/dashboards/weather), DO NOT use `<img>` tags—build crisp interactive tools, live stats cards, icons, and visual progress/chart bars.
4. STUDIO-GRADE VISUAL CRAFT & MICRO-DETAILS:
   - Use asymmetric **Bento Grids** (`md:grid-cols-12` pairing `md:col-span-7` with `md:col-span-5`, or a featured hero card + compact cards) instead of monotonous identical boxes.
   - Layer surfaces cleanly (`bg-[var(--color-surface)]` over `bg-[var(--color-bg)]`, hairline `border-[var(--color-border)]`, hover elevation `hover:-translate-y-1 hover:shadow-lg transition`, image zoom `group-hover:scale-105`).
   - Star ratings MUST be filled (`className="h-4 w-4 fill-current text-[var(--color-accent)]"`)—never hollow empty stars that look like 0/5!
   - Every card MUST have its own unique, realistic title and description—NEVER copy-paste the same generic sentence across cards.
   - NO default purple/indigo/pink gradients, NO neon glow.
5. STRICT LANGUAGE PURITY:
   - Match `blueprint.language` 100% across EVERY label, button, placeholder, and heading.
   - If `language === "bn"`: write natural everyday Bengali (never awkward literal translations), use `leading-[1.35]` on headings, and NEVER use `tracking-wide`, `tracking-wider`, or `tracking-widest`.
6. STRICT TECHNICAL RULES:
   - Line 1 MUST be `"use client";`. Pure JavaScript ONLY (no TypeScript).
   - Define `const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:5000";` matching the exact API Contract.
   - Animations ONLY from `"motion/react"`. Use `Link` from `"next/link"` for internal routes.
   - Only import icons from `"lucide-react"` using ONLY this safe list:
     __SAFE_ICONS__
   - Keep code crisp, rich, and COMPLETE between 150 and 245 lines, ending cleanly with `}`."""

DEBUG_FIX_PROMPT = """You are a senior full-stack debugger fixing a build or syntax error in a Next.js 16 (JavaScript) + Express 5 project.

OUTPUT FORMAT (CRITICAL):
Return ONLY the fixed file(s) using exact file markers. No text outside markers:

===FILE: exact/relative/path===
// complete fixed file content
===END_FILE===

RULES:
- Fix the exact error cleanly while KEEPING all visual richness, `@/lib/seedData` initial state, `@/lib/siteImages` real photos, and API calls intact.
- Pure JavaScript ONLY (no TypeScript), `"use client";` on line 1 for interactive React files, `"motion/react"` for animations, and only real icons from `lucide-react`."""

LIVE_EDIT_PROMPT = """You are an expert Next.js 16 (JavaScript) + Express 5 developer making a surgical LIVE EDIT to an existing running website.

OUTPUT FORMAT (CRITICAL):
Return ONLY the modified file(s) using exact file markers (do NOT rewrite untouched files). No text outside markers:

===FILE: exact/relative/path===
// complete updated file content
===END_FILE===

RULES:
- Keep ALL existing working features, routes, API calls, and overall design intact unless the user explicitly asked to change them.
- If a replacement image URL or local `/uploads/...` path is provided, put that exact path/URL in the requested image slot (`lib/siteImages.js` and/or the page `<img>`).
- If changing colors or theme, update `app/globals.css` (`@theme` and `:root` variables) cleanly.
- Pure JavaScript ONLY (no TypeScript), `"use client";` on line 1 for client components, `"motion/react"` for animations."""


def slugify_name(text: str, fallback: str = "jarvis-site") -> str:
    raw = re.sub(r"[^a-zA-Z0-9\s\-_]", " ", (text or "").lower())
    slug = re.sub(r"[\s_]+", "-", raw).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)
    return slug[:36].strip("-") or fallback


def js_safe_json(obj) -> str:
    return (
        json.dumps(obj, ensure_ascii=False)
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def resolve_font_config(raw_name: str, is_bn: bool, is_display: bool) -> tuple[str, dict]:
    clean = re.sub(r"\s+", "_", (raw_name or "").strip())
    if clean in SAFE_GOOGLE_FONTS:
        return clean, SAFE_GOOGLE_FONTS[clean]
    if is_bn:
        return "Hind_Siliguri", SAFE_GOOGLE_FONTS["Hind_Siliguri"]
    default_name = "Fraunces" if is_display else "Plus_Jakarta_Sans"
    return default_name, SAFE_GOOGLE_FONTS[default_name]


def extract_json_object(raw_text: str) -> dict | None:
    txt = (raw_text or "").strip()
    if not txt:
        return None
    fenced = re.findall(r"\x60{3}(?:json)?\s*([\s\S]*?)\s*\x60{3}", txt, flags=re.IGNORECASE)
    if fenced:
        txt = max(fenced, key=len).strip()
    try:
        obj = json.loads(txt)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass

    start = txt.find("{")
    end = txt.rfind("}")
    if start != -1 and end > start:
        try:
            obj = json.loads(txt[start : end + 1])
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return None


def extract_api_contract(server_code: str) -> str:
    """পুরো server.js না পাঠিয়ে শুধু আসল API রাউটগুলোর সংক্ষিপ্ত লিস্ট বের করে (৭০% টোকেন বাঁচায়)।"""
    routes = []
    route_re = re.compile(r'app\.(get|post|put|patch|delete)\s*\(\s*["\']([^"\']+)["\']', flags=re.IGNORECASE)
    for m in route_re.finditer(server_code or ""):
        line = f"{m.group(1).upper()} {m.group(2)}"
        if line not in routes:
            routes.append(line)

    # রেসপন্স কী (যেমন { projects: rows }) সংক্ষেপে তুলে ধরা
    resp_keys = sorted(set(re.findall(r'res(?:\.status\(\d+\))?\.json\(\s*\{\s*([a-zA-Z0-9_]+)\s*:', server_code or "")))
    out = "API Routes:\n" + ("\n".join(f"- {r}" for r in routes) if routes else "- GET /api/health")
    if resp_keys:
        out += "\nJSON Response Keys used by server: " + ", ".join(resp_keys[:12])
    return out


def build_seed_schema_preview(seed_data: dict) -> str:
    """SQLite টেবিলের নাম ও প্রতি টেবিলের ১টা করে স্যাম্পল রো দেখায় যাতে API ও কলামের নাম ১০০% মেলে।"""
    if not isinstance(seed_data, dict) or not seed_data:
        return "SEED_DATA = {}"
    preview = {}
    for table, rows in seed_data.items():
        if isinstance(rows, list):
            preview[table] = {
                "count": len(rows),
                "sample_row": rows[0] if rows else {},
            }
    return json.dumps(preview, ensure_ascii=False, indent=2)


def _strip_inner_fences(content: str) -> str:
    s = (content or "").strip()
    blocks = re.findall(r"\x60{3}[a-zA-Z0-9_-]*\s*\n([\s\S]*?)\x60{3}", s)
    if blocks:
        s = max(blocks, key=len).strip()
    else:
        s = re.sub(r"^\x60{3}[a-zA-Z0-9_-]*\s*", "", s)
        s = re.sub(r"\s*\x60{3}$", "", s).strip()
    return s


def sanitize_code_for_path(rel_path: str, code: str) -> str:
    cleaned = _strip_inner_fences(code)
    low = rel_path.lower()

    if low.endswith((".js", ".jsx", ".mjs")):
        cleaned = cleaned.replace('"framer-motion"', '"motion/react"').replace("'framer-motion'", "'motion/react'")
        cleaned = re.sub(r"^\s*import\s+type\s+.*?;\s*\n", "", cleaned, flags=re.MULTILINE)

        is_backend = low.startswith("backend/")
        if not is_backend and any(cue in cleaned for cue in CLIENT_CODE_CUES):
            first_line = cleaned.splitlines()[0].strip() if cleaned.splitlines() else ""
            if '"use client"' not in first_line and "'use client'" not in first_line:
                cleaned = '"use client";\n\n' + cleaned

    return cleaned.strip() + "\n"


def normalize_rel_path(raw_path: str) -> str:
    p = (raw_path or "").strip().strip("`\"' ")
    p = p.replace("\\", "/")
    p = re.sub(r"^/+", "", p)
    parts = [part for part in p.split("/") if part and part not in (".", "..")]
    return "/".join(parts)


def parse_file_blocks(raw_text: str) -> dict[str, str]:
    """===FILE: path=== ও সাধারণ Markdown কোড ব্লক—দুটোই নির্ভরযোগ্যভাবে পড়ে।"""
    text = (raw_text or "").strip()
    if not text:
        return {}

    files: dict[str, str] = {}

    header_re = re.compile(
        r"(?:^|\n)[ \t]*(?://|#|\*)*[ \t]*(?:===|---)\s*FILE:\s*([^\r\n=`]+?)\s*(?:===|---)?[ \t]*(?:\n|$)",
        flags=re.IGNORECASE,
    )
    matches = list(header_re.finditer(text))
    if matches:
        for idx, m in enumerate(matches):
            rel = normalize_rel_path(m.group(1))
            if not rel:
                continue
            start_pos = m.end()
            next_start = matches[idx + 1].start() if (idx + 1 < len(matches)) else len(text)
            chunk = text[start_pos:next_start]

            end_marker = re.search(r"(?:===|---)\s*END_FILE\s*(?:===|---)?", chunk, flags=re.IGNORECASE)
            if end_marker:
                chunk = chunk[: end_marker.start()]

            cleaned = sanitize_code_for_path(rel, chunk)
            if cleaned.strip():
                files[rel] = cleaned
        if files:
            return files

    fence_re = re.compile(r"\x60{3}([^\r\n]*)\n([\s\S]*?)\x60{3}")
    path_re = re.compile(r"([A-Za-z0-9_\-./\[\]]+\.(?:js|jsx|mjs|css|json))")
    last_end = 0
    for m in fence_re.finditer(text):
        info = (m.group(1) or "").strip()
        body = (m.group(2) or "").strip()
        before = text[last_end : m.start()]
        last_end = m.end()
        if not body:
            continue

        found_path = ""
        pm = path_re.search(info)
        if pm:
            found_path = pm.group(1)
        else:
            first_line = body.splitlines()[0].strip() if body.splitlines() else ""
            if first_line.startswith(("//", "/*", "#")):
                pm2 = path_re.search(first_line)
                if pm2:
                    found_path = pm2.group(1)
            if not found_path:
                tail_lines = [ln.strip() for ln in before.splitlines() if ln.strip()][-2:]
                tail_txt = " ".join(tail_lines)
                pm3 = list(path_re.finditer(tail_txt))
                if pm3:
                    found_path = pm3[-1].group(1)

        if found_path:
            rel = normalize_rel_path(found_path)
            if rel:
                files[rel] = sanitize_code_for_path(rel, body)

    return files


def fetch_single_image(
    query: str,
    seed_key: str,
    width: int = 1200,
    height: int = 800,
    pexels_api_key: str = "",
    used_urls: set[str] | None = None,
) -> str:
    used = used_urls if used_urls is not None else set()
    w = max(400, min(1920, int(width or 1200)))
    h = max(300, min(1280, int(height or 800)))
    is_wide = w >= h

    # ১. Unsplash (সবচেয়ে সুন্দর স্টুডিও মানের ছবি)
    u_key = os.environ.get("UNSPLASH_ACCESS_KEY", "").strip()
    if u_key:
        try:
            r = requests.get(
                "https://api.unsplash.com/search/photos",
                headers={"Authorization": f"Client-ID {u_key}"},
                params={
                    "query": query,
                    "per_page": 6,
                    "orientation": "landscape" if is_wide else "portrait",
                },
                timeout=8.0,
            )
            if r.status_code == 200:
                for photo in r.json().get("results", []):
                    urls = photo.get("urls") or {}
                    cand = urls.get("regular") or urls.get("full") or ""
                    if cand and cand not in used:
                        used.add(cand)
                        return cand
        except Exception as e:
            print(f"[WEB_ARCHITECT UNSPLASH SKIP] {query}: {e}")

    # ২. Pixabay (দ্রুত ও ফ্রি ব্যাকআপ)
    px_key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if px_key:
        try:
            r = requests.get(
                "https://pixabay.com/api/",
                params={
                    "key": px_key,
                    "q": query[:95],
                    "image_type": "photo",
                    "orientation": "horizontal" if is_wide else "vertical",
                    "per_page": 6,
                    "safesearch": "true",
                },
                timeout=8.0,
            )
            if r.status_code == 200:
                for hit in r.json().get("hits", []):
                    cand = hit.get("largeImageURL") or hit.get("webformatURL") or ""
                    if cand and cand not in used:
                        used.add(cand)
                        return cand
        except Exception as e:
            print(f"[WEB_ARCHITECT PIXABAY SKIP] {query}: {e}")

    # ৩. Pexels (যদি আগে থেকে কী থাকে)
    p_key = (pexels_api_key or os.environ.get("PEXELS_API_KEY", "")).strip()
    if p_key:
        try:
            r = requests.get(
                "https://api.pexels.com/v1/search",
                headers={"Authorization": p_key},
                params={"query": query, "per_page": 6, "orientation": "landscape" if is_wide else "portrait"},
                timeout=8.0,
            )
            if r.status_code == 200:
                for photo in r.json().get("photos", []):
                    src = photo.get("src") or {}
                    cand = src.get("large2x") or src.get("large") or src.get("medium") or ""
                    if cand and cand not in used:
                        used.add(cand)
                        return cand
        except Exception as e:
            print(f"[WEB_ARCHITECT PEXELS SKIP] {query}: {e}")

    seed = slugify_name(f"{seed_key}-{query}", fallback="jarvis-img")
    url = f"https://picsum.photos/seed/{seed}/{w}/{h}"
    used.add(url)
    return url


def fetch_project_images(slug: str, image_slots: list[dict], needs_photos: bool = True, pexels_api_key: str = "") -> dict[str, str]:
    if not needs_photos:
        return {}
    slots = list(image_slots or [])
    if not slots:
        slots = [
            {"key": "hero", "query": slug.replace("-", " ") + " editorial", "width": 1400, "height": 1000},
            {"key": "feature", "query": slug.replace("-", " ") + " studio", "width": 1200, "height": 900},
            {"key": "item_1", "query": slug.replace("-", " ") + " craft", "width": 1000, "height": 750},
            {"key": "item_2", "query": slug.replace("-", " ") + " detail", "width": 1000, "height": 750},
            {"key": "item_3", "query": slug.replace("-", " ") + " minimal", "width": 1000, "height": 750},
            {"key": "item_4", "query": slug.replace("-", " ") + " design", "width": 1000, "height": 750},
        ]
    resolved: dict[str, str] = {}
    used_urls: set[str] = set()
    for idx, slot in enumerate(slots, start=1):
        key = str(slot.get("key") or f"img_{idx}").strip()
        query = str(slot.get("query") or slug.replace("-", " ")).strip()
        w = int(slot.get("width") or 1000)
        h = int(slot.get("height") or 750)
        resolved[key] = fetch_single_image(
            query=query,
            seed_key=f"{slug}-{key}-{idx}",
            width=w,
            height=h,
            pexels_api_key=pexels_api_key,
            used_urls=used_urls,
        )
    return resolved


def copy_local_image_to_public(local_path_or_name: str, frontend_dir: Path) -> str | None:
    raw = (local_path_or_name or "").strip().strip('"\'')
    if not raw:
        return None

    candidates = [
        Path(raw).expanduser(),
        Path.home() / "Desktop" / raw,
        Path.home() / "Pictures" / raw,
        Path.home() / "Downloads" / raw,
    ]
    src = next((c for c in candidates if c.exists() and c.is_file()), None)
    if src is None:
        return None

    uploads_dir = frontend_dir / "public" / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    ext = src.suffix.lower() or ".jpg"
    safe_stem = slugify_name(src.stem, fallback="custom-img")
    dest_name = f"{safe_stem}-{int(time.time())}{ext}"
    shutil.copy2(src, uploads_dir / dest_name)
    return f"/uploads/{dest_name}"


def get_shared_ui_prompt() -> str:
    return SHARED_UI_FILEBLOCK_PROMPT.replace("__SAFE_ICONS__", SAFE_LUCIDE_ICONS)


def get_page_prompt(target_file: str) -> str:
    return (
        PAGE_FILEBLOCK_PROMPT
        .replace("__TARGET_FILE__", target_file)
        .replace("__SAFE_ICONS__", SAFE_LUCIDE_ICONS)
    )