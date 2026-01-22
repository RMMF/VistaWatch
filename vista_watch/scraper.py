import re
from dataclasses import dataclass
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from .reviews import extract_first_retailer_url


BASE_URL = "https://vistaauction.com/"


@dataclass(frozen=True)
class AuctionSummary:
    auction_id: str | None
    title: str
    event_url: str


@dataclass(frozen=True)
class AuctionItem:
    title: str
    item_url: str | None


_AUCTION_ID_RE = re.compile(r"\bAuction\s+(\d{3,6})\b", re.IGNORECASE)


def fetch_upcoming_auctions(session: requests.Session | None = None) -> list[AuctionSummary]:
    s = session or requests.Session()
    resp = s.get(BASE_URL, timeout=20)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")

    auctions: dict[str, AuctionSummary] = {}
    for a in soup.find_all("a", href=True):
        href = a.get("href") or ""
        if "/Event/Details/" not in href:
            continue

        text = " ".join(a.get_text(" ", strip=True).split())
        if not text:
            continue

        m = _AUCTION_ID_RE.search(text)
        auction_id = m.group(1) if m else None

        event_url = urljoin(BASE_URL, href)
        key = event_url
        if key in auctions:
            continue

        auctions[key] = AuctionSummary(auction_id=auction_id, title=text, event_url=event_url)

    return list(auctions.values())


_ITEM_TITLE_RE = re.compile(r"\bItem\s*\d+\s*-\s*(.+?)\b(?:MSRP:|Quick\s+Bid|View\s+Details|$)", re.IGNORECASE)


def fetch_auction_items(event_url: str, session: requests.Session | None = None) -> list[AuctionItem]:
    s = session or requests.Session()
    resp = s.get(event_url, timeout=25)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")

    items: dict[str, AuctionItem] = {}

    for a in soup.find_all("a", href=True):
        label = " ".join(a.get_text(" ", strip=True).split()).lower()
        if "view details" not in label:
            continue

        href = a.get("href") or ""
        item_url = urljoin(BASE_URL, href) if href else None

        container = a
        for _ in range(4):
            if container.parent is None:
                break
            container = container.parent
            text = " ".join(container.get_text(" ", strip=True).split())
            m = _ITEM_TITLE_RE.search(text)
            if m:
                title = " ".join(m.group(1).strip().split())
                if title:
                    key = item_url or (event_url + "|" + title)
                    items[key] = AuctionItem(title=title, item_url=item_url)
                    break

    if items:
        return list(items.values())

    page_text = " ".join(soup.get_text(" ", strip=True).split())
    for m in _ITEM_TITLE_RE.finditer(page_text):
        title = " ".join(m.group(1).strip().split())
        if not title:
            continue
        key = event_url + "|" + title
        items[key] = AuctionItem(title=title, item_url=None)

    return list(items.values())


def fetch_item_product_url(item_url: str, session: requests.Session | None = None) -> str | None:
    if not item_url:
        return None

    s = session or requests.Session()
    resp = s.get(item_url, timeout=25)
    if resp.status_code >= 400:
        return None

    soup = BeautifulSoup(resp.text, "html.parser")

    # Prefer the "Product Link" section if present.
    try:
        for node in soup.find_all(string=re.compile(r"\bproduct\s+link\b", re.IGNORECASE)):
            container = node.parent
            if not container:
                continue

            for a in container.find_all("a", href=True):
                href = (a.get("href") or "").strip()
                url = extract_first_retailer_url(href)
                if url:
                    return url

            container_text = " ".join(container.get_text(" ", strip=True).split())
            url = extract_first_retailer_url(container_text)
            if url:
                return url
    except Exception:
        pass

    text = " ".join(soup.get_text(" ", strip=True).split())
    url = extract_first_retailer_url(text)
    if url:
        return url

    # Fallback: check anchors for known retailer domains
    for a in soup.find_all("a", href=True):
        href = (a.get("href") or "").strip()
        url = extract_first_retailer_url(href)
        if url:
            return url

    # Last resort: scan raw HTML (sometimes URLs appear outside visible text).
    url = extract_first_retailer_url(resp.text)
    if url:
        return url

    return None


def match_keywords(item_title: str, phrases: list[str]) -> list[str]:
    t = item_title.lower()
    matched: list[str] = []
    for p in phrases:
        raw = (p or "").strip()
        if not raw:
            continue

        parts = [seg.strip().lower() for seg in raw.split("|")]
        terms = [seg for seg in parts if seg]
        if not terms:
            continue

        def _term_matches(term: str) -> bool:
            if len(term) >= 2 and term.startswith('"') and term.endswith('"'):
                exact = term[1:-1].strip()
                if not exact:
                    return False
                return re.search(r"(?<![a-z0-9])" + re.escape(exact) + r"(?![a-z0-9])", t) is not None
            return term in t

        if all(_term_matches(term) for term in terms):
            matched.append(p)
    return matched
