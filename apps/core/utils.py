"""Small helpers shared across apps."""

from datetime import date


def client_ip(request) -> str:
    """Real client IP behind Cloudflare Tunnel and Caddy.

    Cloudflare sets CF-Connecting-IP; Caddy forwards it. Fall back to REMOTE_ADDR.
    """
    meta = request.META
    ip = meta.get("HTTP_CF_CONNECTING_IP") or ""
    if not ip:
        forwarded = meta.get("HTTP_X_FORWARDED_FOR", "")
        ip = forwarded.split(",")[0].strip() if forwarded else ""
    return ip or meta.get("REMOTE_ADDR", "") or "unknown"


def financial_year_label(d: date) -> str:
    """Indian financial year (April to March) label, e.g. 2026-12-01 -> '26-27'."""
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start % 100:02d}-{(start + 1) % 100:02d}"
