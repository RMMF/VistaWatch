import os

from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..jobs import run_poll_once
from ..models import FoundItem, Keyword
from ..notifier import create_discord_text_channel, make_discord_channel_private, send_discord_channel_message


bp = Blueprint("dashboard", __name__)


@bp.get("/")
@login_required
def index():
    keywords = Keyword.query.filter_by(user_id=current_user.id).order_by(Keyword.created_at.desc()).all()
    active_items = (
        FoundItem.query.filter_by(user_id=current_user.id, is_elapsed=False)
        .order_by(FoundItem.first_seen_at.desc())
        .limit(25)
        .all()
    )
    elapsed_items = (
        FoundItem.query.filter_by(user_id=current_user.id, is_elapsed=True)
        .order_by(FoundItem.first_seen_at.desc())
        .limit(25)
        .all()
    )
    return render_template(
        "dashboard/index.html",
        keywords=keywords,
        active_items=active_items,
        elapsed_items=elapsed_items,
    )


@bp.post("/keywords/add")
@login_required
def add_keyword():
    phrase = (request.form.get("phrase") or "").strip()
    if not phrase:
        flash("Keyword cannot be empty", "danger")
        return redirect(url_for("dashboard.index"))

    existing = Keyword.query.filter_by(user_id=current_user.id, phrase=phrase).first()
    if existing:
        flash("Keyword already exists", "warning")
        return redirect(url_for("dashboard.index"))

    kw = Keyword(user_id=current_user.id, phrase=phrase)
    db.session.add(kw)
    db.session.commit()

    flash("Keyword added", "success")
    return redirect(url_for("dashboard.index"))


@bp.post("/keywords/<int:keyword_id>/delete")
@login_required
def delete_keyword(keyword_id: int):
    kw = Keyword.query.filter_by(id=keyword_id, user_id=current_user.id).first()
    if not kw:
        flash("Keyword not found", "danger")
        return redirect(url_for("dashboard.index"))

    db.session.delete(kw)
    db.session.commit()

    flash("Keyword deleted", "success")
    return redirect(url_for("dashboard.index"))


@bp.post("/settings/phone")
@login_required
def set_phone():
    return redirect(url_for("dashboard.index"))


@bp.post("/settings/discord")
@login_required
def set_discord_webhook():
    return redirect(url_for("dashboard.index"))


@bp.post("/settings/discord-username")
@login_required
def set_discord_username():
    username = (request.form.get("discord_username") or "").strip()
    user_id = (request.form.get("discord_user_id") or "").strip()

    if not username and not user_id:
        current_user.discord_username = None
        current_user.discord_user_id = None
        db.session.commit()
        flash("Discord settings cleared", "success")
        return redirect(url_for("dashboard.index"))

    if user_id:
        if not user_id.isdigit():
            flash("Discord User ID must be numeric", "danger")
            return redirect(url_for("dashboard.index"))

    current_user.discord_username = username or None
    current_user.discord_user_id = user_id or None
    db.session.commit()
    flash("Discord settings saved", "success")
    return redirect(url_for("dashboard.index"))


@bp.post("/scan-now")
@login_required
def scan_now():
    try:
        stats = run_poll_once(user_id=current_user.id)
        if request.accept_mimetypes.best == "application/json":
            return jsonify({"ok": True, "stats": stats})

        flash(
            f"Scan complete. New matches: {stats.get('new_matches', 0)}. Auctions: {stats.get('auctions', 0)}. Items parsed: {stats.get('items_parsed', 0)}",
            "success",
        )
        return redirect(url_for("dashboard.index"))
    except Exception as e:
        if request.accept_mimetypes.best == "application/json":
            return jsonify({"ok": False, "error": str(e)}), 500

        flash(f"Scan failed: {e}", "danger")
        return redirect(url_for("dashboard.index"))


@bp.post("/matches/clear")
@login_required
def clear_matches():
    deleted = FoundItem.query.filter_by(user_id=current_user.id).delete(synchronize_session=False)
    db.session.commit()
    flash(f"Cleared {deleted} matches", "success")
    return redirect(url_for("dashboard.index"))


@bp.post("/matches/clear-active")
@login_required
def clear_matches_active():
    deleted = (
        FoundItem.query.filter_by(user_id=current_user.id, is_elapsed=False)
        .delete(synchronize_session=False)
    )
    db.session.commit()
    flash(f"Cleared {deleted} active matches", "success")
    return redirect(url_for("dashboard.index"))


@bp.post("/matches/clear-elapsed")
@login_required
def clear_matches_elapsed():
    deleted = (
        FoundItem.query.filter_by(user_id=current_user.id, is_elapsed=True)
        .delete(synchronize_session=False)
    )
    db.session.commit()
    flash(f"Cleared {deleted} elapsed matches", "success")
    return redirect(url_for("dashboard.index"))


@bp.post("/matches/<int:item_id>/delete")
@login_required
def delete_match(item_id: int):
    fi = FoundItem.query.filter_by(id=item_id, user_id=current_user.id).first()
    if not fi:
        flash("Match not found", "danger")
        return redirect(url_for("dashboard.index"))

    db.session.delete(fi)
    db.session.commit()
    flash("Match deleted", "success")
    return redirect(url_for("dashboard.index"))


@bp.post("/discord/thread/create")
@login_required
def create_thread():
    if not current_user.discord_user_id:
        flash("Connect Discord first", "danger")
        return redirect(url_for("dashboard.index"))

    guild_id = (os.environ.get("DISCORD_GUILD_ID") or "").strip()
    if not guild_id:
        flash("Discord channel creation is not configured (missing DISCORD_GUILD_ID)", "danger")
        return redirect(url_for("dashboard.index"))

    try:
        category_id = (os.environ.get("DISCORD_CHANNEL_CATEGORY_ID") or "").strip() or None
        raw = current_user.discord_username or current_user.email or str(current_user.id)
        slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in raw).strip("-")
        while "--" in slug:
            slug = slug.replace("--", "-")
        slug = (slug or str(current_user.id))[:32]
        name = f"vw-{slug}"[:90]

        channel_id = create_discord_text_channel(guild_id, name, category_id=category_id)
        current_user.discord_thread_id = channel_id
        current_user.discord_thread_private = False
        db.session.commit()

        send_discord_channel_message(channel_id, "VistaWatch channel created. You'll receive matches here.")
        flash("Your channel has been created", "success")
    except Exception as e:
        flash(str(e), "danger")

    return redirect(url_for("dashboard.index"))


@bp.post("/discord/thread/make-private")
@login_required
def make_thread_private():
    if not current_user.discord_user_id:
        flash("Connect Discord first", "danger")
        return redirect(url_for("dashboard.index"))

    channel_id = (current_user.discord_thread_id or "").strip()
    if not channel_id:
        flash("Create your channel first", "danger")
        return redirect(url_for("dashboard.index"))

    guild_id = (os.environ.get("DISCORD_GUILD_ID") or "").strip()
    if not guild_id:
        flash("Discord channel creation is not configured (missing DISCORD_GUILD_ID)", "danger")
        return redirect(url_for("dashboard.index"))

    try:
        admin_user_id = (os.environ.get("DISCORD_ADMIN_USER_ID") or "").strip()
        make_discord_channel_private(
            channel_id,
            guild_id=guild_id,
            user_id=str(current_user.discord_user_id),
            admin_user_id=admin_user_id or None,
        )
        current_user.discord_thread_private = True
        db.session.commit()

        send_discord_channel_message(channel_id, "VistaWatch channel is now private. You'll receive matches here.")
        flash("Made your channel private", "success")
    except Exception as e:
        flash(str(e), "danger")

    return redirect(url_for("dashboard.index"))
