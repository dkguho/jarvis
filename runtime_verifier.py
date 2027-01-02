import json
import urllib.error
import urllib.request

_ERROR_SIGNATURES = (
    "__next_error__",
    "Unhandled Runtime Error",
    "Application error: a client-side exception",
    "Module not found: Can't resolve",
    "Export default doesn't exist",
    "NEXT_HTTP_ERROR_FALLBACK",
)


def _fetch_text(url: str, timeout: float = 6.0) -> tuple[int, str, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "JARVIS-HealthCheck/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="ignore")
            return int(resp.status), body, ""
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", errors="ignore")
        except Exception:
            body = ""
        return int(e.code), body, f"HTTP {e.code}"
    except Exception as e:
        return 0, "", str(e)


def verify_live_site(frontend_url: str, backend_url: str = "", is_game: bool = False) -> tuple[bool, list[str]]:
    """লাইভ চলা সাইটের /, /admin এবং /api/site-config যাচাই করে ($0 খরচ)।"""
    issues: list[str] = []
    base_fe = (frontend_url or "").rstrip("/")
    base_be = (backend_url or "").rstrip("/")

    # ১. ব্যাকএন্ড /api/site-config চেক
    if base_be:
        code, body, err = _fetch_text(f"{base_be}/api/site-config", timeout=5.0)
        if code != 200:
            issues.append(f"Backend /api/site-config returned {code or err}")
        else:
            try:
                parsed = json.loads(body)
                if not isinstance(parsed, dict):
                    issues.append("Backend /api/site-config did not return JSON object")
            except Exception:
                issues.append("Backend /api/site-config returned invalid JSON")

    # ২. ফ্রন্টএন্ড হোম পেজ (/) ও অ্যাডমিন পেজ (/admin) চেক
    routes = ["/"] if is_game else ["/", "/admin"]
    for route in routes:
        code, body, err = _fetch_text(f"{base_fe}{route}", timeout=20.0)
        if code != 200:
            issues.append(f"Page {route} failed ({code or err})")
            continue
        if len(body.strip()) < 120:
            issues.append(f"Page {route} rendered empty body")
            continue
        for sig in _ERROR_SIGNATURES:
            if sig in body:
                issues.append(f"Page {route} contains runtime error marker: {sig}")
                break

    return (len(issues) == 0), issues