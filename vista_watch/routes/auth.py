import os
import secrets
from urllib.parse import urlencode

import requests
from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user

from ..extensions import db
from ..models import User


bp = Blueprint("auth", __name__, url_prefix="/auth")


def _discord_redirect_uri() -> str:
    return os.environ.get("DISCORD_REDIRECT_URI") or url_for("auth.discord_callback", _external=True)


@bp.get("/login")
def login():
    return render_template("auth/login.html")


@bp.post("/login")
def login_post():
    email = (request.form.get("email") or "").strip().lower()
    password = request.form.get("password") or ""

    user = User.query.filter_by(email=email).first()
    if not user or not user.check_password(password):
        flash("Invalid email or password", "danger")
        return redirect(url_for("auth.login"))

    login_user(user)
    return redirect(url_for("dashboard.index"))


@bp.get("/register")
def register():
    return render_template("auth/register.html")


@bp.post("/register")
def register_post():
    email = (request.form.get("email") or "").strip().lower()
    password = request.form.get("password") or ""

    if not email or not password:
        flash("Email and password are required", "danger")
        return redirect(url_for("auth.register"))

    existing = User.query.filter_by(email=email).first()
    if existing:
        flash("Email is already registered", "danger")
        return redirect(url_for("auth.register"))

    user = User(email=email)
    user.set_password(password)

    db.session.add(user)
    db.session.commit()

    login_user(user)
    return redirect(url_for("dashboard.index"))


@bp.post("/logout")
def logout():
    logout_user()
    return redirect(url_for("auth.login"))


@bp.get("/discord/connect")
@login_required
def discord_connect():
    client_id = os.environ.get("DISCORD_CLIENT_ID")
    if not client_id:
        flash("Discord OAuth is not configured (missing DISCORD_CLIENT_ID)", "danger")
        return redirect(url_for("dashboard.index"))

    state = secrets.token_urlsafe(24)
    session["discord_oauth_state"] = state

    params = {
        "client_id": client_id,
        "redirect_uri": _discord_redirect_uri(),
        "response_type": "code",
        "scope": "identify",
        "state": state,
        "prompt": "consent",
    }
    return redirect("https://discord.com/api/oauth2/authorize?" + urlencode(params))


@bp.get("/discord/callback")
@login_required
def discord_callback():
    code = request.args.get("code")
    state = request.args.get("state")
    expected_state = session.pop("discord_oauth_state", None)

    if not code:
        flash("Discord connection failed (missing code)", "danger")
        return redirect(url_for("dashboard.index"))

    if not state or not expected_state or state != expected_state:
        flash("Discord connection failed (invalid state)", "danger")
        return redirect(url_for("dashboard.index"))

    client_id = os.environ.get("DISCORD_CLIENT_ID")
    client_secret = os.environ.get("DISCORD_CLIENT_SECRET")
    if not client_id or not client_secret:
        flash("Discord OAuth is not configured (missing client secret)", "danger")
        return redirect(url_for("dashboard.index"))

    redirect_uri = _discord_redirect_uri()

    token_resp = requests.post(
        "https://discord.com/api/oauth2/token",
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=20,
    )

    if not token_resp.ok:
        flash("Discord connection failed while exchanging token", "danger")
        return redirect(url_for("dashboard.index"))

    token_json = token_resp.json()
    access_token = token_json.get("access_token")
    if not access_token:
        flash("Discord connection failed (missing access token)", "danger")
        return redirect(url_for("dashboard.index"))

    user_resp = requests.get(
        "https://discord.com/api/users/@me",
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=20,
    )

    if not user_resp.ok:
        flash("Discord connection failed while loading user profile", "danger")
        return redirect(url_for("dashboard.index"))

    discord_user = user_resp.json()
    discord_user_id = discord_user.get("id")
    display_name = discord_user.get("global_name") or discord_user.get("username")

    if not discord_user_id:
        flash("Discord connection failed (missing user id)", "danger")
        return redirect(url_for("dashboard.index"))

    current_user.discord_user_id = str(discord_user_id)
    current_user.discord_username = display_name
    db.session.commit()

    flash("Discord connected", "success")
    return redirect(url_for("dashboard.index"))


@bp.post("/discord/disconnect")
@login_required
def discord_disconnect():
    current_user.discord_user_id = None
    current_user.discord_username = None
    db.session.commit()
    flash("Discord disconnected", "success")
    return redirect(url_for("dashboard.index"))
