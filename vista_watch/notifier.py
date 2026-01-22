import os

import requests


DEFAULT_DISCORD_WEBHOOK_URL = "https://discord.com/api/webhooks/1459366669553106954/4JHMaKSrqJf-r1YFNc9unrgVMXqTi3L0pi3k-OoQH7qvR3f4eN_B9t-YmDdFgytkPu-8"


def _discord_bot_headers() -> dict[str, str]:
    token = os.environ.get("DISCORD_BOT_TOKEN")
    if not token:
        raise RuntimeError("Missing DISCORD_BOT_TOKEN")
    return {"Authorization": f"Bot {token}"}


def send_discord_channel_message(channel_id: str, body: str, *, allowed_user_ids: list[str] | None = None) -> None:
    if not channel_id:
        raise RuntimeError("Missing Discord channel id")

    payload: dict[str, object] = {"content": body}
    if allowed_user_ids:
        payload["allowed_mentions"] = {"users": allowed_user_ids}

    resp = requests.post(
        f"https://discord.com/api/v10/channels/{channel_id}/messages",
        headers=_discord_bot_headers(),
        json=payload,
        timeout=20,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Discord bot message failed: {resp.status_code} {resp.text[:200]}")


def create_discord_text_channel(
    guild_id: str,
    name: str,
    *,
    category_id: str | None = None,
) -> str:
    if not guild_id:
        raise RuntimeError("Missing DISCORD_GUILD_ID")

    name = (name or "vistawatch").strip()[:90]

    payload: dict[str, object] = {
        "name": name,
        "type": 0,
    }
    if category_id:
        payload["parent_id"] = category_id

    resp = requests.post(
        f"https://discord.com/api/v10/guilds/{guild_id}/channels",
        headers=_discord_bot_headers(),
        json=payload,
        timeout=20,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Discord create channel failed: {resp.status_code} {resp.text[:200]}")

    data = resp.json()
    channel_id = str(data.get("id") or "")
    if not channel_id:
        raise RuntimeError("Discord create channel failed (missing channel id)")
    return channel_id


def make_discord_channel_private(channel_id: str, *, guild_id: str, user_id: str, admin_user_id: str | None = None) -> None:
    if not channel_id:
        raise RuntimeError("Missing channel id")
    if not guild_id:
        raise RuntimeError("Missing DISCORD_GUILD_ID")
    if not user_id:
        raise RuntimeError("Missing Discord user id")

    everyone_role_id = str(guild_id)

    view = 1 << 10
    send = 1 << 11
    history = 1 << 16
    allow_basic = view | send | history

    overwrites: list[dict[str, str | int]] = [
        {"id": everyone_role_id, "type": 0, "allow": "0", "deny": str(view)},
        {"id": str(user_id), "type": 1, "allow": str(allow_basic), "deny": "0"},
    ]
    if admin_user_id:
        overwrites.append({"id": str(admin_user_id), "type": 1, "allow": str(allow_basic), "deny": "0"})

    resp = requests.patch(
        f"https://discord.com/api/v10/channels/{channel_id}",
        headers=_discord_bot_headers(),
        json={"permission_overwrites": overwrites},
        timeout=20,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Discord make channel private failed: {resp.status_code} {resp.text[:200]}")


def purge_discord_channel_messages(channel_id: str, *, limit: int = 100) -> int:
    if not channel_id:
        raise RuntimeError("Missing channel id")

    limit = max(1, min(int(limit), 100))

    resp = requests.get(
        f"https://discord.com/api/v10/channels/{channel_id}/messages",
        headers=_discord_bot_headers(),
        params={"limit": limit},
        timeout=20,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Discord list messages failed: {resp.status_code} {resp.text[:200]}")

    messages = resp.json() or []
    ids = [str(m.get("id")) for m in messages if m.get("id") and not m.get("pinned")]
    if not ids:
        return 0

    deleted = 0

    bulk = requests.post(
        f"https://discord.com/api/v10/channels/{channel_id}/messages/bulk-delete",
        headers=_discord_bot_headers(),
        json={"messages": ids},
        timeout=20,
    )
    if bulk.status_code in {200, 204}:
        return len(ids)

    for mid in ids:
        d = requests.delete(
            f"https://discord.com/api/v10/channels/{channel_id}/messages/{mid}",
            headers=_discord_bot_headers(),
            timeout=20,
        )
        if d.status_code in {200, 204}:
            deleted += 1

    return deleted


def send_discord_webhook(webhook_url: str, body: str) -> None:
    if not webhook_url:
        raise RuntimeError("Missing Discord webhook URL")

    resp = requests.post(webhook_url, json={"content": body}, timeout=15)
    if resp.status_code >= 400:
        raise RuntimeError(f"Discord webhook failed: {resp.status_code} {resp.text[:200]}")


def send_discord_notification(body: str, *, allowed_user_ids: list[str] | None = None) -> None:
    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL") or DEFAULT_DISCORD_WEBHOOK_URL

    payload: dict[str, object] = {"content": body}
    if allowed_user_ids:
        payload["allowed_mentions"] = {"users": allowed_user_ids}

    resp = requests.post(webhook_url, json=payload, timeout=15)
    if resp.status_code >= 400:
        raise RuntimeError(f"Discord webhook failed: {resp.status_code} {resp.text[:200]}")
