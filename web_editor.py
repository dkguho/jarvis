try:
    import jarvis_fx
except Exception:
    jarvis_fx = None

import json
import re
import shutil
import threading
import time
from pathlib import Path

import requests

import web_architect as wa
import web_modules as wm
import web_game_modules as wgm

BACKEND_EDIT_HINTS = (
    "api", "backend", "database", "sqlite", "table", "route", "server",
    "admin", "upload", "panel", "cms", "login", "auth", "storage", "manage",
    "multiplayer", "socket", "room", "leaderboard", "high score",
    "ডাটাবেস", "সার্ভার", "ব্যাকএন্ড", "এডমিন", "অ্যাডমিন", "আপলোড", "প্যানেল",
    "মাল্টিপ্লেয়ার", "মাল্টিপ্লেয়ার", "লিডারবোর্ড", "স্কোর",
)

ALLOWED_BACKEND_PKGS = {
    "express", "cors", "socket.io", "path", "fs", "crypto", "url", "os", "http", "https",
    "node:sqlite", "node:fs", "node:path", "node:crypto", "node:url",
}


def _has_src_dir(frontend_dir: Path) -> bool:
    return (frontend_dir / "src" / "app").exists()


def _load_project_blueprint(project_dir: Path) -> dict:
    for fname in ("blueprint.json", "project_manifest.json"):
        p = project_dir / fname
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data.get("blueprint", data) if "blueprint" in data else data
            except Exception:
                pass
    return {"brand_name": project_dir.name, "language": "en", "is_game": False, "game_mode": "none"}


def _ensure_requested_modules(builder, project_dir: Path, instruction: str, bp: dict) -> tuple[list[str], bool]:
    """ইউজার লাইভ এডিটে নতুন কোনো ফিচার (ম্যাপ, ফোল্ডার, 3D, সাউন্ড, জুস) চাইলে মডিউল/প্যাকেজ অটো যুক্ত করে।"""
    low = (instruction or "").lower()
    frontend_dir = project_dir / "frontend"
    has_src = _has_src_dir(frontend_dir)
    root = (frontend_dir / "src") if has_src else frontend_dir
    comp_dir = root / "components"
    lib_dir = root / "lib"
    comp_dir.mkdir(parents=True, exist_ok=True)
    lib_dir.mkdir(parents=True, exist_ok=True)

    is_bn = bp.get("language") == "bn"
    added_notes: list[str] = []
    installed_pkgs: list[str] = []

    pkg_path = frontend_dir / "package.json"
    existing_deps = {}
    if pkg_path.exists():
        try:
            pkg_json = json.loads(pkg_path.read_text(encoding="utf-8"))
            existing_deps = {**(pkg_json.get("dependencies") or {}), **(pkg_json.get("devDependencies") or {})}
        except Exception:
            pass

    def _install_if_missing(pkg_name: str):
        if pkg_name not in existing_deps:
            builder._subtitle(f"নতুন ফিচারের জন্য {pkg_name} ইনস্টল করছি...")
            ok, _ = builder._run_cmd_non_interactive(
                ["npm", "install", pkg_name, "--no-audit", "--no-fund"],
                cwd=frontend_dir,
                timeout=150,
            )
            if ok:
                installed_pkgs.append(pkg_name)
                existing_deps[pkg_name] = "*"

    # ১. ম্যাপ চাইলে অটো InteractiveMap বসানো
    if any(w in low for w in ("map", "ম্যাপ", "মানচিত্র", "location pin", "route")):
        if not (comp_dir / "InteractiveMap.jsx").exists():
            _install_if_missing("leaflet")
            (comp_dir / "InteractiveMap.jsx").write_text(wm.get_interactive_map_jsx(), encoding="utf-8")
            (comp_dir / "InteractiveMapClient.jsx").write_text(wm.get_interactive_map_client_jsx(), encoding="utf-8")
            added_notes.append("ADDED MODULE: `InteractiveMap` is ready at `@/components/InteractiveMap`.")

    # ২. ফোল্ডার গ্যালারি চাইলে অটো FolderGallery বসানো
    if any(w in low for w in ("folder", "album", "ফোল্ডার", "অ্যালবাম")):
        if not (comp_dir / "FolderGallery.jsx").exists():
            (comp_dir / "FolderGallery.jsx").write_text(wm.get_folder_gallery_jsx(is_bn=is_bn), encoding="utf-8")
            added_notes.append("ADDED MODULE: `FolderGallery` is ready at `@/components/FolderGallery`.")

    # ৩. সাউন্ড ইফেক্ট চাইলে অটো soundFx.js বসানো
    if any(w in low for w in ("sound", "audio", "sfx", "সাউন্ড", "শব্দ")) or bp.get("is_game"):
        if not (lib_dir / "soundFx.js").exists():
            (lib_dir / "soundFx.js").write_text(wgm.get_sound_fx_js(), encoding="utf-8")
            added_notes.append("ADDED MODULE: `SoundFX` is ready at `@/lib/soundFx` (click, pop, point, hit, tick, win, lose).")

    # ৪. ৩ডি গেম বা জুস (particle, shake, fog, sunset, follow camera) চাইলে ThreeStageClient আপডেট/যোগ করা
    three_client_path = comp_dir / "ThreeStageClient.jsx"
    wants_3d = any(w in low for w in ("3d", "three", "থ্রিডি", "particle", "পার্টিকেল", "shake", "শেক", "camera", "ক্যামেরা", "shadow", "ছায়া", "ছায়া", "low poly", "fov", "hit-stop", "glow", "fog"))
    if three_client_path.exists():
        # পুরোনো ThreeStageClient-এ নতুন জুস হেল্পার না থাকলে নীরবে আপগ্রেড করে দেওয়া
        cur_tc = three_client_path.read_text(encoding="utf-8")
        if "spawnBurst" not in cur_tc:
            three_client_path.write_text(wgm.get_three_stage_client_jsx(), encoding="utf-8")
            added_notes.append(
                "UPGRADED `ThreeStageClient`: `helpers` now provides `spawnBurst(x,y,z,color,count)`, "
                "`triggerShake(power,dur)`, `hitStop(sec)`, `smoothFollow(target,offset,dt,speed)`, "
                "`setDynamicFov(fov,dt)`, `createLowPolyMat(color,rough,metal,emissive)`, `createRoadTexture()`, `createGridTexture()`."
            )
    elif wants_3d and any(w in low for w in ("3d", "three", "থ্রিডি")):
        _install_if_missing("three")
        (comp_dir / "ThreeStage.jsx").write_text(wgm.get_three_stage_jsx(), encoding="utf-8")
        three_client_path.write_text(wgm.get_three_stage_client_jsx(), encoding="utf-8")
        added_notes.append("ADDED MODULE: `ThreeStage` (with full juice helpers) is ready at `@/components/ThreeStage`.")

    return added_notes, bool(installed_pkgs)


def _collect_project_files(project_dir: Path, include_backend: bool = False) -> tuple[dict[str, Path], list[str]]:
    frontend_dir = project_dir / "frontend"
    has_src = _has_src_dir(frontend_dir)
    root = (frontend_dir / "src") if has_src else frontend_dir

    files_map: dict[str, Path] = {}
    for folder in ("app", "components", "lib"):
        base = root / folder
        if not base.exists():
            continue
        for f in sorted(base.rglob("*")):
            if not f.is_file():
                continue
            if f.suffix.lower() not in (".js", ".jsx", ".css"):
                continue
            if "node_modules" in f.parts or ".next" in f.parts:
                continue
            rel = str(f.relative_to(root)).replace("\\", "/")
            files_map[rel] = f

    if include_backend:
        backend_dir = project_dir / "backend"
        for name in ("db.js", "server.js", "game_socket.js"):
            p = backend_dir / name
            if p.exists():
                files_map[f"backend/{name}"] = p

    return files_map, sorted(files_map.keys())


def _pick_relevant_files(files_map: dict[str, Path], instruction: str, is_game: bool = False, max_chars: int = 42000) -> list[tuple[str, str]]:
    low = (instruction or "").lower()
    scored: list[tuple[int, str]] = []

    for rel in files_map:
        score = 10
        rlow = rel.lower()

        if rlow == "app/page.js":
            score += 45 if is_game else 28
        if rlow == "app/globals.css":
            score += 22
        if "navbar" in rlow and not is_game:
            score += 22
        if "footer" in rlow and not is_game:
            score += 12
        if "siteimages" in rlow and not is_game:
            score += 25

        # গেম প্রজেক্টের মূল ফাইলগুলোতে অগ্রাধিকার
        if is_game:
            if "threestageclient" in rlow or "soundfx" in rlow:
                score += 55
            if "gamelobby" in rlow or "gamesocket" in rlow:
                score += 45

        if any(w in low for w in ("color", "colour", "theme", "background", "bg", "font", "dark", "light", "sunset", "night", "রঙ", "রং", "থিম", "ব্যাকগ্রাউন্ড", "ফন্ট", "সন্ধ্যা", "বিকেল", "রাত")):
            if "globals.css" in rlow or "layout.js" in rlow or "threestageclient" in rlow:
                score += 65

        if any(w in low for w in ("nav", "header", "menu", "new page", "add page", "admin", "panel", "হেডার", "মেনু", "নতুন পেজ", "এডমিন", "অ্যাডমিন", "ফুটার", "footer")):
            if "navbar" in rlow or "footer" in rlow:
                score += 55

        if any(w in low for w in ("image", "photo", "upload", "admin", "gallery", "ছবি", "আপলোড", "এডমিন", "অ্যাডমিন")):
            if "siteimages" in rlow or "seeddata" in rlow:
                score += 55

        parts = [p for p in re.split(r"[/._\-]", rlow) if len(p) >= 3 and p not in ("app", "page", "jsx", "components")]
        for part in parts:
            if part in low:
                score += 70

        if rlow.startswith("backend/"):
            score += 65

        scored.append((score, rel))

    scored.sort(key=lambda x: (-x[0], x[1]))

    selected: list[tuple[str, str]] = []
    used_chars = 0
    for _, rel in scored:
        try:
            txt = files_map[rel].read_text(encoding="utf-8")
        except Exception:
            continue
        if used_chars + len(txt) > max_chars and selected:
            continue
        selected.append((rel, txt))
        used_chars += len(txt)

    return selected


def _resolve_target_path(builder, project_dir: Path, rel_path: str, has_src: bool) -> Path:
    clean = wa.normalize_rel_path(rel_path)
    if clean.startswith("backend/"):
        return project_dir / clean
    return builder._map_frontend_path(clean, project_dir / "frontend", has_src)


def _create_backup_snapshot(project_dir: Path, target_paths: list[Path], instruction: str) -> Path:
    hist_root = project_dir / ".jarvis_history"
    hist_root.mkdir(parents=True, exist_ok=True)

    snap_dir = hist_root / f"edit_{int(time.time() * 1000)}"
    snap_dir.mkdir(parents=True, exist_ok=True)

    records = []
    for idx, fpath in enumerate(target_paths):
        rel_to_proj = str(fpath.relative_to(project_dir)).replace("\\", "/")
        existed = fpath.exists()
        backup_name = ""
        if existed:
            backup_name = f"{idx}_{fpath.name}"
            shutil.copy2(fpath, snap_dir / backup_name)
        records.append({
            "rel_to_project": rel_to_proj,
            "existed": existed,
            "backup_name": backup_name,
        })

    meta = {
        "instruction": instruction,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "files": records,
    }
    (snap_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    snaps = sorted([d for d in hist_root.iterdir() if d.is_dir() and d.name.startswith("edit_")])
    for old_dir in snaps[:-15]:
        shutil.rmtree(old_dir, ignore_errors=True)

    return snap_dir


def _restore_snapshot(project_dir: Path, snap_dir: Path) -> tuple[bool, str, list[str]]:
    meta_path = snap_dir / "meta.json"
    if not meta_path.exists():
        return False, "ব্যাকআপের তথ্য পাওয়া যায়নি।", []

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    restored = []
    for rec in meta.get("files", []):
        target = project_dir / rec["rel_to_project"]
        if rec.get("existed") and rec.get("backup_name"):
            src = snap_dir / rec["backup_name"]
            if src.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, target)
                restored.append(rec["rel_to_project"])
        else:
            if target.exists():
                try:
                    target.unlink()
                    restored.append(f"removed:{rec['rel_to_project']}")
                except Exception:
                    pass

    return True, str(meta.get("instruction", "")), restored


def _guess_route_from_files(edited_rels: list[str]) -> str:
    for rel in edited_rels:
        m = re.match(r"^(?:frontend/)?(?:src/)?app/(.+?)/page\.js$", rel.replace("\\", "/"))
        if m:
            return "/" + m.group(1)
    return "/"


def _validate_backend_files(builder, project_dir: Path) -> str:
    backend_dir = project_dir / "backend"
    errors = []

    for fname in ("db.js", "server.js"):
        fpath = backend_dir / fname
        if not fpath.exists():
            continue
        ok_chk, chk_err = builder._run_cmd(["node", "--check", str(fpath)], cwd=backend_dir, timeout=15)
        if not ok_chk:
            errors.append(f"[Syntax error in backend/{fname}]\n{chk_err}")

        code = fpath.read_text(encoding="utf-8")
        for m in re.finditer(r'require\s*\(\s*["\']([^"\']+)["\']\s*\)', code):
            mod = m.group(1).strip()
            if mod.startswith((".", "/")):
                continue
            if mod not in ALLOWED_BACKEND_PKGS:
                errors.append(
                    f"[Uninstalled package in backend/{fname}] `require('{mod}')` is NOT installed! "
                    "Remove it and use ONLY Node built-ins (fs, path, crypto, node:sqlite) + express + cors."
                )

    if not errors and (backend_dir / "db.js").exists():
        ok_db, db_err = builder._run_cmd(
            ["node", "-e", "require('./db.js'); console.log('DB_OK');"],
            cwd=backend_dir,
            timeout=15,
        )
        if not ok_db:
            errors.append(f"[Runtime error in backend/db.js]\n{db_err}")

    return "\n\n".join(errors)



def _find_project_sqlite_db(project_dir: Path) -> Path | None:
    backend_dir = project_dir / "backend"
    if not backend_dir.exists():
        return None
    import sqlite3
    for cand in sorted(list(backend_dir.glob("*.db")) + list(backend_dir.glob("*.sqlite")) + list(backend_dir.glob("*.sqlite3"))):
        try:
            con = sqlite3.connect(str(cand))
            cur = con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='site_media'")
            ok = cur.fetchone() is not None
            con.close()
            if ok:
                return cand
        except Exception:
            pass
    return None


def _read_site_media_slots(project_dir: Path, frontend_dir: Path, has_src: bool) -> list[dict]:
    """SQLite ও siteImages.js থেকে সাইটের প্রতিটা ছবির স্লট ও বর্তমান URL পড়ে আনে।"""
    slots: list[dict] = []
    seen: set[str] = set()
    db_path = _find_project_sqlite_db(project_dir)
    if db_path is not None:
        import sqlite3
        try:
            con = sqlite3.connect(str(db_path))
            for row in con.execute("SELECT slot, label, url, default_url FROM site_media ORDER BY slot"):
                s = str(row[0])
                slots.append({"slot": s, "label": str(row[1]), "url": str(row[2]), "default_url": str(row[3])})
                seen.add(s)
            con.close()
        except Exception:
            pass

    root = (frontend_dir / "src") if has_src else frontend_dir
    si_path = root / "lib" / "siteImages.js"
    if si_path.exists():
        try:
            txt = si_path.read_text(encoding="utf-8")
            for m in re.finditer(r"""['"]([A-Za-z0-9_\-]+)['"]\s*:\s*['"]([^'"]+)['"]""", txt):
                s, u = m.group(1), m.group(2)
                if s not in seen:
                    slots.append({"slot": s, "label": s.replace("_", " ").title(), "url": u, "default_url": u})
                    seen.add(s)
        except Exception:
            pass
    return slots


def _parse_media_ops(raw_text: str) -> list[dict]:
    m = re.search(r"===MEDIA_OPS===\s*([\s\S]*?)\s*===END_MEDIA_OPS===", raw_text or "")
    if not m:
        return []
    blob = m.group(1).strip()
    blob = re.sub(r"^```(?:json)?\s*|\s*```$", "", blob).strip()
    try:
        data = json.loads(blob)
        if isinstance(data, dict):
            return [data]
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
    except Exception:
        pass
    return []


def _apply_media_ops(project_dir: Path, ops: list[dict], frontend_dir: Path, has_src: bool) -> list[str]:
    """SQLite (site_media) ও lib/siteImages.js দুজায়গাতেই একসাথে ছবি মুভ/সোয়্যাপ/সেট করে।"""
    if not ops:
        return []
    import sqlite3

    changes: list[str] = []
    db_path = _find_project_sqlite_db(project_dir)
    root = (frontend_dir / "src") if has_src else frontend_dir
    si_path = root / "lib" / "siteImages.js"

    # বর্তমান স্লট ম্যাপ পড়া
    cur_map: dict[str, str] = {}
    def_map: dict[str, str] = {}
    for item in _read_site_media_slots(project_dir, frontend_dir, has_src):
        cur_map[item["slot"]] = item["url"]
        def_map[item["slot"]] = item["default_url"]

    updates: dict[str, str] = {}
    for op in ops:
        kind = str(op.get("op", "")).lower().strip()
        if kind == "swap":
            a = str(op.get("slot_a", "")).strip()
            b = str(op.get("slot_b", "")).strip()
            if a and b and a in cur_map and b in cur_map:
                ua, ub = cur_map[a], cur_map[b]
                cur_map[a], cur_map[b] = ub, ua
                updates[a], updates[b] = ub, ua
                changes.append(f"swap:{a}<->{b}")
        elif kind == "move":
            src = str(op.get("from_slot", "")).strip()
            dst = str(op.get("to_slot", "")).strip()
            rep = str(op.get("replace_from_with", "")).strip()
            if src and dst and src in cur_map:
                moved_url = cur_map[src]
                old_dst_url = cur_map.get(dst, "")
                cur_map[dst] = moved_url
                updates[dst] = moved_url
                # পুরোনো স্লট থেকে ছবিটা সরিয়ে অন্য ছবি বা ডিফল্ট/খালি বসানো ("এখানে, ওখানে না")
                new_src_url = rep if rep else (old_dst_url if old_dst_url and old_dst_url != moved_url else def_map.get(src, ""))
                cur_map[src] = new_src_url
                updates[src] = new_src_url
                changes.append(f"move:{src}->{dst}")
        elif kind == "set":
            slot = str(op.get("slot", "")).strip()
            url = str(op.get("url", "")).strip()
            if slot and url:
                cur_map[slot] = url
                updates[slot] = url
                changes.append(f"set:{slot}")

    if not updates:
        return []

    # ১. SQLite site_media আপডেট
    if db_path is not None:
        try:
            con = sqlite3.connect(str(db_path))
            for slot, url in updates.items():
                cur = con.execute("UPDATE site_media SET url = ?, updated_at = CURRENT_TIMESTAMP WHERE slot = ?", (url, slot))
                if cur.rowcount == 0:
                    con.execute(
                        "INSERT INTO site_media (slot, label, url, default_url) VALUES (?, ?, ?, ?)",
                        (slot, slot.replace("_", " ").title(), url, url),
                    )
            con.commit()
            con.close()
        except Exception as e:
            print(f"[WEB_EDITOR MEDIA DB ERR] {e}")

    # ২. lib/siteImages.js আপডেট
    if si_path.exists():
        try:
            txt = si_path.read_text(encoding="utf-8")
            for slot, url in updates.items():
                pat = re.compile(rf"""(['"]{re.escape(slot)}['"]\s*:\s*)(['"])[^'"]*\2""")
                if pat.search(txt):
                    txt = pat.sub(rf'\1"{url}"', txt, count=1)
            si_path.write_text(txt, encoding="utf-8")
        except Exception as e:
            print(f"[WEB_EDITOR SITEIMAGES ERR] {e}")

    return changes



_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
_LATEST_IMG_CUES = (
    "শেষের ছবি", "সর্বশেষ ছবি", "সবশেষ ছবি", "নতুন ছবিটা", "সর্বশেষ স্ক্রিনশট", "শেষের স্ক্রিনশট",
    "latest photo", "latest image", "newest photo", "newest image", "last photo", "last image",
    "recent photo", "recent image", "latest screenshot", "last screenshot", "latest",
)
_FOLDER_IMG_CUES = (
    "ডাউনলোড", "ডেস্কটপ", "পিকচার", "স্ক্রিনশট", "ফোল্ডার",
    "download", "desktop", "picture", "screenshot",
)


def _find_latest_local_image(hint_text: str, extra_dirs: list[Path] | None = None) -> Path | None:
    """ইউজার নাম না বললেও Downloads / Desktop / Pictures / Screenshots থেকে সবচেয়ে নতুন ছবিটা খুঁজে আনে।"""
    low = (hint_text or "").lower()
    if extra_dirs:
        search_dirs = list(extra_dirs)
    else:
        home = Path.home()
        if any(k in low for k in ("স্ক্রিনশট", "screenshot")):
            search_dirs = [home / "Desktop" / "JARVIS_Screenshots", home / "Pictures" / "Screenshots", home / "Pictures"]
        elif any(k in low for k in ("ডাউনলোড", "download")):
            search_dirs = [home / "Downloads"]
        elif any(k in low for k in ("ডেস্কটপ", "desktop")):
            search_dirs = [home / "Desktop"]
        elif any(k in low for k in ("পিকচার", "picture")):
            search_dirs = [home / "Pictures", home / "Pictures" / "Screenshots"]
        else:
            search_dirs = [
                home / "Downloads",
                home / "Desktop",
                home / "Pictures",
                home / "Pictures" / "Screenshots",
                home / "Desktop" / "JARVIS_Screenshots",
            ]

    best_file: Path | None = None
    best_mtime = -1.0
    for d in search_dirs:
        if not d.exists() or not d.is_dir():
            continue
        try:
            for item in d.iterdir():
                if item.is_file() and item.suffix.lower() in _IMAGE_EXTS:
                    mt = item.stat().st_mtime
                    if mt > best_mtime:
                        best_mtime = mt
                        best_file = item
        except Exception:
            continue
    return best_file


def _copy_latest_local_image_to_public(hint_text: str, frontend_dir: Path, extra_dirs: list[Path] | None = None) -> tuple[str, str]:
    """সবচেয়ে নতুন লোকাল ছবিটা খুঁজে frontend/public/uploads-এ কপি করে web path দেয়।"""
    src = _find_latest_local_image(hint_text, extra_dirs=extra_dirs)
    if src is None:
        return "", ""
    uploads_dir = frontend_dir / "public" / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = re.sub(r"[^a-z0-9]+", "-", src.stem.lower()).strip("-")[:28] or "photo"
    dst_name = f"local-{safe_stem}-{int(time.time())}{src.suffix.lower()}"
    shutil.copy2(src, uploads_dir / dst_name)
    return f"/uploads/{dst_name}", src.name


def edit_website_live(
    builder,
    instruction: str,
    project_query: str = "",
    image_query: str = "",
    local_image: str = "",
    quality: str = "medium",
    sid: int | None = None,
    abort_ev: threading.Event | None = None,
) -> tuple[bool, str]:
    project_dir = builder._find_project_dir(project_query)
    if project_dir is None:
        return False, "এডিট করার মতো কোনো ওয়েবসাইট বা গেম প্রজেক্ট পাওয়া যায়নি।"

    if not builder._is_alive(sid, abort_ev):
        return False, "কাজটি বাতিল করা হয়েছে।"

    frontend_dir = project_dir / "frontend"
    has_src = _has_src_dir(frontend_dir)
    bp = _load_project_blueprint(project_dir)
    is_game = bool(bp.get("is_game", False))

    builder._badge("LIVE EDIT ✏️")
    builder._subtitle(f"'{project_dir.name}' প্রজেক্টের ফাইল ও ডিজাইন পড়ে দেখছি...")

    # ইউজার নতুন ফিচার (ম্যাপ, ফোল্ডার, 3D জুস, সাউন্ড) চাইলে দরকারি মডিউল অটো যুক্ত করা
    module_notes, need_frontend_restart = _ensure_requested_modules(builder, project_dir, instruction, bp)

    replacement_image_url = ""
    _inst_low_img = (instruction or "").lower()
    _wants_latest_local = (
        any(c in _inst_low_img for c in _LATEST_IMG_CUES)
        and any(f in _inst_low_img for f in _FOLDER_IMG_CUES)
    ) or any(c in (local_image or "").lower() for c in ("latest", "newest", "recent", "শেষের", "সর্বশেষ"))

    if local_image and not _wants_latest_local:
        copied_path = wa.copy_local_image_to_public(local_image, frontend_dir)
        if not copied_path:
            if any(f in f"{local_image} {_inst_low_img}".lower() for f in _FOLDER_IMG_CUES):
                copied_path, orig_nm = _copy_latest_local_image_to_public(f"{local_image} {instruction}", frontend_dir)
                if copied_path:
                    replacement_image_url = copied_path
                    builder._subtitle(f"তোমার সর্বশেষ ছবি ({orig_nm}) সাইটে কপি করেছি...")
            if not replacement_image_url:
                return False, f"'{local_image}' ছবিটি Desktop, Pictures বা Downloads ফোল্ডারে পাওয়া যায়নি।"
        else:
            replacement_image_url = copied_path
            builder._subtitle(f"তোমার ছবিটি সাইটে কপি করেছি ({copied_path})...")
    elif _wants_latest_local:
        copied_path, orig_nm = _copy_latest_local_image_to_public(f"{local_image} {instruction}", frontend_dir)
        if not copied_path:
            return False, "তোমার বলা ফোল্ডারে কোনো নতুন ছবি (PNG/JPG/WEBP) পাওয়া যায়নি।"
        replacement_image_url = copied_path
        builder._subtitle(f"তোমার সর্বশেষ ছবি ({orig_nm}) সাইটে কপি করেছি...")
    elif image_query:
        builder._subtitle(f"নতুন ছবি খুঁজছি: '{image_query[:28]}'...")
        replacement_image_url = wa.fetch_single_image(
            query=image_query,
            seed_key=f"{project_dir.name}-edit-{int(time.time())}",
            width=1400,
            height=900,
            pexels_api_key=builder.pexels_api_key,
        )

    low_inst = (instruction or "").lower()
    need_backend = any(w in low_inst for w in BACKEND_EDIT_HINTS)

    files_map, all_rel_list = _collect_project_files(project_dir, include_backend=need_backend)
    if not files_map:
        return False, f"'{project_dir.name}' ফোল্ডারে এডিট করার মতো ফাইল পাওয়া যায়নি।"

    selected_files = _pick_relevant_files(files_map, instruction, is_game=is_game)
    file_context = "\n\n".join(f"--- FILE: {rel} ---\n{content}" for rel, content in selected_files)

    extra_img_note = ""
    if replacement_image_url:
        extra_img_note = (
            f"\nREPLACEMENT IMAGE READY TO USE: {replacement_image_url}\n"
            "Put this EXACT URL/path into the requested image slot.\n"
        )

    mod_note_txt = ("\nPRE-BUILT MODULES READY:\n" + "\n".join(f"- {n}" for n in module_notes) + "\n") if module_notes else ""

    bp_summary = {
        "brand_name": bp.get("brand_name", project_dir.name),
        "language": bp.get("language", "en"),
        "is_game": is_game,
        "game_mode": bp.get("game_mode", "none"),
        "palette": bp.get("palette", {}),
    }

    media_slots = _read_site_media_slots(project_dir, frontend_dir, has_src)
    media_slot_note = (
        f"\nLIVE SITE PHOTO SLOTS (SQLite site_media + SiteImage):\n{json.dumps(media_slots, ensure_ascii=False, indent=2)}\n"
        "To move/swap/replace a photo cleanly ('put this photo here, not there'), output ===MEDIA_OPS=== JSON block "
        "with ops like {\"op\":\"move\",\"from_slot\":\"...\",\"to_slot\":\"...\"} or {\"op\":\"swap\",\"slot_a\":\"...\",\"slot_b\":\"...\"} "
        "or {\"op\":\"set\",\"slot\":\"...\",\"url\":\"...\"}!\n"
    ) if media_slots else ""

    user_prompt = (
        f"Project folder: {project_dir.name}\n"
        f"Project identity & design DNA (MUST match language, palette, style & controls 100%):\n{json.dumps(bp_summary, ensure_ascii=False, indent=2)}\n"
        f"All project files: {json.dumps(all_rel_list, ensure_ascii=False)}\n"
        f"USER LIVE EDIT REQUEST: {instruction}\n"
        f"{extra_img_note}{mod_note_txt}{media_slot_note}\n"
        f"CURRENT FILE CONTENTS:\n{file_context}\n\n"
        "Seamlessly blend the new feature/change into the existing project so it matches everything (theme, language, layout, game physics/HUD) and works live immediately. "
        "Return ONLY the modified or newly created file(s) using ===FILE: relative/path=== ... ===END_FILE=== markers."
    )

    if not builder._is_alive(sid, abort_ev):
        return False, "কাজটি বাতিল করা হয়েছে।"

    builder._subtitle("সবকিছুর সাথে মিলিয়ে লাইভ আপডেট লিখছি...")
    try:
        raw = builder._call_coding_llm(
            system_prompt=wa.LIVE_EDIT_PROMPT,
            user_prompt=user_prompt,
            quality=quality,
            role="ui",
            max_tokens=15000,
            expect_json=False,
            temperature=0.2,
        )
    except Exception as e:
        return False, f"এডিট করতে সমস্যা হয়েছে: {str(e)[:120]}"

    if jarvis_fx is not None and raw:
        try:
            jarvis_fx.stream_code(f'LIVE EDIT // {project_dir.name}', raw)
        except Exception:
            pass
    parsed = wa.parse_file_blocks(raw)
    media_ops = _parse_media_ops(raw)
    media_changes = _apply_media_ops(project_dir, media_ops, frontend_dir, has_src) if media_ops else []
    if media_changes:
        print(f"[WEB_EDITOR MEDIA OPS] Applied: {media_changes}")
    if not parsed and not media_changes:
        return False, "কোনো পরিবর্তন পাওয়া যায়নি। আরেকটু স্পষ্ট করে বলো কী যোগ বা বদল করতে হবে।"
    if not parsed and media_changes:
        return True, f"'{project_dir.name}'-এর ছবিটা একদম তোমার বলা ঠিক জায়গায় বসিয়ে দিয়েছি—পেজটা রিলোড করলেই দেখতে পাবে!"

    resolved_targets: list[tuple[str, Path, str]] = []
    for rel, new_code in parsed.items():
        tpath = _resolve_target_path(builder, project_dir, rel, has_src)
        resolved_targets.append((rel, tpath, new_code))

    snap_dir = _create_backup_snapshot(project_dir, [t[1] for t in resolved_targets], instruction)

    edited_backend = False
    edited_rels = []
    for rel, tpath, new_code in resolved_targets:
        tpath.parent.mkdir(parents=True, exist_ok=True)
        tpath.write_text(new_code, encoding="utf-8")
        edited_rels.append(rel)
        if rel.startswith("backend/"):
            edited_backend = True

    print(f"[WEB_EDITOR] Applied live edit to: {edited_rels}")

    if edited_backend:
        back_err = _validate_backend_files(builder, project_dir)
        if back_err:
            print(f"[WEB_EDITOR BACKEND CHECK]\n{back_err}")
            builder._subtitle("ব্যাকএন্ড এডিটে ছোট এরর ধরা পড়েছে, নিজেই ঠিক করছি...")
            backend_dir = project_dir / "backend"
            db_txt = (backend_dir / "db.js").read_text(encoding="utf-8") if (backend_dir / "db.js").exists() else ""
            srv_txt = (backend_dir / "server.js").read_text(encoding="utf-8") if (backend_dir / "server.js").exists() else ""
            fix_raw = builder._call_coding_llm(
                system_prompt=wa.DEBUG_FIX_PROMPT,
                user_prompt=(
                    f"Fix these backend error(s):\n{back_err}\n\n"
                    f"--- backend/db.js ---\n{db_txt}\n\n"
                    f"--- backend/server.js ---\n{srv_txt}\n\n"
                    "Return ONLY the fixed backend file(s) using ===FILE: backend/...=== markers."
                ),
                quality=quality,
                role="logic",
                max_tokens=12000,
                expect_json=False,
                temperature=0.1,
            )
            for frel, fcode in wa.parse_file_blocks(fix_raw).items():
                if frel.startswith("backend/"):
                    fp = project_dir / frel
                    fp.write_text(fcode, encoding="utf-8")

            back_err2 = _validate_backend_files(builder, project_dir)
            if back_err2:
                _restore_snapshot(project_dir, snap_dir)
                shutil.rmtree(snap_dir, ignore_errors=True)
                return False, f"ব্যাকএন্ড এডিটে এরর ছিল তাই আগের অবস্থায় ফিরিয়ে দিয়েছি: {back_err2[:140]}"

    is_running = bool(
        builder.active_project_dir
        and builder.active_project_dir.resolve() == project_dir.resolve()
        and builder.active_front_port
    )

    if (edited_backend or need_frontend_restart) and is_running:
        builder._subtitle("নতুন প্যাকেজ/ব্যাকএন্ড আপডেট হয়েছে, সার্ভার রিস্টার্ট করছি...")
        ok_r, msg_r = builder.launch_project(
            project_query=project_dir.name,
            port=builder.active_front_port,
            backend_port=builder.active_back_port,
            sid=sid,
            abort_ev=abort_ev,
        )
        if not ok_r:
            _restore_snapshot(project_dir, snap_dir)
            shutil.rmtree(snap_dir, ignore_errors=True)
            return False, f"সার্ভার রিস্টার্ট ব্যর্থ হওয়ায় আগের অবস্থায় ফিরিয়ে দিয়েছি ({msg_r})।"

    if is_running:
        if hasattr(builder, "_local_zero_credit_autofix"):
            try:
                builder._local_zero_credit_autofix(frontend_dir, has_src, bp)
            except Exception:
                pass
        builder._subtitle("ব্রাউজারে লাইভ আপডেট চেক করছি...")
        time.sleep(2.2)
        test_route = _guess_route_from_files(edited_rels)
        try:
            r = requests.get(f"http://127.0.0.1:{builder.active_front_port}{test_route}", timeout=8.0)
            if r.status_code >= 500:
                builder._subtitle("এডিটে ছোট এরর ধরা পড়েছে, নিজেই ঠিক করছি...")
                err_dump = "\n\n".join(
                    f"--- CURRENT FILE: {rel} ---\n{tpath.read_text(encoding='utf-8')}"
                    for rel, tpath, _ in resolved_targets
                    if not rel.startswith("backend/") and tpath.exists()
                )
                fix_raw = builder._call_coding_llm(
                    system_prompt=wa.DEBUG_FIX_PROMPT,
                    user_prompt=(
                        f"Live edit caused HTTP {r.status_code} on route {test_route}.\n"
                        f"Server response snippet:\n{r.text[:1400]}\n\n{err_dump}\n\n"
                        "Return ONLY the fixed file(s) using ===FILE: ...=== markers."
                    ),
                    quality=quality,
                    role="logic",
                    max_tokens=14000,
                    expect_json=False,
                    temperature=0.1,
                )
                fixed_blocks = wa.parse_file_blocks(fix_raw)
                for frel, fcode in fixed_blocks.items():
                    fp = _resolve_target_path(builder, project_dir, frel, has_src)
                    fp.write_text(fcode, encoding="utf-8")

                time.sleep(2.2)
                r2 = requests.get(f"http://127.0.0.1:{builder.active_front_port}{test_route}", timeout=8.0)
                if r2.status_code >= 500:
                    _restore_snapshot(project_dir, snap_dir)
                    shutil.rmtree(snap_dir, ignore_errors=True)
                    return False, "এডিট করার পর পেজে এরর আসছিল, তাই প্রজেক্ট ঠিক রাখতে আগের অবস্থায় ফিরিয়ে দিয়েছি।"
        except Exception as e:
            print(f"[WEB_EDITOR LIVE PING SKIP] {e}")

        extra_route = f" (নতুন পেজ: http://localhost:{builder.active_front_port}{test_route})" if test_route != "/" else ""
        return True, (
            f"'{project_dir.name}'-এ তোমার চাওয়া আপডেটটা পুরো ডিজাইনের সাথে মিলিয়ে লাইভ করে দিয়েছি{extra_route}। "
            "পছন্দ না হলে বলো, সাথে সাথে আগের অবস্থায় ফিরিয়ে দেব।"
        )

    return True, f"'{project_dir.name}' প্রজেক্টে তোমার চাওয়া পরিবর্তন সেভ করেছি। দেখতে চাইলে চালু করতে বলো।"


def undo_last_website_edit(builder, project_query: str = "") -> tuple[bool, str]:
    project_dir = builder._find_project_dir(project_query)
    if project_dir is None:
        return False, "কোনো ওয়েবসাইট বা গেম প্রজেক্ট পাওয়া যায়নি।"

    hist_root = project_dir / ".jarvis_history"
    if not hist_root.exists():
        return False, f"'{project_dir.name}' প্রজেক্টে ফিরিয়ে নেওয়ার মতো কোনো আগের এডিট নেই।"

    snaps = sorted([d for d in hist_root.iterdir() if d.is_dir() and d.name.startswith("edit_")])
    if not snaps:
        return False, f"'{project_dir.name}' প্রজেক্টে ফিরিয়ে নেওয়ার মতো কোনো আগের এডিট নেই।"

    latest_snap = snaps[-1]
    builder._badge("UNDO ↩️")
    builder._subtitle(f"'{project_dir.name}' আগের অবস্থায় ফিরিয়ে নিচ্ছি...")

    ok, old_inst, restored = _restore_snapshot(project_dir, latest_snap)
    if not ok:
        return False, "আগের অবস্থায় ফেরানো যায়নি।"

    shutil.rmtree(latest_snap, ignore_errors=True)
    print(f"[WEB_EDITOR UNDO] Restored: {restored} | Reverted: '{old_inst}'")
    return True, f"শেষ পরিবর্তনটা বাতিল করে '{project_dir.name}' আগের অবস্থায় ফিরিয়ে দিয়েছি।"