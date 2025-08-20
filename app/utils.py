
import re
import time
import logging
from html import escape as html_escape

def sleep_safely(seconds: float):
    try:
        time.sleep(seconds)
    except Exception:
        pass

def clean_text(s: str) -> str:
    if not s:
        return ""
    s = re.sub(r'\s+', ' ', s).strip()
    return s

def html_bold(s: str) -> str:
    return f"<b>{html_escape(s)}</b>"

def html_ital(s: str) -> str:
    return f"<i>{html_escape(s)}</i>"

def sanitize_for_html(s: str) -> str:
    # Telegram HTML parse mode needs <, >, & escaped; quotes are fine
    return html_escape(s or "")

def match_host_priority(url: str, priorities: list[str]) -> int:
    u = url.lower()
    for idx, key in enumerate(priorities):
        if key in u:
            return idx
    return len(priorities) + 100
