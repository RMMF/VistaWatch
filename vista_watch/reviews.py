import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup


@dataclass(frozen=True)
class RatingSummary:
    source: str
    rating_value: float | None
    rating_count: int | None


_RETAILER_HOSTS: dict[str, str] = {
    "walmart.com": "Walmart",
    "www.walmart.com": "Walmart",
    "homedepot.com": "Home Depot",
    "www.homedepot.com": "Home Depot",
    "lowes.com": "Lowe's",
    "www.lowes.com": "Lowe's",
    "target.com": "Target",
    "www.target.com": "Target",
    "amazon.com": "Amazon",
    "www.amazon.com": "Amazon",
}


def retailer_name_for_url(url: str) -> str | None:
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return None
    return _RETAILER_HOSTS.get(host)


_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)


def extract_first_retailer_url(text: str) -> str | None:
    if not text:
        return None
    for m in _URL_RE.finditer(text):
        url = m.group(0).rstrip("*.,);]")
        if retailer_name_for_url(url):
            return url
    return None


def _parse_aggregate_rating(obj: object) -> tuple[float | None, int | None]:
    if not isinstance(obj, dict):
        return None, None

    ar = obj.get("aggregateRating")
    if isinstance(ar, dict):
        rv = ar.get("ratingValue")
        rc = ar.get("reviewCount") or ar.get("ratingCount")
        try:
            rv_f = float(rv) if rv is not None else None
        except Exception:
            rv_f = None
        try:
            rc_i = int(str(rc).replace(",", "")) if rc is not None else None
        except Exception:
            rc_i = None
        if rv_f is not None or rc_i is not None:
            return rv_f, rc_i

    return None, None


def _iter_json_ld_objects(soup: BeautifulSoup):
    for tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = tag.string or tag.get_text() or ""
        raw = raw.strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue

        if isinstance(data, list):
            for it in data:
                yield it
        else:
            yield data


def _find_product_json_ld_rating(soup: BeautifulSoup) -> tuple[float | None, int | None]:
    # Try to find a Product node with aggregateRating
    for obj in _iter_json_ld_objects(soup):
        if isinstance(obj, dict):
            t = obj.get("@type")
            if isinstance(t, list):
                is_product = any(str(x).lower() == "product" for x in t)
            else:
                is_product = str(t).lower() == "product"

            if is_product:
                rv, rc = _parse_aggregate_rating(obj)
                if rv is not None or rc is not None:
                    return rv, rc

            # Some sites wrap product under @graph
            graph = obj.get("@graph")
            if isinstance(graph, list):
                for node in graph:
                    if not isinstance(node, dict):
                        continue
                    t2 = node.get("@type")
                    if str(t2).lower() == "product":
                        rv, rc = _parse_aggregate_rating(node)
                        if rv is not None or rc is not None:
                            return rv, rc

    return None, None


def fetch_rating(url: str, session: requests.Session | None = None) -> RatingSummary | None:
    source = retailer_name_for_url(url)
    if not source:
        return None

    s = session or requests.Session()
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }

    resp = s.get(url, headers=headers, timeout=12, allow_redirects=True)
    if resp.status_code >= 400:
        return None

    soup = BeautifulSoup(resp.text, "html.parser")

    rv, rc = _find_product_json_ld_rating(soup)

    if source == "Amazon":
        if rv is None:
            try:
                alt = soup.select_one("span.a-icon-alt")
                if alt:
                    m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s+out\s+of\s+5", alt.get_text(" ", strip=True))
                    if m:
                        rv = float(m.group(1))
            except Exception:
                pass
        if rc is None:
            try:
                t = soup.select_one("span#acrCustomerReviewText")
                if t:
                    m = re.search(r"([0-9,]+)", t.get_text(" ", strip=True))
                    if m:
                        rc = int(m.group(1).replace(",", ""))
            except Exception:
                pass

    # Best-effort fallback regexes (different retailers expose different inline JSON)
    if rv is None:
        m = re.search(r"\"averageRating\"\s*:\s*([0-9]+(?:\.[0-9]+)?)", resp.text)
        if m:
            try:
                rv = float(m.group(1))
            except Exception:
                pass
    if rc is None:
        m = re.search(r"\"reviewCount\"\s*:\s*([0-9,]+)", resp.text)
        if m:
            try:
                rc = int(m.group(1).replace(",", ""))
            except Exception:
                pass
        if rc is None:
            m = re.search(r"\"ratingCount\"\s*:\s*([0-9,]+)", resp.text)
            if m:
                try:
                    rc = int(m.group(1).replace(",", ""))
                except Exception:
                    pass

    if rv is None and rc is None:
        return RatingSummary(source=source, rating_value=None, rating_count=None)

    return RatingSummary(source=source, rating_value=rv, rating_count=rc)


def is_rating_fresh(fetched_at: datetime | None, *, ttl_hours: int = 24) -> bool:
    if not fetched_at:
        return False
    return fetched_at >= datetime.utcnow() - timedelta(hours=ttl_hours)
