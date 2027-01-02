import json
import sqlite3
import subprocess
import tempfile
from pathlib import Path

import ai_brain
import web_architect as wa
import web_builder as wb
import web_editor as we
import web_game_modules as wgm
import web_modules as wm

print("=" * 64)
print("  JARVIS MARK XIII :: $0-CREDIT REAL-WORLD 5-GENRE TEST SUITE")
print("=" * 64)

failures = []

def check(name: str, cond: bool, detail: str = ""):
    status = "PASS" if cond else "FAIL"
    print(f"[{status}] {name}" + (f" -> {detail}" if detail else ""))
    if not cond:
        failures.append(f"{name}: {detail}")

# ------------------------------------------------------------------
# TEST 1: স্মার্ট স্কোপ গার্ড (৫টা বাস্তব জনরা ALLOWED, বিশাল অ্যাপ $0 BLOCKED)
# ------------------------------------------------------------------
allowed_prompts = [
    ("Game (Offline/3D)", "আমার জন্য একটা ৩ডি কার রেসিং গেম বানাও"),
    ("Small Restaurant", "একটা ছোট রেস্টুরেন্টের ওয়েবসাইট বানাও মেনু আর ম্যাপসহ"),
    ("Portfolio (Single-page)", "এক পেজের পোর্টফোলিও ওয়েবসাইট বানিয়ে দাও"),
    ("News Portal", "একটা বাংলা নিউজ পোর্টাল ওয়েবসাইট বানাও"),
    ("Netflix-type Catalog", "নেটফ্লিক্সের মতো একটা মুভি ক্যাটালগ সাইট বানাও"),
]
for label, prompt in allowed_prompts:
    blocked = ai_brain.detect_impossible_big_request(prompt)
    check(f"Scope ALLOW [{label}]", blocked is None, "Ready to build")

blocked_prompts = [
    ("GTA 6 AAA Game", "আমাকে একটা GTA 6 গেম বানিয়ে দাও"),
    ("PUBG 100-Player", "PUBG এর মতো ১০০ জনের গেম বানাও"),
    ("Photoshop", "আমাকে ফটোশপ বানিয়ে দাও"),
    ("Windows OS", "একটা নতুন Windows OS অপারেটিং সিস্টেম বানাও"),
    ("Real Amazon", "আসল অ্যামাজন বানিয়ে দাও কোটি ইউজারের জন্য"),
]
for label, prompt in blocked_prompts:
    reply = ai_brain.detect_impossible_big_request(prompt)
    check(f"Scope DEFLECT ($0) [{label}]", bool(reply), "Polite smart redirect")

# ------------------------------------------------------------------
# TEST 2: ৫টি জনরায় আসল adminRoutes.js + node:sqlite + layout.js পরীক্ষা
# ------------------------------------------------------------------
builder = wb.WebBuilder.__new__(wb.WebBuilder)

genres = [
    {
        "name": "Game (Tic-Tac-Toe / 3D)",
        "blueprint": {"brand_name": "Speed Neon 3D", "tagline": "Play Fast", "language": "bn", "project_kind": "game", "is_game": True, "game_mode": "single_3d", "pages": [{"route": "/", "file": "app/page.js"}]},
        "images": {},
        "map_cfg": {"enabled": False},
    },
    {
        "name": "Small Restaurant",
        "blueprint": {"brand_name": "Dhaka Spice Kitchen", "tagline": "Fresh Bengali Grill", "language": "bn", "project_kind": "restaurant", "is_game": False, "game_mode": "none", "pages": [{"route": "/", "file": "app/page.js"}, {"route": "/menu", "file": "app/menu/page.js"}]},
        "images": {"hero": "/uploads/grill.jpg", "dish_1": "/uploads/biryani.jpg", "about": "/uploads/chef.jpg"},
        "map_cfg": {"enabled": True, "highlight_name": "ঢাকা", "highlight_lat": 23.81, "highlight_lng": 90.41},
    },
    {
        "name": "Portfolio (Single-Page)",
        "blueprint": {"brand_name": "Auntora Studio", "tagline": "Creative Designer", "language": "bn", "project_kind": "portfolio", "is_game": False, "game_mode": "none", "pages": [{"route": "/", "file": "app/page.js"}]},
        "images": {"hero": "/uploads/portrait.jpg", "project_1": "/uploads/work1.jpg"},
        "map_cfg": {"enabled": False},
    },
    {
        "name": "News Portal",
        "blueprint": {"brand_name": "Desh Live News", "tagline": "সর্বশেষ খবর", "language": "bn", "project_kind": "news", "is_game": False, "game_mode": "none", "pages": [{"route": "/", "file": "app/page.js"}, {"route": "/world", "file": "app/world/page.js"}]},
        "images": {"hero": "/uploads/breaking.jpg", "story_1": "/uploads/tech.jpg"},
        "map_cfg": {"enabled": False},
    },
    {
        "name": "Netflix-Type Movie Catalog",
        "blueprint": {"brand_name": "CinePulse", "tagline": "Curated Movies & Trailers", "language": "en", "project_kind": "entertainment", "is_game": False, "game_mode": "none", "pages": [{"route": "/", "file": "app/page.js"}, {"route": "/movies", "file": "app/movies/page.js"}]},
        "images": {"hero": "/uploads/featured_movie.jpg", "poster_1": "/uploads/dune.jpg", "poster_2": "/uploads/interstellar.jpg"},
        "map_cfg": {"enabled": False},
    },
]

with tempfile.TemporaryDirectory() as tmp:
    tmp_root = Path(tmp)

    for idx, g in enumerate(genres):
        gdir = tmp_root / f"genre_{idx}"
        app_dir = gdir / "frontend" / "app"
        back_dir = gdir / "backend"
        app_dir.mkdir(parents=True, exist_ok=True)
        back_dir.mkdir(parents=True, exist_ok=True)

        # layout.js যাচাই
        builder._write_layout_js(app_dir, g["blueprint"])
        ltxt = (app_dir / "layout.js").read_text(encoding="utf-8")
        if g["blueprint"]["is_game"]:
            ok_layout = ("Navbar" not in ltxt) and ("Footer" not in ltxt)
        else:
            ok_layout = ("<Navbar />" in ltxt) and ("<Footer />" in ltxt) and ("MotionStudio" in ltxt)
        check(f"Layout [{g['name']}]", ok_layout, "Clean full-screen game" if g["blueprint"]["is_game"] else "Navbar+Footer+Motion OK")

        # adminRoutes.js আসল node:sqlite দিয়ে চালিয়ে যাচাই
        admin_js = wm.get_admin_routes_js(g["blueprint"], g["images"], g["map_cfg"])
        (back_dir / "adminRoutes.js").write_text(admin_js, encoding="utf-8")

        runner = back_dir / "_verify_admin.js"
        runner.write_text(
            """
const Module = require('module');
const origLoad = Module._load;
Module._load = function(req, parent, isMain) {
  if (req === 'express') return { static: () => (r, s, n) => n() };
  return origLoad.apply(this, arguments);
};
const { DatabaseSync } = require('node:sqlite');
const db = new DatabaseSync(':memory:');
const routes = [];
const fakeApp = {
  use() {},
  get(p) { routes.push('GET ' + p); },
  post(p) { routes.push('POST ' + p); },
  put(p) { routes.push('PUT ' + p); },
  delete(p) { routes.push('DELETE ' + p); },
};
const mod = require('./adminRoutes.js');
const reg = typeof mod === 'function' ? mod : mod.registerAdminRoutes;
reg(fakeApp, db);
const mediaCount = db.prepare('SELECT COUNT(*) AS c FROM site_media').get().c;
console.log(JSON.stringify({ ok: true, routes: routes.length, mediaCount }));
""",
            encoding="utf-8",
        )
        res = subprocess.run(["node", str(runner)], cwd=str(back_dir), capture_output=True, text=True, timeout=15)
        ok_admin = res.returncode == 0 and '"ok":true' in res.stdout
        check(f"Admin+SQLite [{g['name']}]", ok_admin, res.stdout.strip() if ok_admin else res.stderr.strip()[:140])

    # ------------------------------------------------------------------
    # TEST 3: $0 লোকাল অটো-ফিক্সার (৫টি আসল ভাঙা বাগ পিসিতেই ঠিক করে কি না)
    # ------------------------------------------------------------------
    fx_proj = tmp_root / "autofix_test" / "frontend"
    (fx_proj / "app").mkdir(parents=True, exist_ok=True)
    (fx_proj / "components").mkdir(parents=True, exist_ok=True)

    (fx_proj / "app" / "layout.js").write_text(
        'import Navbar from "./components/Navbar";\nimport Footer from "./components/Footer";\nexport default function L({children}){return <html><body><Navbar />{children}<Footer /></body></html>;}\n',
        encoding="utf-8",
    )
    (fx_proj / "app" / "page.js").write_text(
        '"use client";\n'
        'import { useEffect } from "react";\n'
        'import { seedData } from "@/lib/seedData";\n'
        'import { Star, SuperFakeIconXYZ } from "lucide-react";\n'
        'import SiteImage from "./components/SiteImage";\n'
        'export default function Page() {\n'
        '  useEffect(() => {\n'
        '    const c = new AbortController();\n'
        '    fetch("/api/test", { signal: c.signal }).catch((err) => { console.error(err); });\n'
        '    return () => c.abort();\n'
        '  }, []);\n'
        '  return <div><SuperFakeIconXYZ /><SiteImage slot="hero" /></div>;\n'
        '}\n',
        encoding="utf-8",
    )

    fixed_n = builder._local_zero_credit_autofix(
        fx_proj,
        has_src=False,
        blueprint={"is_game": True, "project_kind": "game", "game_mode": "single_2d"},
        build_err="Error: Export SuperFakeIconXYZ doesn't exist in target module lucide-react",
    )
    fixed_page = (fx_proj / "app" / "page.js").read_text(encoding="utf-8")
    fixed_lay = (fx_proj / "app" / "layout.js").read_text(encoding="utf-8")

    check("$0 AutoFix [Game layout Navbar/Footer removed]", "Navbar" not in fixed_lay and "Footer" not in fixed_lay)
    check("$0 AutoFix [seedData -> SEED_DATA]", "SEED_DATA as seedData" in fixed_page)
    check("$0 AutoFix [./components -> @/components]", "@/components/SiteImage" in fixed_page)
    check("$0 AutoFix [AbortError crash guarded]", "AbortError" in fixed_page)
    check("$0 AutoFix [Bad Lucide icon aliased to Sparkles]", "Sparkles as SuperFakeIconXYZ" in fixed_page, f"Fixed {fixed_n} files")

    # ------------------------------------------------------------------
    # TEST 4: নিখুঁত ফটো প্লেসমেন্ট ("এই ছবিটা এখানে দাও, ওখানে না" + Swap)
    # ------------------------------------------------------------------
    ph_proj = tmp_root / "photo_edit_test"
    (ph_proj / "backend").mkdir(parents=True, exist_ok=True)
    (ph_proj / "frontend" / "lib").mkdir(parents=True, exist_ok=True)

    db_file = ph_proj / "backend" / "database.sqlite"
    con = sqlite3.connect(str(db_file))
    con.execute("CREATE TABLE site_media (slot TEXT PRIMARY KEY, label TEXT, url TEXT, default_url TEXT, updated_at TEXT)")
    con.execute("INSERT INTO site_media VALUES ('hero', 'Hero', '/uploads/old-hero.jpg', '/uploads/old-hero.jpg', '')")
    con.execute("INSERT INTO site_media VALUES ('dish_1', 'Dish 1', '/uploads/biryani.jpg', '/uploads/biryani.jpg', '')")
    con.execute("INSERT INTO site_media VALUES ('about', 'About', '/uploads/chef.jpg', '/uploads/chef.jpg', '')")
    con.commit()
    con.close()

    (ph_proj / "frontend" / "lib" / "siteImages.js").write_text(
        'export const SITE_IMAGES = {\n  "hero": "/uploads/old-hero.jpg",\n  "dish_1": "/uploads/biryani.jpg",\n  "about": "/uploads/chef.jpg"\n};\n',
        encoding="utf-8",
    )

    # অ্যাকশন: biryani ছবিটা dish_1 থেকে hero-তে নাও (dish_1-এ আর থাকবে না!)
    raw_ops = '===MEDIA_OPS===\n[{"op": "move", "from_slot": "dish_1", "to_slot": "hero"}]\n===END_MEDIA_OPS==='
    ops = we._parse_media_ops(raw_ops)
    applied = we._apply_media_ops(ph_proj, ops, ph_proj / "frontend", has_src=False)

    con = sqlite3.connect(str(db_file))
    rows = dict(con.execute("SELECT slot, url FROM site_media").fetchall())
    con.close()
    si_after = (ph_proj / "frontend" / "lib" / "siteImages.js").read_text(encoding="utf-8")

    ok_move = (
        rows["hero"] == "/uploads/biryani.jpg"
        and rows["dish_1"] != "/uploads/biryani.jpg"
        and '"hero": "/uploads/biryani.jpg"' in si_after
    )
    check("Photo Move ('here, not there') [SQLite + siteImages.js]", ok_move, f"applied={applied} | hero={rows['hero']} | dish_1={rows['dish_1']}")

print("=" * 64)
if not failures:
    print("  ALL REAL-WORLD CHECKS PASSED (0 FAILURES, $0.00 CREDITS USED!)")
else:
    print(f"  {len(failures)} CHECK(S) FAILED:")
    for f in failures:
        print("   -", f)
print("=" * 64)