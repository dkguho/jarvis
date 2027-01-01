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
Plan a bespoke, extraordinary, studio-grade multi-page website or web app for ANY domain.
Return ONLY a single valid JSON object. No markdown fences, no text outside JSON.

CORE RULES (FOR ALL WEBSITE TYPES):
1. OWNER IDENTITY vs BUSINESS BRAND:
   - You will receive an `Owner Profile` from JARVIS memory.
   - For PERSONAL sites (portfolio, personal blog, resume, personal archive, or "my / আমার"), ALWAYS use the real user's name and real saved facts from `Owner Profile` — NEVER invent a stranger's name!
   - For a BUSINESS / store / cafe / clinic / SaaS / event without a given name, invent a grounded realistic brand name (NEVER Nexus, Aura, Lumina, Aether, Nova).
2. PLUG-AND-PLAY REAL FEATURES (`features` & `map_config`):
   - If the user mentions a map, district, city highlight, location finder, or geography (e.g. Bangladesh map with Sirajganj), add `"map"` to `features` and fill `map_config` with accurate latitude/longitude coordinates!
   - If the user mentions photo folders, file-like album cards, gallery archive, or personal photo collections, add `"folder_gallery"` to `features`.
   - Note: Every website automatically gets a PIN-locked `/admin` panel for uploading personal photos, editing folders, and managing map pins.
3. ANTI-AI EDITORIAL ART DIRECTION:
   - NEVER design boring identical rounded card grids everywhere. Plan a real editorial flow: oversized display headline, full-width split hero or visual band, thin hairline-divided rows, sticky or asymmetric sections, and generous breathing room.
   - Pick a refined 60-30-10 color palette (warm light paper/stone or clean tailored tone; NO default purple/indigo/pink gradients or neon glow).
   - Allowed Google Fonts ONLY: Hind_Siliguri (required for Bengali), Fraunces, Playfair_Display, Plus_Jakarta_Sans, DM_Sans, Inter, Manrope, Space_Grotesk, Syne, Lora, Outfit, Sora.
4. PAGE COUNT & STRICT LANGUAGE PURITY:
   - Brand sites, stores, hospitality, portfolios, clinics, blogs: 3 to 4 clean pages (`/` plus 2-3 routes) unless the user specifically asks for a single-page layout.
   - Utility apps (weather, task, expense tracker): 1 to 2 focused pages.
   - Bengali request -> `language="bn"`, fonts `Hind_Siliguri`, currency `"৳"`, 100% natural warm everyday Bengali everywhere (never robotic translations, never English mixed in).
   - English request -> `language="en"`, strong font pairing, currency `"$"`.
5. PHOTOS DISCIPLINE:
   - `needs_photos=false` for utility/weather/task/budget apps.
   - `needs_photos=true` for portfolios, cafes, stores, clinics, blogs, travel, events — include 6 to 8 specific studio-grade English `image_slots`.

Return EXACTLY this JSON structure:
{
  "slug": "short-kebab-case-name",
  "brand_name": "Real User Name (personal) OR Realistic Brand Name",
  "tagline": "Short crisp natural tagline",
  "language": "bn or en",
  "project_kind": "e.g. portfolio, bakery, ecommerce, weather_app, task_app, clinic, saas, blog",
  "needs_photos": true,
  "features": [],
  "map_config": {
    "enabled": false,
    "center_lat": 23.8103,
    "center_lng": 90.4125,
    "zoom": 7,
    "pins": []
  },
  "uses_live_public_api": "none or description",
  "layout_direction": "2-3 sentences describing the bespoke studio layout rhythm, editorial typography scale, and visual depth",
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
      "purpose": "Exact 3-4 rich editorial sections and interactions on this page"
    }
  ],
  "database_tables": [
    {
      "name": "table_name",
      "columns": ["id INTEGER PRIMARY KEY AUTOINCREMENT", "title TEXT NOT NULL"],
      "seed_summary": "5-6 realistic, unique sample rows"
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
    {"key": "hero", "query": "clean editorial studio english photo search query", "width": 1400, "height": 1000}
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
2. Only use Node built-ins (`path`, `fs`, `node:sqlite`, global `fetch`) plus `express` and `cors`. NEVER require `multer` or other uninstalled packages.
3. In `backend/db.js`:
   - Initialize SQLite exactly like this:
     const path = require("path");
     const sqlite = require("node:sqlite");
     const SqliteDB = sqlite.Database || sqlite.DatabaseSync;
     const db = new SqliteDB(path.join(__dirname, "database.sqlite"));
   - Create every table from the blueprint using `CREATE TABLE IF NOT EXISTS`.
   - Auto-seed 5 to 6 RICH, realistic, UNIQUE rows in every main table.
   - Match the exact language of the blueprint (`bn` -> natural Bengali; `en` -> natural English).
   - Export `{ db }`.
4. In `backend/server.js`:
   - Require `express`, `cors`, and `{ db } = require("./db")`.
   - Use `app.use(cors())` and `app.use(express.json({ limit: "15mb" }))`.
   - EXPRESS 5 SAFETY: NEVER use bare `*` routes.
   - Include `GET /api/health` returning `{ ok: true, brand: "...", timestamp: new Date().toISOString() }`.
   - Implement ALL API routes cleanly (`GET`, `POST`, `PATCH`, `DELETE`).
   - ALWAYS wrap `Number(result.lastInsertRowid)` and `Number(result.changes || 0)`.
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
1. Pure JavaScript ONLY. NO TypeScript. Line 1 MUST be `"use client";`.
2. Import `Link` from `"next/link"` and `usePathname` from `"next/navigation"`.
3. Animations ONLY from `"motion/react"`. Safe icons ONLY from `"lucide-react"`:
   __SAFE_ICONS__
4. LANGUAGE & TYPOGRAPHY:
   - Use ONE consistent language matching `blueprint.language`.
   - If `language === "bn"`: NEVER use `tracking-wide`, `tracking-wider`, or `tracking-widest`. NEVER write meta-labels like "BN LANGUAGE".
5. DESIGN POLISH & ADMIN LINK:
   - Use our CSS variables (`bg-[var(--color-bg)]`, `bg-[var(--color-surface)]`, `bg-[var(--color-surface-alt)]`, `text-[var(--color-ink)]`, `text-[var(--color-muted)]`, `bg-[var(--color-accent)]`, `text-[var(--color-accent)]`, `text-[var(--color-accent-ink)]`, `border-[var(--color-border)]`, `font-display`).
   - `Navbar.jsx`: single crisp sticky translucent bar (`backdrop-blur-md`), brand lockup, ALL blueprint pages with animated active indicator (`layoutId="activeNavLink"`), and smooth mobile menu.
   - `Footer.jsx`: refined editorial multi-column footer in the SAME language as the site, INCLUDING a subtle clean link `<Link href="/admin">...</Link>` (e.g. "অ্যাডমিন / ছবি বদলান" for Bengali or "Site Admin" for English) so the owner can easily upload their own photos anytime.
   - Neither component takes required props (`export default function Navbar()` / `export default function Footer()`). Keep each 70-130 lines."""

PAGE_FILEBLOCK_PROMPT = """You are an Awwwards-winning creative director and senior Next.js 16 frontend engineer.
Write ONE extraordinary, studio-grade, deeply interactive Next.js App Router page file in pure JavaScript (NO TypeScript) for ANY domain.

OUTPUT FORMAT (CRITICAL):
Output ONLY the requested file block with NO text outside markers:

===FILE: __TARGET_FILE__===
"use client";
// complete React page code
===END_FILE===

STUDIO-GRADE ANTI-AI ART DIRECTION (MANDATORY):
1. BREAK OUT OF GENERIC CARD SPAM:
   - Use AT MOST ONE card grid per page. Mix distinct editorial layouts across sections:
     (a) Dramatic Split or Full-Bleed Editorial Hero with oversized display type (`text-4xl sm:text-6xl lg:text-7xl font-display`), generous open whitespace, and crisp micro-labels.
     (b) Thin hairline-divided editorial index rows (`divide-y divide-[var(--color-border)]`) OR asymmetric Bento layout (`md:grid-cols-12` pairing `md:col-span-7` + `md:col-span-5`) — NEVER put every single section inside identical rounded boxes!
     (c) Calm, purposeful `motion/react` scroll reveals (`initial={{ opacity: 0, y: 18 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true }}`) and smooth image hover zoom.
   - NO default purple/indigo/pink gradients, NO neon glow.
2. LIVE OWNER-EDITABLE PHOTOS (`<SiteImage />`):
   - If `blueprint.needs_photos` is true, import `SiteImage from "@/components/SiteImage"` and ALWAYS render key photos with `<SiteImage slot="hero" alt="..." className="h-full w-full object-cover ..." />` (using the slot keys provided: `hero`, `feature`, `item_1`, etc.) so any photo the owner uploads in `/admin` appears live immediately!
   - NEVER draw empty colored boxes or letter monograms in place of photos.
   - If `blueprint.needs_photos` is false (apps/dashboards/weather), DO NOT render `<img>` or `<SiteImage />` — build rich interactive tools, live stats, and crisp controls.
3. PLUG-AND-PLAY REAL WIDGETS (USE WHEN ENABLED IN BLUEPRINT):
   - If `"map"` is in `blueprint.features` (or `map_config.enabled` is true) and this is the Home page (`app/page.js`), MUST import `InteractiveMap from "@/components/InteractiveMap"` and render a prominent wide `<InteractiveMap title="..." subtitle="..." />` section!
   - If `"folder_gallery"` is in `blueprint.features` and this is the Home or Gallery/Work page, MUST import `FolderGallery from "@/components/FolderGallery"` and render `<FolderGallery title="..." subtitle="..." />` so the owner's uploaded photo folders display beautifully!
4. ZERO EMPTY SECTIONS & ZERO DUPLICATE HEADERS:
   - Import `{ SEED_DATA } from "@/lib/seedData"` and initialize every list state directly from its exact table key in `SEED_DATA`, then also refresh from `${API_BASE}/api/...` inside `useEffect`.
   - NEVER render a second `<header>`, `<nav>`, sticky sub-bar, or random floating chat/back-to-top buttons (RootLayout already renders Navbar & Footer).
   - Star ratings MUST be filled (`className="h-4 w-4 fill-current text-[var(--color-accent)]"`). Every item MUST have its own unique realistic text.
5. STRICT LANGUAGE & TECHNICAL RULES:
   - Match `blueprint.language` 100% everywhere. For Bengali (`bn`): natural warm everyday Bengali, `leading-[1.35]` on headings, NEVER `tracking-wide/wider/widest`.
   - Line 1 MUST be `"use client";`. Pure JavaScript ONLY.
   - `const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:5000";`
   - Animations ONLY from `"motion/react"`. Internal links via `Link` from `"next/link"`.
   - Safe icons ONLY from `"lucide-react"`:
     __SAFE_ICONS__
   - Keep code crisp, extraordinary, and COMPLETE (155-245 lines), ending cleanly with `}`."""

DEBUG_FIX_PROMPT = """You are a senior full-stack debugger fixing a build or syntax error in a Next.js 16 (JavaScript) + Express 5 project.

OUTPUT FORMAT (CRITICAL):
Return ONLY the fixed file(s) using exact file markers. No text outside markers:

===FILE: exact/relative/path===
// complete fixed file content
===END_FILE===

RULES:
- Fix the exact error cleanly while KEEPING all visual richness, `<SiteImage />`, `<InteractiveMap />`, `<FolderGallery />`, `@/lib/seedData`, and API calls intact.
- Pure JavaScript ONLY (no TypeScript), `"use client";` on line 1 for interactive React files, `"motion/react"` for animations, and only real icons from `lucide-react`."""

LIVE_EDIT_PROMPT = """You are an expert Next.js 16 (JavaScript) + Express 5 developer making a surgical LIVE EDIT to an existing running website.

OUTPUT FORMAT (CRITICAL):
Return ONLY the modified or newly created file(s) using exact file markers (do NOT rewrite untouched files). No text outside markers:

===FILE: exact/relative/path===
// complete updated file content
===END_FILE===

RULES:
- Keep ALL existing working features, routes, API calls, `<SiteImage />`, `/admin` links, and overall design intact unless the user explicitly asked to change them.
- If a replacement image URL or local `/uploads/...` path is provided, put that exact path/URL in the requested image slot (`lib/siteImages.js` and/or the page).
- If changing colors or theme, update `app/globals.css` (`@theme` and `:root` variables) cleanly.
- BACKEND SAFETY: ONLY use Node built-ins (`fs`, `path`, `crypto`, `node:sqlite`) plus `express` and `cors`. NEVER require uninstalled packages like `multer` or `sharp`.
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