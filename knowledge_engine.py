import base64
import io
import os
from pathlib import Path

import httpx
from rapidfuzz import fuzz

from memory_engine import ltm
from session_memory import memory

READABLE_EXTS = {".pdf", ".docx", ".txt", ".md", ".csv", ".py", ".json", ".log"}

GENERIC_LATEST_QUERIES = {
    "", "latest", "last", "recent", "pdf", "doc", "docx", "file",
    "শেষ", "সর্বশেষ", "লাস্ট", "ফাইল", "পিডিএফ", "ডকুমেন্ট",
}

BN_CITY_MAP = {
    "ঢাকা": "Dhaka",
    "চট্টগ্রাম": "Chittagong",
    "চিটাগাং": "Chittagong",
    "সিলেট": "Sylhet",
    "রাজশাহী": "Rajshahi",
    "খুলনা": "Khulna",
    "বরিশাল": "Barishal",
    "রংপুর": "Rangpur",
    "ময়মনসিংহ": "Mymensingh",
    "কুমিল্লা": "Comilla",
    "গাজীপুর": "Gazipur",
    "নারায়ণগঞ্জ": "Narayanganj",
    "কলকাতা": "Kolkata",
    "দিল্লি": "Delhi",
    "লন্ডন": "London",
    "নিউইয়র্ক": "New York",
}

WMO_WEATHER_BN = {
    0: "পরিষ্কার আকাশ",
    1: "প্রায় পরিষ্কার",
    2: "আংশিক মেঘলা",
    3: "ঘন মেঘলা",
    45: "কুয়াশাচ্ছন্ন",
    48: "ঘন কুয়াশা",
    51: "হালকা গুঁড়ি গুঁড়ি বৃষ্টি",
    53: "মাঝারি গুঁড়ি গুঁড়ি বৃষ্টি",
    55: "ঘন গুঁড়ি গুঁড়ি বৃষ্টি",
    61: "হালকা বৃষ্টি",
    63: "মাঝারি বৃষ্টি",
    65: "ভারী বৃষ্টি",
    71: "হালকা তুষারপাত",
    73: "মাঝারি তুষারপাত",
    75: "ভারী তুষারপাত",
    80: "হালকা বৃষ্টির ঝাপটা",
    81: "মাঝারি বৃষ্টির ঝাপটা",
    82: "প্রবল বৃষ্টির ঝাপটা",
    95: "বজ্রসহ বৃষ্টি",
    96: "বজ্র ও শিলাবৃষ্টি",
    99: "তীব্র বজ্র ও শিলাবৃষ্টি",
}


# ---- ১. লাইভ আবহাওয়া ও পূর্বাভাস (Open-Meteo — সম্পূর্ণ ফ্রি ও ফাস্ট) ----
def _detect_city_by_ip() -> str:
    try:
        with httpx.Client(timeout=4.0) as client:
            r = client.get("http://ip-api.com/json/?fields=status,city,country")
            if r.status_code == 200:
                data = r.json()
                if data.get("status") == "success" and data.get("city"):
                    return str(data["city"]).strip()
    except Exception:
        pass
    try:
        with httpx.Client(timeout=4.0) as client:
            r = client.get("https://ipapi.co/json/")
            if r.status_code == 200:
                city = str(r.json().get("city", "")).strip()
                if city:
                    return city
    except Exception:
        pass
    return "Dhaka"


def get_live_weather(city: str = "") -> str:
    raw_city = (city or "").strip()
    if not raw_city:
        raw_city = ltm.get_fact("city", "শহর", "location", "বাসা", "থাকি")
    if not raw_city:
        raw_city = _detect_city_by_ip()

    lookup_city = BN_CITY_MAP.get(raw_city, raw_city)
    try:
        with httpx.Client(timeout=7.0) as client:
            geo = client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": lookup_city, "count": 1, "language": "en", "format": "json"},
            ).json()
            results = geo.get("results") or []
            if not results:
                return f"'{raw_city}' শহরের আবহাওয়ার তথ্য পাওয়া যায়নি।"

            place = results[0]
            lat, lon = place["latitude"], place["longitude"]
            place_name = place.get("name", lookup_city)
            country = place.get("country", "")

            wx = client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
                    "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                    "timezone": "auto",
                    "forecast_days": 1,
                },
            ).json()

            cur = wx.get("current", {})
            daily = wx.get("daily", {})
            temp = cur.get("temperature_2m", "?")
            feels = cur.get("apparent_temperature", temp)
            hum = cur.get("relative_humidity_2m", "?")
            wind = cur.get("wind_speed_10m", "?")
            code = int(cur.get("weather_code", 0) or 0)
            cond = WMO_WEATHER_BN.get(code, "স্বাভাবিক আবহাওয়া")

            tmax = (daily.get("temperature_2m_max") or ["?"])[0]
            tmin = (daily.get("temperature_2m_min") or ["?"])[0]
            rain_prob = (daily.get("precipitation_probability_max") or [0])[0]

            return (
                f"শহর: {place_name}, {country} | বর্তমান তাপমাত্রা: {temp}°C (অনুভূত হচ্ছে {feels}°C) | "
                f"অবস্থা: {cond} | আর্দ্রতা: {hum}% | বাতাস: {wind} km/h | "
                f"আজকের সর্বোচ্চ/সর্বনিম্ন: {tmax}°C / {tmin}°C | বৃষ্টির সম্ভাবনা: {rain_prob}%"
            )
    except Exception as e:
        return f"আবহাওয়ার তথ্য আনতে নেটওয়ার্ক সমস্যা হয়েছে: {e}"


# ---- ২. লাইভ ওয়েব সার্চ (DuckDuckGo — কোনো API Key লাগে না) ----
def search_live_web(query: str, max_results: int = 5) -> str:
    q = (query or "").strip()
    if not q:
        return "সার্চ করার মতো কোনো টপিক পাওয়া যায়নি।"

    DDGS = None
    try:
        from ddgs import DDGS as _DDGS
        DDGS = _DDGS
    except ImportError:
        try:
            from duckduckgo_search import DDGS as _DDGS
            DDGS = _DDGS
        except ImportError:
            return "লাইভ ওয়েব সার্চের জন্য 'pip install ddgs' ইনস্টল করা দরকার।"

    try:
        with DDGS() as ddgs:
            results = list(ddgs.text(q, max_results=max_results))
        if not results:
            return f"'{q}' নিয়ে ওয়েবে কোনো স্পষ্ট তথ্য পাওয়া যায়নি।"

        lines = [f"ওয়েব সার্চ রেজাল্ট ('{q}'):"]
        for i, item in enumerate(results[:max_results], start=1):
            title = str(item.get("title", "")).strip()
            body = str(item.get("body", "")).strip()
            lines.append(f"{i}. {title}: {body[:260]}")
        return "\n".join(lines)[:2200]
    except Exception as e:
        return f"ওয়েব সার্চে সমস্যা হয়েছে: {str(e)[:120]}"


# ---- ৩. ডকুমেন্ট ও PDF রিডার (সাধারণ PDF + স্ক্যান করা PDF Vision OCR) ----
def _iter_readable_files(max_depth: int = 2) -> list[Path]:
    home = Path.home()
    roots = [home / "Downloads", home / "Desktop", home / "Documents"]
    skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv"}
    found: list[Path] = []

    def _walk(folder: Path, depth: int):
        if depth > max_depth or not folder.exists():
            return
        try:
            with os.scandir(folder) as it:
                for entry in it:
                    name = entry.name
                    if name.startswith("."):
                        continue
                    if entry.is_file(follow_symlinks=False):
                        if Path(name).suffix.lower() in READABLE_EXTS:
                            found.append(Path(entry.path))
                    elif entry.is_dir(follow_symlinks=False) and depth < max_depth:
                        if name.lower() not in skip_dirs:
                            _walk(Path(entry.path), depth + 1)
        except Exception:
            pass

    for r in roots:
        _walk(r, 0)
    return found


def _pil_to_b64_jpeg(pil_img, max_dim: int = 1400, quality: int = 80) -> str:
    img = pil_img.convert("RGB").copy()
    img.thumbnail((max_dim, max_dim))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _render_pdf_pages_to_b64(path: Path, max_pages: int = 4) -> list[str]:
    """
    স্ক্যান করা বা ছবির PDF থেকে প্রথম max_pages টি পৃষ্ঠা JPEG base64 হিসেবে বের করে।
    অগ্রাধিকার: 1) PyMuPDF (fitz) -> 2) pypdfium2 -> 3) pypdf এমবেডেড ইমেজ (কোনো বাড়তি প্যাকেজ ছাড়াই)।
    """
    try:
        from PIL import Image
    except ImportError:
        return []

    pages_b64: list[str] = []

    # মেথড ১: PyMuPDF (fitz) — সবচেয়ে দ্রুত ও পরিষ্কার
    try:
        import fitz

        doc = fitz.open(str(path))
        try:
            for i in range(min(len(doc), max_pages)):
                pix = doc[i].get_pixmap(dpi=150, alpha=False)
                pil_img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                pages_b64.append(_pil_to_b64_jpeg(pil_img))
        finally:
            doc.close()
        if pages_b64:
            print(f"[JARVIS PDF OCR] Rendered {len(pages_b64)} page(s) via PyMuPDF.")
            return pages_b64
    except ImportError:
        pass
    except Exception as e:
        print(f"[JARVIS PDF OCR] PyMuPDF error: {e}")

    # মেথড ২: pypdfium2
    try:
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(str(path))
        try:
            for i in range(min(len(pdf), max_pages)):
                pil_img = pdf[i].render(scale=2.0).to_pil()
                pages_b64.append(_pil_to_b64_jpeg(pil_img))
        finally:
            pdf.close()
        if pages_b64:
            print(f"[JARVIS PDF OCR] Rendered {len(pages_b64)} page(s) via pypdfium2.")
            return pages_b64
    except ImportError:
        pass
    except Exception as e:
        print(f"[JARVIS PDF OCR] pypdfium2 error: {e}")

    # মেথড ৩: pypdf-এর এমবেডেড স্ক্যান ইমেজ এক্সট্র্যাক্ট (জিরো এক্সট্রা ডিপেন্ডেন্সি)
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        for page in reader.pages[:max_pages]:
            imgs = getattr(page, "images", None) or []
            for img_obj in imgs:
                if len(pages_b64) >= max_pages:
                    break
                try:
                    pil_img = Image.open(io.BytesIO(img_obj.data))
                    if pil_img.width >= 150 and pil_img.height >= 150:
                        pages_b64.append(_pil_to_b64_jpeg(pil_img))
                except Exception:
                    continue
        if pages_b64:
            print(f"[JARVIS PDF OCR] Extracted {len(pages_b64)} embedded scan image(s) via pypdf.")
            return pages_b64
    except Exception as e:
        print(f"[JARVIS PDF OCR] pypdf image extract error: {e}")

    return []


def _extract_text_from_path(path: Path, max_chars: int = 5200, vision_ocr_cb=None) -> str:
    ext = path.suffix.lower()

    if ext == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            return "PDF পড়ার জন্য 'pip install pypdf' ইনস্টল করা দরকার।"
        try:
            reader = PdfReader(str(path))
            chunks = []
            total = 0
            for idx, page in enumerate(reader.pages[:12], start=1):
                txt = (page.extract_text() or "").strip()
                if txt:
                    chunks.append(f"[পৃষ্ঠা {idx}] {txt}")
                    total += len(txt)
                if total >= max_chars:
                    break
            content = "\n".join(chunks).strip()

            # টেক্সট লেয়ার খালি বা খুব কম হলে (স্ক্যান করা ছবির PDF) -> Vision OCR ফলব্যাক
            if len(content) < 40:
                if callable(vision_ocr_cb):
                    page_imgs = _render_pdf_pages_to_b64(path, max_pages=4)
                    if page_imgs:
                        ocr_text = (vision_ocr_cb(path.name, page_imgs) or "").strip()
                        if ocr_text:
                            return (
                                f"ফাইল: {path.name} (মোট {len(reader.pages)} পৃষ্ঠা, Vision OCR দিয়ে প্রথম {len(page_imgs)} পৃষ্ঠা পড়া হয়েছে)\n"
                                f"বিষয়বস্তু:\n{ocr_text[:max_chars]}"
                            )
                return (
                    f"ফাইল '{path.name}'-টি স্ক্যান করা ছবির PDF। "
                    "সব ধরনের স্ক্যান PDF পড়ার জন্য টার্মিনালে 'pip install pymupdf' ইনস্টল করলে JARVIS চোখ দিয়ে এটি পড়তে পারবে।"
                )

            return f"ফাইল: {path.name} (মোট {len(reader.pages)} পৃষ্ঠা)\nবিষয়বস্তু:\n{content[:max_chars]}"
        except Exception as e:
            return f"PDF ফাইল '{path.name}' পড়তে সমস্যা হয়েছে: {e}"

    if ext == ".docx":
        try:
            import docx
        except ImportError:
            return "Word (.docx) ফাইল পড়ার জন্য 'pip install python-docx' ইনস্টল করা দরকার।"
        try:
            doc = docx.Document(str(path))
            parts = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
            for tbl in doc.tables[:5]:
                for row in tbl.rows[:20]:
                    row_txt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
                    if row_txt:
                        parts.append(row_txt)
            content = "\n".join(parts).strip()
            if not content:
                return f"Word ফাইল '{path.name}'-টি খালি।"
            return f"ফাইল: {path.name}\nবিষয়বস্তু:\n{content[:max_chars]}"
        except Exception as e:
            return f"Word ফাইল '{path.name}' পড়তে সমস্যা হয়েছে: {e}"

    # .txt, .md, .csv, .py, .json, .log
    try:
        try:
            content = path.read_text(encoding="utf-8", errors="ignore").strip()
        except Exception:
            content = path.read_text(encoding="latin-1", errors="ignore").strip()
        if not content:
            return f"ফাইল '{path.name}'-টি খালি।"
        return f"ফাইল: {path.name}\nবিষয়বস্তু:\n{content[:max_chars]}"
    except Exception as e:
        return f"ফাইল '{path.name}' পড়তে সমস্যা হয়েছে: {e}"


def _pick_latest_file(ftype: str = "", q: str = "") -> Path | None:
    dl_dir = Path.home() / "Downloads"
    files = _iter_readable_files(max_depth=1)
    if dl_dir.exists():
        dl_files = [p for p in files if p.parent == dl_dir]
        if dl_files:
            files = dl_files
    if ftype == "pdf" or q == "pdf":
        files = [p for p in files if p.suffix.lower() == ".pdf"]
    elif ftype in ("doc", "docx", "word"):
        files = [p for p in files if p.suffix.lower() in (".docx", ".txt", ".md")]

    if not files:
        return None
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0]


def read_document_smart(
    query: str = "",
    latest: bool = False,
    file_type: str = "",
    vision_ocr_cb=None,
) -> str:
    q = (query or "").strip().lower()
    ftype = (file_type or "").strip().lower()

    # ডিরেক্ট ফাইল পাথ দেওয়া থাকলে
    if query and Path(query).is_file():
        return _extract_text_from_path(Path(query), vision_ocr_cb=vision_ocr_cb)

    # নির্দিষ্ট ফাইলের নাম থাকলে আগে ফাজি ম্যাচ করে খুঁজবে (latest=True হলেও নাম উপেক্ষা করবে না!)
    if q not in GENERIC_LATEST_QUERIES:
        files = _iter_readable_files(max_depth=2)
        scored = []
        for p in files:
            if ftype == "pdf" and p.suffix.lower() != ".pdf":
                continue
            stem = p.stem.lower()
            full = p.name.lower()
            if q in full:
                score = 96.0 if q == stem else 90.0
            else:
                score = max(fuzz.partial_ratio(q, stem), fuzz.ratio(q, full))
            if score >= 60.0:
                try:
                    mtime = p.stat().st_mtime
                except Exception:
                    mtime = 0.0
                scored.append((score, mtime, p))

        if scored:
            scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
            chosen = scored[0][2]
            memory.set_file_results(
                query,
                [{"name": p.name, "path": str(p), "folder": p.parent.name} for _, _, p in scored[:5]],
            )
            return _extract_text_from_path(chosen, vision_ocr_cb=vision_ocr_cb)

        if not latest:
            return f"'{query}' নামে কোনো পড়ার যোগ্য ফাইল (PDF/DOCX/TXT) পাওয়া যায়নি।"

    # সর্বশেষ ডাউনলোড বা জেনেরিক অনুরোধ
    chosen = _pick_latest_file(ftype=ftype, q=q)
    if not chosen:
        return "পড়ার মতো কোনো PDF বা ডকুমেন্ট ফাইল খুঁজে পাইনি।"
    memory.set_file_results(
        chosen.stem,
        [{"name": chosen.name, "path": str(chosen), "folder": chosen.parent.name}],
    )
    return _extract_text_from_path(chosen, vision_ocr_cb=vision_ocr_cb)