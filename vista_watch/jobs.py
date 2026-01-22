import os
import re
from datetime import datetime
from urllib.parse import urlparse

import requests

from .extensions import db
from .models import FoundItem, Keyword, User
from .notifier import send_discord_channel_message, send_discord_notification
from .reviews import fetch_rating, is_rating_fresh
from .scraper import (
    fetch_auction_items,
    fetch_item_product_url,
    fetch_upcoming_auctions,
    match_keywords,
)


_AUCTION_TITLE_DATETIME_RE = re.compile(
    r"\-\s*(\d{1,2})(?::(\d{2}))?\s*(AM|PM)\s+[A-Za-z]+,\s+([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?",
    re.IGNORECASE,
)


def parse_auction_local_dt(auction_title: str | None, now_local: datetime | None = None) -> datetime | None:
    if not auction_title:
        return None

    m = _AUCTION_TITLE_DATETIME_RE.search(auction_title)
    if not m:
        return None

    now = now_local or datetime.now()

    hour = int(m.group(1))
    minute = int(m.group(2) or "0")
    ampm = (m.group(3) or "").upper()
    month_name = m.group(4)
    day = int(m.group(5))

    if hour == 12:
        hour = 0
    if ampm == "PM":
        hour += 12

    try:
        month = datetime.strptime(month_name, "%B").month
    except Exception:
        try:
            month = datetime.strptime(month_name, "%b").month
        except Exception:
            return None

    try:
        dt = datetime(now.year, month, day, hour, minute)
    except Exception:
        return None

    return dt


def _shorten(url: str) -> str:
    if not url:
        return url

    try:
        host = (urlparse(url).hostname or "").lower()
        if host.endswith("vistaauction.com"):
            return url
    except Exception:
        pass

    if (os.environ.get("USE_URL_SHORTENER") or "").lower() not in {"1", "true", "yes"}:
        return url

    try:
        resp = requests.get("https://tinyurl.com/api-create.php", params={"url": url}, timeout=10)
        if resp.ok and resp.text.startswith("http"):
            return resp.text.strip()
    except Exception:
        pass

    return url


def run_poll_once(user_id: int | None = None) -> dict[str, int]:
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
    )
    auctions = fetch_upcoming_auctions(session=session)

    auction_items: list[tuple[object, list[object]]] = []
    total_items = 0
    auction_fetch_errors = 0
    auction_details: list[dict[str, object]] = []
    for auction in auctions:
        try:
            items = fetch_auction_items(auction.event_url, session=session)
            error_message = None
        except Exception:
            items = []
            auction_fetch_errors += 1
            error_message = "fetch_failed"

        auction_items.append((auction, items))
        total_items += len(items)
        auction_details.append(
            {
                "auction_id": getattr(auction, "auction_id", None),
                "title": getattr(auction, "title", ""),
                "event_url": getattr(auction, "event_url", ""),
                "items_parsed": len(items),
                "error": error_message,
            }
        )

    sample_titles: list[str] = []
    for _, items in auction_items:
        for it in items:
            sample_titles.append(it.title)
            if len(sample_titles) >= 10:
                break
        if len(sample_titles) >= 10:
            break

    users_q = User.query
    if user_id is not None:
        users_q = users_q.filter_by(id=user_id)
    users = users_q.all()

    stats = {
        "users": len(users),
        "auctions": len(auctions),
        "items_parsed": total_items,
        "auction_fetch_errors": auction_fetch_errors,
        "new_matches": 0,
        "notifications_sent": 0,
    }

    include_debug = user_id is not None

    for user in users:

        keywords = Keyword.query.filter_by(user_id=user.id).all()
        phrases = [k.phrase for k in keywords]
        if not phrases:
            continue

        enrich_existing_remaining = 10
        enrich_existing_ratings_remaining = 5

        keyword_hits: dict[str, int] | None = None
        if include_debug:
            keyword_hits = {p: 0 for p in phrases}

        new_for_user: list[FoundItem] = []

        now_local = datetime.now()
        existing_items = (
            FoundItem.query.filter_by(user_id=user.id)
            .order_by(FoundItem.last_seen_at.desc())
            .limit(400)
            .all()
        )
        for ei in existing_items:
            dt = parse_auction_local_dt(ei.auction_title, now_local=now_local)
            if dt is None:
                continue
            ei.is_elapsed = dt < now_local

        for auction, items in auction_items:
            for item in items:
                matched_phrases = match_keywords(item.title, phrases)
                if include_debug and keyword_hits is not None and matched_phrases:
                    for mp in matched_phrases:
                        keyword_hits[mp] = keyword_hits.get(mp, 0) + 1
                if not matched_phrases:
                    continue

                kw_phrase = matched_phrases[0]
                kw = next((k for k in keywords if k.phrase == kw_phrase), None)

                fingerprint = FoundItem.compute_fingerprint(item.title, item.item_url, auction.auction_id)
                existing = FoundItem.query.filter_by(user_id=user.id, fingerprint=fingerprint).first()

                now = datetime.utcnow()
                if existing:
                    existing.last_seen_at = now

                    if enrich_existing_remaining > 0 and item.item_url:
                        enrich_existing_remaining -= 1
                        try:
                            if not existing.product_url:
                                existing.product_url = fetch_item_product_url(item.item_url, session=session)
                        except Exception:
                            pass

                        if (
                            existing.product_url
                            and enrich_existing_ratings_remaining > 0
                            and (
                                (existing.product_rating_value is None and existing.product_rating_count is None)
                                or (not is_rating_fresh(existing.product_rating_fetched_at))
                            )
                        ):
                            enrich_existing_ratings_remaining -= 1
                            try:
                                rating = fetch_rating(existing.product_url, session=session)

                                if rating and rating.rating_value is None and rating.rating_count is None:
                                    rating = None

                                existing.product_rating_source = rating.source if rating else None
                                existing.product_rating_value = rating.rating_value if rating else None
                                existing.product_rating_count = rating.rating_count if rating else None
                                existing.product_rating_fetched_at = datetime.utcnow() if rating else None
                            except Exception:
                                pass

                    continue

                fi = FoundItem(
                    user_id=user.id,
                    keyword_id=kw.id if kw else None,
                    fingerprint=fingerprint,
                    auction_id=auction.auction_id,
                    auction_title=auction.title,
                    item_title=item.title,
                    item_url=item.item_url,
                    event_url=auction.event_url,
                    first_seen_at=now,
                    last_seen_at=now,
                )

                dt = parse_auction_local_dt(fi.auction_title, now_local=now_local)
                if dt is not None:
                    fi.is_elapsed = dt < now_local

                try:
                    if item.item_url:
                        fi.product_url = fetch_item_product_url(item.item_url, session=session)
                except Exception:
                    fi.product_url = None

                db.session.add(fi)
                new_for_user.append(fi)

        if not new_for_user:
            db.session.commit()
            continue

        lines: list[str] = []
        seen_line_keys: set[str] = set()

        lookups_remaining = 5

        for fi in new_for_user:
            preferred_url = fi.item_url or fi.event_url or ""
            url = _shorten(preferred_url)

            line_key = url.lower()
            if line_key in seen_line_keys:
                continue
            seen_line_keys.add(line_key)

            if url:
                lines.append(url)
            else:
                lines.append(fi.item_title.strip())

            if fi.product_url and lookups_remaining > 0:
                lookups_remaining -= 1
                try:
                    has_rating = fi.product_rating_value is not None or fi.product_rating_count is not None
                    if (not has_rating) or (not is_rating_fresh(fi.product_rating_fetched_at)):
                        rating = fetch_rating(fi.product_url, session=session)

                        if rating and rating.rating_value is None and rating.rating_count is None:
                            rating = None

                        fi.product_rating_source = rating.source if rating else None
                        fi.product_rating_value = rating.rating_value if rating else None
                        fi.product_rating_count = rating.rating_count if rating else None
                        fi.product_rating_fetched_at = datetime.utcnow() if rating else None

                    if fi.product_rating_source and fi.product_rating_value is not None:
                        count_txt = (
                            f" ({fi.product_rating_count:,})" if isinstance(fi.product_rating_count, int) else ""
                        )
                        lines.append(f"{fi.product_rating_source}: {fi.product_rating_value:.1f}★{count_txt}")
                except Exception:
                    pass

        allowed_user_ids: list[str] | None = None

        mention_user_id = (getattr(user, "discord_user_id", None) or "").strip()
        if mention_user_id:
            mention = f"<@{mention_user_id}>"
            allowed_user_ids = [mention_user_id]
        else:
            mention = ""

        header = "VistaWatch matches:"
        if mention:
            header = f"{mention} {header}"

        body = header + "\n" + "\n".join(lines[:12])

        for fi in new_for_user:
            fi.last_notified_at = datetime.utcnow()

        db.session.commit()

        thread_id = (getattr(user, "discord_thread_id", None) or "").strip()
        if thread_id and (os.environ.get("DISCORD_BOT_TOKEN") or "").strip():
            send_discord_channel_message(thread_id, body, allowed_user_ids=allowed_user_ids)
        else:
            send_discord_notification(body, allowed_user_ids=allowed_user_ids)

        stats["new_matches"] += len(new_for_user)
        stats["notifications_sent"] += 1

        if include_debug and keyword_hits is not None:
            stats["keyword_hits"] = keyword_hits
            stats["sample_titles"] = sample_titles
            stats["auction_details"] = auction_details

    return stats
