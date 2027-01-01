import json
import re
import shutil
import threading
import time
from pathlib import Path

import requests

import web_architect as wa

BACKEND_EDIT_HINTS = (
    "api", "backend", "database", "sqlite", "table", "route", "server",
    "admin", "upload", "panel", "cms", "login", "auth", "storage", "manage",
    "ডাটাবেস", "সার্ভার", "ব্যাকএন্ড", "এডমিন", "অ্যাডমিন", "আপলোড", "প্যানেল", "নিজের মত বসাতে",
)

ALLOWED_BACKEND_PKGS = {
    "express", "cors", "path", "fs", "crypto", "url", "os", "http", "https",
    "node:sqlite", "node:fs", "node:path", "node:crypto", "node:url",
}


def _has_src_dir(frontend_dir: Path) -> bool:
    return (frontend_dir / "src" / "app").exists()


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
        for name in ("db.js", "server.js"):
            p = backend_dir / name
            if p.exists():
                files_map[f"backend/{name}"] = p

    return files_map, sorted(files_map.keys())


def _pick_relevant_files(files_map: dict[str, Path], instruction: str, max_chars: int = 38000) -> list[tuple[str, str]]:
    low = (instruction or "").lower()
    scored: list[tuple[int, str]] = []

    for rel in files_map:
        score = 10
        rlow = rel.lower()

        if rlow == "app/page.js":
            score += 28
        if rlow == "app/globals.css":
            score += 20
        if "navbar" in rlow:
            score += 22
        if "footer" in rlow:
            score += 12
        if "siteimages" in rlow:
            score += 25

        if any(w in low for w in ("color", "colour", "theme", "background", "bg", "font", "dark", "light", "রঙ", "রং", "থিম", "ব্যাকগ্রাউন্ড", "ফন্ট")):
            if "globals.css" in rlow or "layout.js" in rlow:
                score += 60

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
    """ব্যাকএন্ডের সিনট্যাক্স, অচেনা npm প্যাকেজ (যেমন multer), এবং db.js রানটাইম যাচাই করে।"""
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
                    "Remove it and use ONLY Node built-ins (fs, path, crypto, node:sqlite) + express + cors "
                    "(for image upload, use express.json({ limit: '15mb' }) + base64 + fs.writeFileSync)."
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
        return False, "এডিট করার মতো কোনো ওয়েবসাইট প্রজেক্ট পাওয়া যায়নি।"

    if not builder._is_alive(sid, abort_ev):
        return False, "কাজটি বাতিল করা হয়েছে।"

    frontend_dir = project_dir / "frontend"
    has_src = _has_src_dir(frontend_dir)

    builder._badge("LIVE EDIT ✏️")
    builder._subtitle(f"'{project_dir.name}' প্রজেক্টের ফাইল খুঁজে দেখছি...")

    replacement_image_url = ""
    if local_image:
        copied_path = wa.copy_local_image_to_public(local_image, frontend_dir)
        if not copied_path:
            return False, f"'{local_image}' ছবিটি Desktop, Pictures বা Downloads ফোল্ডারে পাওয়া যায়নি।"
        replacement_image_url = copied_path
        builder._subtitle(f"তোমার ছবিটি সাইটে কপি করেছি ({copied_path})...")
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

    selected_files = _pick_relevant_files(files_map, instruction)
    file_context = "\n\n".join(f"--- FILE: {rel} ---\n{content}" for rel, content in selected_files)

    extra_img_note = ""
    if replacement_image_url:
        extra_img_note = (
            f"\nREPLACEMENT IMAGE READY TO USE: {replacement_image_url}\n"
            "Put this EXACT URL/path into the specific <img> tag requested by the user.\n"
        )

    user_prompt = (
        f"Project folder: {project_dir.name}\n"
        f"All project files: {json.dumps(all_rel_list, ensure_ascii=False)}\n"
        f"USER LIVE EDIT REQUEST: {instruction}\n"
        f"{extra_img_note}\n"
        f"CURRENT FILE CONTENTS:\n{file_context}\n\n"
        "Apply ONLY the requested change(s). Return ONLY the modified or newly created file(s) "
        "using ===FILE: relative/path=== ... ===END_FILE=== markers."
    )

    if not builder._is_alive(sid, abort_ev):
        return False, "কাজটি বাতিল করা হয়েছে।"

    builder._subtitle("লাইভ এডিট কোড তৈরি করছি...")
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

    parsed = wa.parse_file_blocks(raw)
    if not parsed:
        return False, "কোনো ফাইলের পরিবর্তন পাওয়া যায়নি। আরেকটু স্পষ্ট করে বলো কী বদলাতে হবে।"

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

    # ব্যাকএন্ড এডিট হলে সিনট্যাক্স, অচেনা প্যাকেজ ও SQLite রানটাইম চেক + ১ বার অটো-ফিক্স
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

    if edited_backend and is_running:
        builder._subtitle("ব্যাকএন্ড আপডেট হয়েছে, সার্ভার রিস্টার্ট করছি...")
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
            return False, f"ব্যাকএন্ড রিস্টার্ট ব্যর্থ হওয়ায় আগের অবস্থায় ফিরিয়ে দিয়েছি ({msg_r})।"

    if is_running:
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
                    return False, "এডিট করার পর পেজে এরর আসছিল, তাই সাইট ঠিক রাখতে আগের অবস্থায় ফিরিয়ে দিয়েছি।"
        except Exception as e:
            print(f"[WEB_EDITOR LIVE PING SKIP] {e}")

        extra_route = f" (নতুন পেজ: http://localhost:{builder.active_front_port}{test_route})" if test_route != "/" else ""
        return True, (
            f"'{project_dir.name}' ওয়েবসাইটে তোমার চাওয়া পরিবর্তন করে দিয়েছি{extra_route}—ব্রাউজারে এখনই লাইভ দেখা যাচ্ছে। "
            "পছন্দ না হলে বলো, আগের অবস্থায় ফিরিয়ে দেব।"
        )

    return True, f"'{project_dir.name}' প্রজেক্টের ফাইল আপডেট করে সেভ করেছি। দেখতে চাইলে সাইটটা চালু করতে বলো।"


def undo_last_website_edit(builder, project_query: str = "") -> tuple[bool, str]:
    project_dir = builder._find_project_dir(project_query)
    if project_dir is None:
        return False, "কোনো ওয়েবসাইট প্রজেক্ট পাওয়া যায়নি।"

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
