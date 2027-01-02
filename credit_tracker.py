import datetime
import json
import os
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
USAGE_FILE = BASE_DIR / "credit_usage.json"
_LOCK = threading.Lock()
_SESSION_USD = 0.0
_SESSION_CALLS = 0

# প্রতি ১ মিলিয়ন টোকেনের আনুমানিক খরচ (USD) — যদি OpenRouter সরাসরি cost না পাঠায় তখন কাজে লাগে
_FALLBACK_RATES = [
    ("deepseek", (0.28, 0.42)),
    ("qwen3-coder", (0.30, 1.20)),
    ("qwen2.5-vl", (0.40, 0.40)),
    ("gpt-5.1-codex-mini", (0.25, 2.00)),
    ("gpt-4o-mini", (0.15, 0.60)),
    ("gemini-2.5-flash-lite", (0.10, 0.40)),
    ("gemini-2.5-flash", (0.30, 2.50)),
    ("gemma", (0.10, 0.20)),
    ("claude", (3.00, 15.00)),
]


def _today_key() -> str:
    return datetime.date.today().isoformat()


def _load_data() -> dict:
    if not USAGE_FILE.exists():
        return {"days": {}}
    try:
        data = json.loads(USAGE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("days"), dict):
            return data
    except Exception:
        pass
    return {"days": {}}


def _save_data(data: dict):
    try:
        USAGE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _estimate_usd(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    low = (model or "").lower()
    in_rate, out_rate = (0.30, 1.20)
    for key, rates in _FALLBACK_RATES:
        if key in low:
            in_rate, out_rate = rates
            break
    return ((prompt_tokens / 1_000_000.0) * in_rate) + ((completion_tokens / 1_000_000.0) * out_rate)


def get_daily_budget() -> float:
    raw = os.environ.get("JARVIS_DAILY_BUDGET", "2.00").strip()
    try:
        val = float(raw)
        return val if val > 0 else 2.0
    except Exception:
        return 2.0


def record_usage(model: str, usage_obj=None, tag: str = "chat", prompt_tokens: int = 0, completion_tokens: int = 0, cost_usd: float | None = None) -> float:
    """প্রতিটি OpenRouter কলের খরচ রেকর্ড করে ও টার্মিনালে সংক্ষেপে দেখায়।"""
    global _SESSION_USD, _SESSION_CALLS

    if usage_obj is not None:
        if isinstance(usage_obj, dict):
            prompt_tokens = int(usage_obj.get("prompt_tokens") or prompt_tokens or 0)
            completion_tokens = int(usage_obj.get("completion_tokens") or completion_tokens or 0)
            if cost_usd is None and usage_obj.get("cost") is not None:
                try:
                    cost_usd = float(usage_obj.get("cost"))
                except Exception:
                    pass
        else:
            prompt_tokens = int(getattr(usage_obj, "prompt_tokens", prompt_tokens) or 0)
            completion_tokens = int(getattr(usage_obj, "completion_tokens", completion_tokens) or 0)
            raw_c = getattr(usage_obj, "cost", None)
            if cost_usd is None and raw_c is not None:
                try:
                    cost_usd = float(raw_c)
                except Exception:
                    pass

    usd = float(cost_usd) if (cost_usd is not None and cost_usd >= 0) else _estimate_usd(model, prompt_tokens, completion_tokens)
    day = _today_key()

    with _LOCK:
        _SESSION_USD += usd
        _SESSION_CALLS += 1
        data = _load_data()
        rec = data["days"].get(day) or {"usd": 0.0, "calls": 0, "tokens": 0}
        rec["usd"] = round(float(rec.get("usd", 0.0)) + usd, 6)
        rec["calls"] = int(rec.get("calls", 0)) + 1
        rec["tokens"] = int(rec.get("tokens", 0)) + int(prompt_tokens + completion_tokens)
        data["days"][day] = rec
        # শেষ ১৪ দিনের হিসাব রাখা
        for old_k in sorted(data["days"].keys())[:-14]:
            data["days"].pop(old_k, None)
        _save_data(data)
        today_usd = rec["usd"]

    print(
        f"[JARVIS CREDIT] {tag} | {model} | +${usd:.4f} "
        f"| Session: ${_SESSION_USD:.4f} ({_SESSION_CALLS} calls) | Today: ${today_usd:.4f} / ${get_daily_budget():.2f}"
    )
    return usd


def is_over_budget() -> tuple[bool, float, float]:
    day = _today_key()
    budget = get_daily_budget()
    with _LOCK:
        data = _load_data()
        today_usd = float((data["days"].get(day) or {}).get("usd", 0.0))
    return (today_usd >= budget), today_usd, budget


def get_bengali_summary() -> str:
    day = _today_key()
    budget = get_daily_budget()
    with _LOCK:
        data = _load_data()
        rec = data["days"].get(day) or {"usd": 0.0, "calls": 0}
        today_usd = float(rec.get("usd", 0.0))
        today_calls = int(rec.get("calls", 0))
        sess_usd = _SESSION_USD
    today_cents = today_usd * 100.0
    sess_cents = sess_usd * 100.0
    return (
        f"আজ মোট {today_calls} বার এআই ব্যবহারে প্রায় {today_cents:.2f} সেন্ট খরচ হয়েছে, "
        f"এই সেশনে {sess_cents:.2f} সেন্ট। তোমার দৈনিক লিমিট {budget:.2f} ডলার সেট করা আছে।"
    )


def classify_api_error(exc) -> tuple[str, str]:
    """OpenRouter/নেটওয়ার্ক এরর চিনে পরিষ্কার ও সহজ বাংলা মেসেজ দেয়।"""
    txt = str(exc or "").strip()
    low = txt.lower()
    code = getattr(exc, "status_code", None)

    if "দৈনিক ক্রেডিট লিমিট" in txt:
        return "budget", txt

    if code == 402 or any(k in low for k in ("402", "insufficient credits", "payment required", "more credits", "out of credits")):
        return (
            "no_credit",
            "ওপেনরাউটারে ক্রেডিট শেষ হয়ে গেছে। ব্যালেন্স যোগ করলে আবার এআই কাজ করবে—ততক্ষণ অফলাইন কাজগুলো ঠিকমতোই চলবে।",
        )

    if code == 401 or any(k in low for k in ("401", "invalid api key", "unauthorized", "user not found")):
        return (
            "auth",
            "ওপেনরাউটারের এপিআই কী কাজ করছে না। .env ফাইলটা একটু দেখে নাও।",
        )

    if code == 429 or any(k in low for k in ("429", "rate limit", "too many requests", "temporarily rate-limited")):
        return (
            "rate_limit",
            "এআই সার্ভার এখন একটু ব্যস্ত আছে, কয়েক সেকেন্ড পর আবার চেষ্টা করো।",
        )

    if any(
        k in low
        for k in (
            "getaddrinfo",
            "nameresolutionerror",
            "apiconnectionerror",
            "connecterror",
            "connection error",
            "connection refused",
            "network is unreachable",
            "failed to establish a new connection",
            "no internet",
            "remoteprotocolerror",
        )
    ):
        return (
            "offline",
            "ইন্টারনেট কানেকশন পাওয়া যাচ্ছে না। নেট ঠিক হলে আবার চেষ্টা করো—তবে ভলিউম, ফাইল খোলা আর লোকাল সাইট অফলাইনেই চলবে।",
        )

    return "other", ""
