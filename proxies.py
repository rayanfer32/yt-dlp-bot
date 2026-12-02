"""
Runtime-managed yt-dlp proxy list.

Proxies are added and removed from Telegram with /proxy and persisted to
PROXIES_FILE (proxies.txt in the project root by default), so they survive
restarts. Downloads pick proxies round-robin, fail over to the next one on
error, and finally fall back to a direct connection.
"""

import os
import re
import threading
from urllib.parse import urlsplit

from config import MAX_PROXY_ATTEMPTS, PROXIES_FILE
from logger import setup_logger

logger = setup_logger("proxies")

SUPPORTED_SCHEMES = ("http", "https", "socks4", "socks4a", "socks5", "socks5h")

_lock = threading.Lock()
_proxies = []
_rr_index = 0


def normalize_proxy(raw):
    """
    Validate a proxy string and return it in a canonical form.
    Accepts full URLs (scheme://user:pass@host:port) and bare host:port
    (treated as http). Raises ValueError with a readable reason.
    """
    text = (raw or "").strip()
    if not text:
        raise ValueError("Empty proxy.")

    if "://" not in text:
        text = "http://" + text

    parts = urlsplit(text)
    scheme = parts.scheme.lower()
    if scheme not in SUPPORTED_SCHEMES:
        raise ValueError(
            f"Unsupported scheme '{parts.scheme}'. "
            f"Use one of: {', '.join(SUPPORTED_SCHEMES)}."
        )
    if not parts.hostname:
        raise ValueError("Missing host.")
    try:
        port = parts.port
    except ValueError:
        raise ValueError("Invalid port.")
    if port is None:
        raise ValueError("Missing port.")

    host = parts.hostname
    if parts.username is not None:
        credentials = parts.username
        if parts.password is not None:
            credentials += ":" + parts.password
        host = f"{credentials}@{host}"

    return f"{scheme}://{host}:{port}"


def redact_proxy(proxy):
    """Hide credentials so proxy URLs are safe to log and show in Telegram."""
    if not proxy:
        return "direct"
    return re.sub(r"//[^@/]*@", "//***@", proxy)


def _load():
    global _proxies
    loaded = []
    if os.path.exists(PROXIES_FILE):
        try:
            with open(PROXIES_FILE, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    try:
                        loaded.append(normalize_proxy(line))
                    except ValueError as e:
                        logger.warning(
                            f"Skipping invalid proxy in {PROXIES_FILE}: '{line}' ({e})"
                        )
        except OSError as e:
            logger.error(f"Could not read proxy file {PROXIES_FILE}: {e}")
    else:
        logger.info(f"No proxy file at {PROXIES_FILE}; all downloads go direct.")

    _proxies = loaded
    logger.info(f"Loaded {len(_proxies)} proxy/proxies from {PROXIES_FILE}")


def _save():
    """Write the list to disk. Raises OSError so callers can report failure."""
    try:
        with open(PROXIES_FILE, "w", encoding="utf-8") as fh:
            fh.write("# yt-dlp proxy list - managed with /proxy in Telegram\n")
            for proxy in _proxies:
                fh.write(proxy + "\n")
    except OSError as e:
        logger.error(f"Could not write proxy file {PROXIES_FILE}: {e}")
        raise


def list_proxies():
    with _lock:
        return list(_proxies)


def add_proxy(raw):
    """Add a proxy. Returns the new list length. Raises ValueError."""
    proxy = normalize_proxy(raw)
    with _lock:
        if proxy in _proxies:
            raise ValueError("That proxy is already in the list.")
        _proxies.append(proxy)
        _save()
        return len(_proxies)


def remove_proxy(arg):
    """Remove by 1-based index or by URL. Returns the removed proxy."""
    target_arg = (arg or "").strip()
    with _lock:
        if not _proxies:
            raise ValueError("The proxy list is already empty.")

        if target_arg.isdigit():
            index = int(target_arg) - 1
            if not (0 <= index < len(_proxies)):
                raise ValueError(f"No proxy at index {target_arg}.")
            removed = _proxies.pop(index)
        else:
            try:
                target = normalize_proxy(target_arg)
            except ValueError:
                target = target_arg
            if target not in _proxies:
                raise ValueError("That proxy is not in the list.")
            _proxies.remove(target)
            removed = target

        _save()
        return removed


def proxy_candidates(max_attempts=None):
    """
    Proxy sequence for one operation: up to N proxies starting at the current
    round-robin cursor, followed by None meaning "direct connection".

    Returns [None] when no proxies are configured.
    """
    global _rr_index
    with _lock:
        if not _proxies:
            return [None]

        attempts = max_attempts if max_attempts and max_attempts > 0 else MAX_PROXY_ATTEMPTS
        attempts = min(attempts, len(_proxies))

        sequence = [
            _proxies[(_rr_index + offset) % len(_proxies)]
            for offset in range(attempts)
        ]
        _rr_index = (_rr_index + attempts) % len(_proxies)

    sequence.append(None)
    return sequence


_load()
