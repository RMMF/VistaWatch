import hashlib
from datetime import datetime

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


class User(db.Model, UserMixin):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    phone_number = db.Column(db.String(64), nullable=True)
    discord_webhook_url = db.Column(db.String(1024), nullable=True)
    discord_username = db.Column(db.String(64), nullable=True)
    discord_user_id = db.Column(db.String(32), nullable=True)
    discord_thread_id = db.Column(db.String(32), nullable=True)
    discord_thread_private = db.Column(db.Boolean, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    keywords = db.relationship("Keyword", back_populates="user", cascade="all, delete-orphan")
    found_items = db.relationship("FoundItem", back_populates="user", cascade="all, delete-orphan")

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


class Keyword(db.Model):
    __tablename__ = "keywords"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    phrase = db.Column(db.String(120), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    user = db.relationship("User", back_populates="keywords")

    __table_args__ = (db.UniqueConstraint("user_id", "phrase", name="uq_keywords_user_phrase"),)


class FoundItem(db.Model):
    __tablename__ = "found_items"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    keyword_id = db.Column(db.Integer, db.ForeignKey("keywords.id"), nullable=True, index=True)

    fingerprint = db.Column(db.String(64), nullable=False)

    auction_id = db.Column(db.String(32), nullable=True)
    auction_title = db.Column(db.String(255), nullable=True)
    item_title = db.Column(db.String(255), nullable=False)
    item_url = db.Column(db.String(1024), nullable=True)
    product_url = db.Column(db.String(1024), nullable=True)
    product_rating_source = db.Column(db.String(64), nullable=True)
    product_rating_value = db.Column(db.Float, nullable=True)
    product_rating_count = db.Column(db.Integer, nullable=True)
    product_rating_fetched_at = db.Column(db.DateTime, nullable=True)
    event_url = db.Column(db.String(1024), nullable=True)

    is_elapsed = db.Column(db.Boolean, nullable=False, default=False)

    first_seen_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    last_seen_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    last_notified_at = db.Column(db.DateTime, nullable=True)

    user = db.relationship("User", back_populates="found_items")

    __table_args__ = (db.UniqueConstraint("user_id", "fingerprint", name="uq_found_items_user_fingerprint"),)

    @staticmethod
    def compute_fingerprint(item_title: str, item_url: str | None, auction_id: str | None) -> str:
        base = (item_url or "") + "|" + (auction_id or "") + "|" + item_title
        return hashlib.sha256(base.strip().lower().encode("utf-8")).hexdigest()
