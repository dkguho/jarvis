import os
import shutil
import subprocess
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CACHE_ROOT = BASE_DIR / ".jarvis_cache"
FRONTEND_CACHE = CACHE_ROOT / "frontend_base"
BACKEND_CACHE = CACHE_ROOT / "backend_base"
WIN_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

_FRONTEND_CONFIG_FILES = (
    "package.json",
    "package-lock.json",
    "postcss.config.mjs",
    "next.config.mjs",
    "jsconfig.json",
)


def fast_copy_dir(src: Path, dst: Path) -> bool:
    """Windows-এ robocopy (/MT:16) দিয়ে হাজার হাজার node_modules ফাইল মাত্র কয়েক সেকেন্ডে কপি করে।"""
    if not src.exists():
        return False
    dst.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        try:
            res = subprocess.run(
                [
                    "robocopy",
                    str(src),
                    str(dst),
                    "/E",
                    "/MT:16",
                    "/R:1",
                    "/W:1",
                    "/NFL",
                    "/NDL",
                    "/NJH",
                    "/NJS",
                    "/NC",
                    "/NS",
                    "/NP",
                ],
                capture_output=True,
                timeout=120,
                creationflags=WIN_NO_WINDOW,
            )
            # robocopy-তে 0 থেকে 7 মানে সফল কপি, 8 বা বেশি মানে এরর
            if res.returncode < 8:
                return True
        except Exception:
            pass
    try:
        shutil.copytree(src, dst, dirs_exist_ok=True)
        return True
    except Exception:
        return False


def has_frontend_cache() -> bool:
    nm = FRONTEND_CACHE / "node_modules"
    return (
        (FRONTEND_CACHE / "package.json").exists()
        and (nm / "next").exists()
        and (nm / "react").exists()
    )


def has_backend_cache() -> bool:
    nm = BACKEND_CACHE / "node_modules"
    return (
        (BACKEND_CACHE / "package.json").exists()
        and (nm / "express").exists()
        and (nm / "cors").exists()
    )


def save_frontend_cache(frontend_dir: Path, force: bool = False) -> bool:
    """সফল একটি Next.js ফোল্ডার থেকে শুধু দরকারি কনফিগ ও node_modules ক্যাশে জমিয়ে রাখে।"""
    if not force and has_frontend_cache():
        return True
    nm_src = frontend_dir / "node_modules"
    if not (frontend_dir / "package.json").exists() or not (nm_src / "next").exists():
        return False

    t0 = time.time()
    FRONTEND_CACHE.mkdir(parents=True, exist_ok=True)
    for fname in _FRONTEND_CONFIG_FILES:
        src_f = frontend_dir / fname
        if src_f.exists():
            shutil.copy2(src_f, FRONTEND_CACHE / fname)

    ok = fast_copy_dir(nm_src, FRONTEND_CACHE / "node_modules")
    if ok:
        print(f"[JARVIS CACHE] Frontend base cached in {time.time() - t0:.1f}s -> {FRONTEND_CACHE}")
    return ok


def save_backend_cache(backend_dir: Path, force: bool = False) -> bool:
    """Express ও CORS প্যাকেজ ক্যাশে জমিয়ে রাখে।"""
    if not force and has_backend_cache():
        return True
    nm_src = backend_dir / "node_modules"
    if not (backend_dir / "package.json").exists() or not (nm_src / "express").exists():
        return False

    t0 = time.time()
    BACKEND_CACHE.mkdir(parents=True, exist_ok=True)
    for fname in ("package.json", "package-lock.json"):
        src_f = backend_dir / fname
        if src_f.exists():
            shutil.copy2(src_f, BACKEND_CACHE / fname)

    ok = fast_copy_dir(nm_src, BACKEND_CACHE / "node_modules")
    if ok:
        print(f"[JARVIS CACHE] Backend base cached in {time.time() - t0:.1f}s -> {BACKEND_CACHE}")
    return ok


def seed_frontend_from_cache(frontend_dir: Path) -> bool:
    """ইন্টারনেট ছাড়াই ক্যাশ থেকে কয়েক সেকেন্ডে নতুন ফ্রন্টএন্ড প্রজেক্ট রেডি করে দেয়।"""
    if not has_frontend_cache():
        return False
    t0 = time.time()
    frontend_dir.mkdir(parents=True, exist_ok=True)
    for fname in _FRONTEND_CONFIG_FILES:
        src_f = FRONTEND_CACHE / fname
        if src_f.exists():
            shutil.copy2(src_f, frontend_dir / fname)

    ok = fast_copy_dir(FRONTEND_CACHE / "node_modules", frontend_dir / "node_modules")
    if not ok:
        return False

    for sub in ("app", "components", "lib", "public"):
        (frontend_dir / sub).mkdir(parents=True, exist_ok=True)

    print(f"[JARVIS CACHE] Frontend seeded from local cache in {time.time() - t0:.1f}s (skipped create-next-app!)")
    return True


def seed_backend_from_cache(backend_dir: Path) -> bool:
    """ক্যাশ থেকে ১-২ সেকেন্ডে Express ও CORS রেডি করে দেয়।"""
    if not has_backend_cache():
        return False
    t0 = time.time()
    backend_dir.mkdir(parents=True, exist_ok=True)
    ok = fast_copy_dir(BACKEND_CACHE / "node_modules", backend_dir / "node_modules")
    if ok:
        print(f"[JARVIS CACHE] Backend node_modules seeded in {time.time() - t0:.1f}s!")
    return ok


def get_missing_packages(target_dir: Path, required_pkgs: list[str]) -> list[str]:
    """কোন প্যাকেজগুলো এখনো node_modules-এ নেই শুধু সেগুলোর লিস্ট দেয়।"""
    nm = target_dir / "node_modules"
    missing = []
    for pkg in required_pkgs:
        clean = str(pkg or "").strip()
        if not clean:
            continue
        if not (nm / clean).exists():
            missing.append(clean)
    return missing


def warm_cache_from_existing_projects() -> tuple[bool, bool]:
    """ডেস্কটপের JARVIS_Websites-এ আগে বানানো সাইট থেকে ০ ইন্টারনেট ডেটায় ক্যাশ রেডি করে।"""
    ws_root = Path.home() / "Desktop" / "JARVIS_Websites"
    fe_ok = has_frontend_cache()
    be_ok = has_backend_cache()
    if not ws_root.exists():
        return fe_ok, be_ok

    dirs = sorted([d for d in ws_root.iterdir() if d.is_dir()], key=lambda p: p.stat().st_mtime, reverse=True)
    for d in dirs:
        if not fe_ok and (d / "frontend" / "node_modules" / "next").exists():
            fe_ok = save_frontend_cache(d / "frontend")
        if not be_ok and (d / "backend" / "node_modules" / "express").exists():
            be_ok = save_backend_cache(d / "backend")
        if fe_ok and be_ok:
            break
    return fe_ok, be_ok