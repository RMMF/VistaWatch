import asyncio
import os

import discord
from discord import app_commands
from dotenv import load_dotenv

from vista_watch import create_app
from vista_watch.extensions import db
from vista_watch.models import FoundItem, Keyword, User
from vista_watch.jobs import run_poll_once
from vista_watch.notifier import purge_discord_channel_messages, send_discord_channel_message
from vista_watch.scraper import fetch_auction_items, fetch_upcoming_auctions, match_keywords


load_dotenv()


_flask_app = create_app()


def _get_vw_user(discord_user_id: str) -> User | None:
    with _flask_app.app_context():
        return User.query.filter_by(discord_user_id=str(discord_user_id)).first()


def _ensure_destination_channel_id(user: User) -> str | None:
    channel_id = (getattr(user, "discord_thread_id", None) or "").strip()
    if not channel_id:
        return None
    return channel_id


def _render_matches(items: list[object], *, max_lines: int = 12) -> str:
    lines: list[str] = []
    for it in items[:max_lines]:
        title = getattr(it, "title", "").strip()
        url = getattr(it, "item_url", "") or ""
        if url:
            lines.append(f"{title} {url}")
        else:
            lines.append(title)
    if len(items) > max_lines:
        lines.append(f"…and {len(items) - max_lines} more")
    return "\n".join([l for l in lines if l])


async def _run_search(keyword: str) -> tuple[list[object], dict[str, int]]:
    def _work() -> tuple[list[object], dict[str, int]]:
        import requests

        s = requests.Session()
        s.headers.update(
            {
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            }
        )
        auctions = fetch_upcoming_auctions(session=s)
        phrase = keyword.strip()
        matches: list[object] = []
        auctions_scanned = 0
        items_scanned = 0
        for a in auctions:
            auctions_scanned += 1
            try:
                items = fetch_auction_items(a.event_url, session=s)
            except Exception:
                continue
            items_scanned += len(items)
            for it in items:
                if match_keywords(it.title, [phrase]):
                    matches.append(it)

        return matches, {"auctions": auctions_scanned, "items": items_scanned}

    return await asyncio.to_thread(_work)


intents = discord.Intents.default()
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)


guild_id_env = (os.environ.get("DISCORD_GUILD_ID") or "").strip()
_guild_obj = discord.Object(id=int(guild_id_env)) if guild_id_env.isdigit() else None


@tree.command(name="help", description="Show VistaWatch bot commands")
async def help_cmd(interaction: discord.Interaction):
    text = (
        "VistaWatch commands:\n"
        "/scan - run a full scan for your saved keywords\n"
        "/search keyword:<text> save:<true|false> - quick search upcoming auctions; optionally save keyword\n"
        "/keyword add phrase:<text> - add a keyword to your profile (supports multi-term with |)\n"
        "/clearmatches full:<true|false> - clear saved matches; optionally clear your channel too\n"
    )
    await interaction.response.send_message(text, ephemeral=True)


@tree.command(name="scan", description="Run a full scan now")
async def scan_cmd(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)

    vw_user = _get_vw_user(str(interaction.user.id))
    if not vw_user:
        await interaction.followup.send("Connect Discord in VistaWatch first.", ephemeral=True)
        return

    def _work() -> dict[str, int]:
        with _flask_app.app_context():
            return run_poll_once(user_id=vw_user.id)

    stats = await asyncio.to_thread(_work)

    msg = (
        f"Scan complete. New matches: {stats.get('new_matches', 0)}. "
        f"Auctions: {stats.get('auctions', 0)}. Items parsed: {stats.get('items_parsed', 0)}. "
        f"Auction fetch errors: {stats.get('auction_fetch_errors', 0)}"
    )

    channel_id = _ensure_destination_channel_id(vw_user)
    if channel_id and (os.environ.get("DISCORD_BOT_TOKEN") or "").strip():
        try:
            send_discord_channel_message(channel_id, msg, allowed_user_ids=[str(interaction.user.id)])
        except Exception:
            pass

    await interaction.followup.send(msg, ephemeral=True)


@tree.command(name="search", description="Quick search upcoming auctions")
@app_commands.describe(keyword="Search term (supports multi-term with |)", save="Save keyword to your profile")
async def search_cmd(interaction: discord.Interaction, keyword: str, save: bool = False):
    await interaction.response.defer(ephemeral=True, thinking=True)

    kw = (keyword or "").strip()
    if not kw:
        await interaction.followup.send("Keyword cannot be empty.", ephemeral=True)
        return

    vw_user = _get_vw_user(str(interaction.user.id))
    if not vw_user:
        await interaction.followup.send("Connect Discord in VistaWatch first.", ephemeral=True)
        return

    if save:
        def _save() -> str:
            with _flask_app.app_context():
                existing = Keyword.query.filter_by(user_id=vw_user.id, phrase=kw).first()
                if existing:
                    return "Already saved."
                k = Keyword(user_id=vw_user.id, phrase=kw)
                db.session.add(k)
                db.session.commit()
                return "Saved."

        save_msg = await asyncio.to_thread(_save)
    else:
        save_msg = "Not saved."

    matches, stats = await _run_search(kw)

    if not matches:
        await interaction.followup.send(
            f"No matches found. ({stats.get('auctions', 0)} auctions scanned, {stats.get('items', 0)} items)",
            ephemeral=True,
        )
        return

    body = _render_matches(matches)

    channel_id = _ensure_destination_channel_id(vw_user)
    if channel_id and (os.environ.get("DISCORD_BOT_TOKEN") or "").strip():
        try:
            send_discord_channel_message(
                channel_id,
                f"Quick search matches for: {kw}\n\n{body}",
                allowed_user_ids=[str(interaction.user.id)],
            )
        except Exception:
            pass

    await interaction.followup.send(
        f"Found {len(matches)} matches. ({stats.get('auctions', 0)} auctions scanned, {stats.get('items', 0)} items) {save_msg}\n\n{body}",
        ephemeral=True,
    )


keyword_group = app_commands.Group(name="keyword", description="Manage saved keywords")

tree.add_command(keyword_group)


@keyword_group.command(name="add", description="Add a keyword to your profile")
@app_commands.describe(phrase="Supports multi-term with |, e.g. Queen | Mattress | Topper")
async def keyword_add_cmd(interaction: discord.Interaction, phrase: str):
    await interaction.response.defer(ephemeral=True, thinking=True)

    p = (phrase or "").strip()
    if not p:
        await interaction.followup.send("Keyword cannot be empty.", ephemeral=True)
        return

    vw_user = _get_vw_user(str(interaction.user.id))
    if not vw_user:
        await interaction.followup.send("Connect Discord in VistaWatch first.", ephemeral=True)
        return

    def _save() -> str:
        with _flask_app.app_context():
            existing = Keyword.query.filter_by(user_id=vw_user.id, phrase=p).first()
            if existing:
                return "Keyword already exists."
            k = Keyword(user_id=vw_user.id, phrase=p)
            db.session.add(k)
            db.session.commit()
            return "Keyword added."

    msg = await asyncio.to_thread(_save)
    await interaction.followup.send(msg, ephemeral=True)


@tree.command(name="clearmatches", description="Clear stored matches", guild=_guild_obj)
@app_commands.describe(full="If true, also clears recent messages in your VistaWatch channel")
async def clearmatches_cmd(interaction: discord.Interaction, full: bool = False):
    await interaction.response.defer(ephemeral=True, thinking=True)

    vw_user = _get_vw_user(str(interaction.user.id))
    if not vw_user:
        await interaction.followup.send("Connect Discord in VistaWatch first.", ephemeral=True)
        return

    def _clear() -> int:
        with _flask_app.app_context():
            deleted = FoundItem.query.filter_by(user_id=vw_user.id).delete(synchronize_session=False)
            db.session.commit()
            return int(deleted)

    deleted = await asyncio.to_thread(_clear)

    cleared_msgs = 0
    if full:
        channel_id = _ensure_destination_channel_id(vw_user)
        if channel_id and (os.environ.get("DISCORD_BOT_TOKEN") or "").strip():
            try:
                cleared_msgs = purge_discord_channel_messages(channel_id, limit=100)
            except Exception:
                cleared_msgs = 0

    if full:
        await interaction.followup.send(f"Cleared {deleted} matches. Cleared {cleared_msgs} channel messages.", ephemeral=True)
    else:
        await interaction.followup.send(f"Cleared {deleted} matches.", ephemeral=True)


@client.event
async def on_ready():
    if _guild_obj is not None:
        tree.copy_global_to(guild=_guild_obj)
        await tree.sync(guild=_guild_obj)
    else:
        await tree.sync()


def main():
    token = (os.environ.get("DISCORD_BOT_TOKEN") or "").strip()
    if not token:
        raise RuntimeError("Missing DISCORD_BOT_TOKEN")
    client.run(token)


if __name__ == "__main__":
    main()
