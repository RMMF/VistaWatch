import os

from flask import Flask
from sqlalchemy import text

from .extensions import db, login_manager
from .models import User


def _ensure_user_columns():
    try:
        if db.engine.name != "sqlite":
            return
        cols = [row[1] for row in db.session.execute(text("PRAGMA table_info(users)")).fetchall()]
        if "discord_webhook_url" not in cols:
            db.session.execute(text("ALTER TABLE users ADD COLUMN discord_webhook_url VARCHAR(1024)"))
            db.session.commit()
        if "discord_username" not in cols:
            db.session.execute(text("ALTER TABLE users ADD COLUMN discord_username VARCHAR(64)"))
            db.session.commit()
        if "discord_user_id" not in cols:
            db.session.execute(text("ALTER TABLE users ADD COLUMN discord_user_id VARCHAR(32)"))
            db.session.commit()
        if "discord_thread_id" not in cols:
            db.session.execute(text("ALTER TABLE users ADD COLUMN discord_thread_id VARCHAR(32)"))
            db.session.commit()
        if "discord_thread_private" not in cols:
            db.session.execute(text("ALTER TABLE users ADD COLUMN discord_thread_private BOOLEAN"))
            db.session.commit()
    except Exception:
        db.session.rollback()


def _ensure_found_item_columns():
    try:
        if db.engine.name != "sqlite":
            return
        cols = [row[1] for row in db.session.execute(text("PRAGMA table_info(found_items)")).fetchall()]
        if "product_url" not in cols:
            db.session.execute(text("ALTER TABLE found_items ADD COLUMN product_url VARCHAR(1024)"))
            db.session.commit()
        if "product_rating_source" not in cols:
            db.session.execute(text("ALTER TABLE found_items ADD COLUMN product_rating_source VARCHAR(64)"))
            db.session.commit()
        if "product_rating_value" not in cols:
            db.session.execute(text("ALTER TABLE found_items ADD COLUMN product_rating_value FLOAT"))
            db.session.commit()
        if "product_rating_count" not in cols:
            db.session.execute(text("ALTER TABLE found_items ADD COLUMN product_rating_count INTEGER"))
            db.session.commit()
        if "product_rating_fetched_at" not in cols:
            db.session.execute(text("ALTER TABLE found_items ADD COLUMN product_rating_fetched_at DATETIME"))
            db.session.commit()
        if "is_elapsed" not in cols:
            db.session.execute(text("ALTER TABLE found_items ADD COLUMN is_elapsed BOOLEAN NOT NULL DEFAULT 0"))
            db.session.commit()
    except Exception:
        db.session.rollback()


def create_app():
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except Exception:
        pass

    app = Flask(__name__, template_folder="templates", static_folder="static")

    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev")
    app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get("DATABASE_URL", "sqlite:///vistawatch.db")
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    db.init_app(app)
    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id: str):
        return db.session.get(User, int(user_id))

    with app.app_context():
        db.create_all()
        _ensure_user_columns()
        _ensure_found_item_columns()

    from .routes.auth import bp as auth_bp
    from .routes.dashboard import bp as dashboard_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)

    return app
