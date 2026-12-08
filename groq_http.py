"""All HTTP calls to Groq go through here.

- Keep-alive: one requests.Session per thread (Streamlit runs sessions in threads), so later calls
  skip the TCP + TLS handshake (~0.6 s each on a slow link).
- Fail fast on a stalled connection: short connect timeout, then at most GROQ_CONNECT_RETRIES
  retries (hard cap 2), ONLY when the connection was never established, so the request cannot
  have reached Groq (no duplicate calls, nothing counted twice).
- Every retry and every slow call is logged server-side. Logs never contain the key, headers,
  request bodies, transcripts or replies.
"""
import logging
import threading
import time

import requests
import urllib3

import config

log = logging.getLogger("voice_assistant.groq")
_local = threading.local()
MAX_RETRIES_CAP = 2


def _session():
    s = getattr(_local, "session", None)
    if s is None:
        s = _local.session = requests.Session()
    return s


def _send(url, **kw):
    """The single network call (tests patch this)."""
    return _session().post(url, **kw)


def _never_reached_server(exc):
    """True when the TCP/TLS connection was never established (safe to retry a POST)."""
    if isinstance(exc, requests.exceptions.ConnectTimeout):
        return True
    if isinstance(exc, requests.exceptions.ConnectionError):
        reason = getattr(exc.args[0], "reason", None) if exc.args else None
        return isinstance(reason, (urllib3.exceptions.NewConnectionError, urllib3.exceptions.ConnectTimeoutError))
    return False


def post(path, **kw):
    """POST to Groq `path` (e.g. "/chat/completions"). Raises requests exceptions like requests.post."""
    url = f"{config.GROQ_BASE_URL}{path}"
    kw.setdefault("timeout", (config.GROQ_CONNECT_TIMEOUT, config.REQUEST_TIMEOUT))
    retries = max(0, min(MAX_RETRIES_CAP, config.GROQ_CONNECT_RETRIES))
    for attempt in range(retries + 1):
        start = time.time()
        try:
            r = _send(url, **kw)
        except requests.exceptions.RequestException as e:
            if attempt < retries and _never_reached_server(e):
                log.warning("Groq %s: connection not established (%s), retry %d/%d",
                            path, type(e).__name__, attempt + 1, retries)
                continue
            raise
        ms = int((time.time() - start) * 1000)
        if ms > 5000:
            log.warning("Groq %s: slow call %d ms (HTTP %s)", path, ms, getattr(r, "status_code", "?"))
        return r
