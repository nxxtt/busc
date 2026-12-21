import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit

TRACKING_PARAMS: frozenset[str] = frozenset(
    {"fbclid", "gclid", "msclkid", "igshid", "mc_cid", "mc_eid"}
)


def normalize(s: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", s).casefold().split())


def fold_accents(s: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFD", normalize(s)) if not unicodedata.combining(ch)
    )


def tokens(s: str) -> list[str]:
    return re.findall(r"\w+", normalize(s))


def is_http_url(url: str) -> bool:
    try:
        p = urlsplit(url.strip())
    except ValueError:
        return False
    return p.scheme.lower() in {"http", "https"} and bool(p.hostname)


def normalize_url(url: str) -> str:
    try:
        p = urlsplit(url.strip())
        scheme = p.scheme.lower()
        host = p.hostname
        port = p.port
    except ValueError:
        return ""
    if scheme not in {"http", "https"} or not host:
        return ""
    host = host.lower()
    if host.startswith("www."):
        host = host[4:]
    host_part = f"[{host}]" if ":" in host else host
    default_port = 443 if scheme == "https" else 80
    if port is not None and port != default_port:
        host_part = f"{host_part}:{port}"
    path = p.path or "/"
    if path != "/":
        path = path.rstrip("/") or "/"
    params = [
        (k, v)
        for k, v in parse_qsl(p.query, keep_blank_values=True)
        if k not in TRACKING_PARAMS and not k.startswith("utm_")
    ]
    params.sort(key=lambda kv: (kv[0], kv[1]))
    query = urlencode(params, doseq=True)
    base = f"{scheme}://{host_part}{path}"
    return f"{base}?{query}" if query else base
