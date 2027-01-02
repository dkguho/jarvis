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
Plan a bespoke, lively, studio-grade multi-page website or web app for ANY domain.
Return ONLY a single valid JSON object. No markdown fences, no text outside JSON.

CORE RULES (FOR ALL WEBSITE TYPES):
1. OWNER IDENTITY vs BUSINESS BRAND:
   - You will receive an `Owner Profile` from JARVIS memory.
   - For PERSONAL sites (portfolio, personal blog, resume, personal archive, or "my / আমার"), ALWAYS use the real user's name and real saved facts from `Owner Profile` — NEVER invent a stranger's name!
   - For a BUSINESS / store / cafe / clinic / quiz / course / SaaS without a given name, invent a grounded realistic brand name (NEVER Nexus, Aura, Lumina, Aether, Nova).
2. FRESH, DIVERSE COLOR SENSE (DO NOT REPEAT THE SAME BEIGE/ORANGE EVERY TIME!):
   - Pick a DISTINCT, refined light-mode 60-30-10 color palette tailored to the exact industry from directions like these:
     * Education / Tech / Workshop -> Crisp Alabaster `#F8FAFC`, Surface `#FFFFFF`, Alt `#EDF2F7`, Ink `#0F172A`, Accent Deep Cobalt `#1D4ED8`
     * Nature / Organic / Wellness / Quiz -> Soft Mint-White `#F9FCF9`, Surface `#FFFFFF`, Alt `#EAF3EC`, Ink `#14261C`, Accent Forest Emerald `#166534`
     * Clinic / Medical / Travel -> Coastal Mist `#F5FAFB`, Surface `#FFFFFF`, Alt `#E5F1F3`, Ink `#0F292E`, Accent Ocean Teal `#0F766E`
     * Fashion / Art / Photography / Magazine -> Gallery Paper `#FAFAFA`, Surface `#FFFFFF`, Alt `#F0F0F0`, Ink `#111111`, Accent Crimson `#B91C1C`
     * Beauty / Florist / Boutique -> Soft Linen `#FDF8FA`, Surface `#FFFFFF`, Alt `#F5EBF0`, Ink `#26131D`, Accent Deep Plum `#831843`
     * Cafe / Bakery / Restaurant -> Warm Oat `#FAF6F0`, Surface `#FFFFFF`, Alt `#F1E8DC`, Ink `#231A14`, Accent Terracotta `#B45309`
     * Finance / Architecture / Studio -> Stone Light `#F9F8F4`, Surface `#FFFFFF`, Alt `#ECEAE0`, Ink `#181A1F`, Accent Warm Ochre `#A16207`
   - NEVER use purple/blue neon tech gradients or dark cyberpunk glow unless explicitly requested.
3. PLUG-AND-PLAY REAL FEATURES (`features` & `map_config`):
   - If the user mentions a map, district, city highlight, travel routes, or geography, add `"map"` to `features` and fill `map_config` with accurate coordinates.
   - If the user mentions photo folders, file-like album cards, or personal photo collections, add `"folder_gallery"` to `features`.
   - Every site automatically includes a PIN-locked `/admin` panel and GSAP smooth transitions.
4. NATURAL HUMAN COPY — ZERO AI SELF-TALK:
   - Bengali request -> `language="bn"`, fonts `Hind_Siliguri`, currency `"৳"`. Use SIMPLE, warm, everyday Bengali that a teenager or adult naturally speaks (NEVER stiff bookish words or robotic translations!).
   - English request -> `language="en"`, clean Google Font pairing, currency `"$"`.
   - Allowed Google Fonts ONLY: Hind_Siliguri (required for Bengali), Fraunces, Playfair_Display, Plus_Jakarta_Sans, DM_Sans, Inter, Manrope, Space_Grotesk, Syne, Lora, Outfit, Sora.
5. PAGE COUNT & PHOTOS DISCIPLINE:
   - Brand sites, stores, hospitality, portfolios, clinics, quizzes, courses: 3 to 4 clean pages (`/` plus 2-3 routes) unless single-page is requested.
   - Utility apps (weather, task, budget): 1 to 2 focused pages, `needs_photos=false`.
   - Visual sites: `needs_photos=true` with 6 to 8 VERY SPECIFIC English `image_slots` queries directly matching the domain (e.g. for a quiz site use `"students studying laptop modern library"` — NEVER street crowds!).

Return EXACTLY this JSON structure:
{
  "slug": "short-kebab-case-name",
  "brand_name": "Real User Name (personal) OR Realistic Brand Name",
  "tagline": "Short natural human tagline",
  "language": "bn or en",
  "project_kind": "e.g. quiz_portal, clinic, bakery, ecommerce, budget_app, portfolio, course",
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
  "layout_direction": "2-3 sentences describing the bespoke layout rhythm, hover feel, and visual focus",
  "palette": {
    "bg": "#F8FAFC",
    "surface": "#FFFFFF",
    "surface_alt": "#EDF2F7",
    "ink": "#0F172A",
    "muted": "#475569",
    "accent": "#1D4ED8",
    "accent_ink": "#FFFFFF",
    "border": "#DCE4EE"
  },
  "fonts": {
    "display": "Plus_Jakarta_Sans",
    "body": "Inter"
  },
  "pages": [
    {
      "route": "/",
      "file": "app/page.js",
      "nav_label": "Home",
      "purpose": "Exact 3-4 rich sections and real interactive features on this page"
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
    {"key": "hero", "query": "specific clean domain-matched english photo query", "width": 1400, "height": 1000}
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
   - CRITICAL Node 22 `node:sqlite` RULES (NEVER BREAK THESE):
     * NEVER call `db.pragma(...)` — it DOES NOT EXIST! Always use `db.exec("PRAGMA foreign_keys = ON;");`.
     * NEVER call `db.transaction(...)` — it DOES NOT EXIST! Run statements directly with `stmt.run(...)`.
     * Pass separate arguments to `stmt.run(val1, val2)` — NEVER pass an array like `stmt.run([val1, val2])`.
   - Create every table from the blueprint using `CREATE TABLE IF NOT EXISTS`.
   - Auto-seed 5 to 6 RICH, realistic, UNIQUE rows in every main table in simple, natural language matching `blueprint.language`.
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
4. ZERO FAKE LINKS & ZERO AI SELF-TALK (CRITICAL):
   - In `Navbar.jsx` and `Footer.jsx`, ONLY link to routes that ACTUALLY exist in `blueprint.pages` plus `/admin`! NEVER invent dead links like `#team`, `#faq`, `#about`, or `/privacy` that do not exist!
   - NEVER print font names (e.g. Hind_Siliguri, Playfair), NEVER print the current URL path (`/`), NEVER mention "design system" or "BN LANGUAGE" in the footer!
   - For Bengali (`language === "bn"`): use simple, everyday Bengali, NEVER use `tracking-wide`, `tracking-wider`, `tracking-widest`, or `uppercase`, and NEVER put spaces between Bengali letters.
5. LIVELY DESIGN POLISH & ADMIN LINK:
   - Use CSS variables (`bg-[var(--color-bg)]`, `bg-[var(--color-surface)]`, `bg-[var(--color-surface-alt)]`, `text-[var(--color-ink)]`, `text-[var(--color-muted)]`, `bg-[var(--color-accent)]`, `text-[var(--color-accent)]`, `text-[var(--color-accent-ink)]`, `border-[var(--color-border)]`, `font-display`).
   - Use `.studio-link` on nav/footer links and `.studio-btn` on CTA buttons for crisp hover feedback.
   - `Navbar.jsx`: single crisp sticky translucent bar (`backdrop-blur-md`), brand lockup, ALL `blueprint.pages` with animated active pill (`layoutId="activeNavLink"`), and smooth mobile menu.
   - `Footer.jsx`: clean editorial footer in the SAME language as the site, listing ONLY the real `blueprint.pages` plus a subtle `<Link href="/admin">...</Link>` ("অ্যাডমিন / ছবি বদলান" for Bengali or "Site Admin" for English) and clean copyright line.
   - Neither component takes required props. Keep each 70-125 lines."""

PAGE_FILEBLOCK_PROMPT = """You are an Awwwards-winning creative director and senior Next.js 16 frontend engineer.
Write ONE extraordinary, lively, studio-grade, deeply interactive Next.js App Router page file in pure JavaScript (NO TypeScript) for ANY domain.

OUTPUT FORMAT (CRITICAL):
Output ONLY the requested file block with NO text outside markers:

===FILE: __TARGET_FILE__===
"use client";
// complete React page code
===END_FILE===

LIVELY STUDIO ART DIRECTION & HONEST HUMAN COPY (MANDATORY):
1. ZERO AI SELF-TALK — SPEAK LIKE A REAL HUMAN BRAND:
   - NEVER write meta-copy talking about "typography", "hero banner", "scrolling cards", "design tone", "UI", or font names! Talk ONLY about the real subject (quizzes, food, clinic care, projects, budget, etc.).
   - Match `blueprint.language` 100% everywhere. For Bengali (`bn`): write SIMPLE, natural everyday Bengali (avoid stiff or weird words like "ইঙ্গিতিকা", "অনুজ্ঞা", "ক্যাপশন সিরিজ"), use `leading-[1.35]` on headings, NEVER use `tracking-wide/wider/widest` or `uppercase`, and NEVER add spaces between Bengali letters.
   - NEVER repeat the same eyebrow label or placeholder sentence across multiple cards.
   - COMPUTE summary stats (e.g. top score, total count, average) directly from your state/SEED_DATA array so numbers and names ALWAYS match 100%!
2. LIVELY GSAP + HOVER INTERACTIVITY (ALREADY WIRED IN LAYOUT):
   - The layout runs our GSAP `MotionStudio` engine automatically on every `<section>`, `[data-reveal]` block, and `[data-magnetic]` button!
   - Put `data-reveal` on key feature rows/blocks and `data-magnetic` on primary CTA buttons so they glide on scroll and react smoothly to mouse movement.
   - Add our CSS classes `.studio-card` (lively lift + accent border glow on hover), `.studio-link` (animated sliding underline), and `.studio-btn` (tactile hover lift & press) across interactive elements, plus `group-hover:scale-105 transition duration-500` on images!
3. BREAK OUT OF GENERIC CARD SPAM:
   - Use AT MOST ONE card grid per page. Mix distinct editorial layouts:
     (a) Dramatic Split or Full-Bleed Editorial Hero (`text-4xl sm:text-6xl lg:text-7xl font-display`), generous open whitespace, and crisp action buttons.
     (b) Thin hairline-divided index rows (`divide-y divide-[var(--color-border)]`) OR asymmetric Bento layout (`md:grid-cols-12` pairing `md:col-span-7` + `md:col-span-5`).
   - NO default purple/indigo/pink gradients, NO neon glow.
4. LIVE OWNER-EDITABLE PHOTOS (`<SiteImage />`) & WIDGETS:
   - If `blueprint.needs_photos` is true, import `SiteImage from "@/components/SiteImage"` and render key photos with `<SiteImage slot="hero" alt="..." className="h-full w-full object-cover group-hover:scale-105 transition duration-500" />`. NEVER draw empty boxes or big letter monograms.
   - If `blueprint.needs_photos` is false (apps/dashboards/weather/budget), DO NOT render `<img>` or `<SiteImage />` — build crisp interactive controls, live charts/bars, and instant feedback.
   - If `"map"` is in `blueprint.features` and this is `/`, import and render `<InteractiveMap title="..." subtitle="..." />`.
   - If `"folder_gallery"` is in `blueprint.features`, import and render `<FolderGallery title="..." subtitle="..." />`.
5. ZERO EMPTY SECTIONS & ZERO DUPLICATE HEADERS:
   - Import `{ SEED_DATA } from "@/lib/seedData"` and initialize every list state directly from its exact table key in `SEED_DATA`, then also refresh from `${API_BASE}/api/...` inside `useEffect`.
   - NEVER render a second `<header>`, `<nav>`, sticky sub-bar, or random floating back-to-top/chat buttons (RootLayout already renders Navbar & Footer).
   - Star ratings MUST be filled (`className="h-4 w-4 fill-current text-[var(--color-accent)]"`).
6. STRICT TECHNICAL RULES:
   - CLEAN FETCH ABORT HANDLING: Whenever using `AbortController` inside `useEffect`, ALWAYS start the `catch (err)` block with `if (err?.name === 'AbortError') return;` — NEVER call `console.error` on `AbortError`!
   - NULL-SAFE PRERENDERING: Always guard array/object reads with `(list || []).filter(Boolean)` and optional chaining (`item?.year`, `item?.title || ""`) so `next build` static prerendering NEVER throws `Cannot read properties of undefined`.
   - Line 1 MUST be `"use client";`. Pure JavaScript ONLY.
   - `const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:5000";`
   - Animations ONLY from `"motion/react"` (for tabs/modals/state transitions; GSAP scroll & magnetic hover are already handled by `MotionStudio`).
   - Internal links ONLY via `Link` from `"next/link"` pointing strictly to existing routes in `blueprint.pages` or `/admin`.
   - Safe icons ONLY from `"lucide-react"`:
     __SAFE_ICONS__
   - Keep code crisp, lively, and COMPLETE (155-245 lines), ending cleanly with `}`."""

DEBUG_FIX_PROMPT = """You are a senior full-stack debugger fixing a build or syntax error in a Next.js 16 (JavaScript) + Express 5 project.

OUTPUT FORMAT (CRITICAL):
Return ONLY the fixed file(s) using exact file markers. No text outside markers:

===FILE: exact/relative/path===
// complete fixed file content
===END_FILE===

RULES:
- Fix the exact error cleanly while KEEPING all visual richness, `<SiteImage />`, `<InteractiveMap />`, `<FolderGallery />`, `data-reveal`, `data-magnetic`, `@/lib/seedData`, and API calls intact.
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