
from __future__ import annotations
import re
import logging
from typing import List, Dict, Optional, Tuple
import requests
from bs4 import BeautifulSoup
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
from .utils import clean_text, sleep_safely, match_host_priority

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}

class FetchError(Exception):
    pass

@retry(
    reraise=True,
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    retry=retry_if_exception_type(FetchError),
)
def fetch(url: str, timeout: int) -> str:
    try:
        resp = requests.get(url, headers=DEFAULT_HEADERS, timeout=timeout)
        if resp.status_code >= 400:
            raise FetchError(f"HTTP {resp.status_code} for {url}")
        return resp.text
    except requests.RequestException as e:
        raise FetchError(str(e))

def soupify(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "lxml")

def absolutize(base: str, url: str) -> str:
    if url.startswith("http://") or url.startswith("https://"):
        return url
    if url.startswith("//"):
        return "https:" + url
    if url.startswith("/"):
        # join with base domain
        from urllib.parse import urljoin
        return urljoin(base, url)
    from urllib.parse import urljoin
    return urljoin(base + "/", url)

def parse_listing(base_url: str, category_url: str, html: str) -> List[Tuple[str,str,str]]:
    """
    Returns list of (post_url, title, date_text) tuples.
    """
    soup = soupify(html)
    items = []
    # Posts appear in article or div containers with links
    for a in soup.select("article a[href], .blog .post a[href], .post a[href]"):
        href = a.get("href") or ""
        title = clean_text(a.get_text(" ", strip=True))
        if not href or not title:
            continue
        # Heuristic: href contains the year/month slug and not category page
        if re.search(r'/\d{4}/\d{2}/', href) and not href.endswith(("/category/", "/tag/")):
            post_url = absolutize(base_url, href)
            # Try to find date near the card (optional)
            date_text = ""
            parent = a.find_parent(["article","div","li"])
            if parent:
                date_el = parent.find(string=re.compile(r'\d{4}|\bAugust\b|\bSeptember\b|\bJanuary\b', re.I))
                if date_el:
                    date_text = clean_text(str(date_el))
            items.append((post_url, title, date_text))
    # Deduplicate preserving order
    seen = set()
    unique = []
    for u in items:
        if u[0] not in seen:
            unique.append(u); seen.add(u[0])
    return unique

def _extract_section_links(soup: BeautifulSoup, heading_text: str) -> List[Tuple[str,str]]:
    """
    Find a heading that roughly matches 'Download for WINDOWS' and collect
    subsequent anchor links until next heading.
    Returns list of (label, url).
    """
    # Headings could be h2/h3/strong/paragraphs with text
    regex = re.compile(rf'\b{re.escape(heading_text)}\b', re.I)
    candidates = []
    for tag in soup.find_all(text=regex):
        candidates.append(tag.parent)
    links: List[Tuple[str,str]] = []
    for head in candidates:
        # Collect sibling nodes until next heading
        sib = head.next_sibling
        while sib:
            if getattr(sib, "name", None) and sib.name.lower() in {"h1","h2","h3","h4","strong"}:
                break
            for a in getattr(sib, "select", lambda _ : [])("a[href]"):
                label = clean_text(a.get_text(" ", strip=True))
                url = a.get("href","")
                if url:
                    links.append((label, url))
            sib = sib.next_sibling
        if links:
            break
    # Fallback: search for anchors that contain 'Download' and platform keyword
    if not links:
        plat = heading_text.split()[-1]  # 'Windows' etc
        for a in soup.select("a[href]"):
            txt = clean_text(a.get_text(" ", strip=True))
            if ('download' in txt.lower() or 'Download' in txt) and plat.lower() in txt.lower():
                links.append((txt, a.get("href","")))
    # Deduplicate by href
    seen = set(); uniq = []
    for lbl, href in links:
        if href and href not in seen:
            uniq.append((lbl, href)); seen.add(href)
    return uniq

def parse_post(base_url: str, post_url: str, html: str, preferred_hosts: List[str], max_preview_images: int = 1) -> Dict:
    soup = soupify(html)
    # Title
    title = clean_text(soup.find("h1").get_text(" ", strip=True) if soup.find("h1") else "")
    # Date (try to find time or date text)
    date_text = ""
    time_el = soup.find("time")
    if time_el and time_el.get("datetime"):
        date_text = clean_text(time_el.get("datetime"))
    else:
        # broad search
        dt = soup.find(string=re.compile(r'\b\d{1,2}\s+\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\b', re.I))
        if dt:
            date_text = clean_text(str(dt))
    # Description (first few paragraphs)
    desc_parts = []
    content = soup.select_one("article, .post, .entry-content, .blog, .content")
    if not content:
        content = soup
    for p in content.find_all(["p","li"], limit=8):
        text = clean_text(p.get_text(" ", strip=True))
        if len(text) > 15 and not text.lower().startswith("download"):
            desc_parts.append(text)
        if sum(len(x) for x in desc_parts) > 900:
            break
    description = "\n".join(desc_parts)[:1200]

    # Tags/genres (best-effort; might be in anchors near 'Tags:' label)
    tags: List[str] = []
    for label in content.find_all(string=re.compile(r'\bTags?\b|\bGenre\b', re.I)):
        parent = label.parent
        if parent:
            for a in parent.find_all("a"):
                t = clean_text(a.get_text(" ", strip=True)).lower().replace(" ", "_")
                if t and t not in tags:
                    tags.append(t)
    if not tags:
        # fallback: category breadcrumbs
        for a in soup.select("a[rel='category tag'], a[href*='/category/']"):
            t = clean_text(a.get_text(" ", strip=True)).lower().replace(" ", "_")
            if t and t not in tags:
                tags.append(t)

    # Preview images
    previews = []
    for img in content.find_all("img"):
        src = img.get("src") or img.get("data-src") or ""
        if src and not src.lower().endswith((".gif",)):
            previews.append(src)
        if len(previews) >= max_preview_images:
            break

    # Download links grouped by platform
    platforms = {
        "windows": _extract_section_links(soup, "Download for Windows"),
        "mac": _extract_section_links(soup, "Download for MAC"),
        "android": _extract_section_links(soup, "Download for Android"),
    }

    # Choose primary link for each platform by preferred host
    primary: Dict[str, Optional[str]] = {}
    mirrors: Dict[str, List[Tuple[str,str]]] = {}
    for plat, links in platforms.items():
        if not links:
            primary[plat] = None
            mirrors[plat] = []
            continue
        # sort by host priority
        sorted_links = sorted(links, key=lambda x: match_host_priority(x[1], preferred_hosts))
        primary[plat] = sorted_links[0][1]
        mirrors[plat] = sorted_links

    return {
        "url": post_url,
        "title": title,
        "date": date_text,
        "description": description,
        "tags": tags,
        "preview_images": previews,
        "links": {
            "primary": primary,
            "mirrors": mirrors,
        }
    }
