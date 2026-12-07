"""Flask app factory for the COD pipeline system."""
from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, send_from_directory

from .config import BACKEND_DIR, Config
from .extensions import db, migrate


def create_app(config: dict | None = None) -> Flask:
    load_dotenv(BACKEND_DIR / ".env")
    app = Flask(__name__, static_folder=None)
    app.config.from_object(Config())
    if config:
        app.config.update(config)
    if app.config["SQLALCHEMY_DATABASE_URI"].startswith("mssql"):
        app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {**app.config["SQLALCHEMY_ENGINE_OPTIONS"],
                                                   "fast_executemany": True}

    db.init_app(app)
    migrate.init_app(app, db, directory=str(BACKEND_DIR / "migrations"))

    from .common.errors import register_error_handlers
    from .orm.audit import register_audit
    from .modules import register_modules
    from .modules.runs.cli import cod_cli

    register_audit()
    register_error_handlers(app)
    register_modules(app)
    app.cli.add_command(cod_cli)

    @app.get("/api/health")
    def health():
        return jsonify({"ok": True})

    _serve_spa(app)
    return app


def _serve_spa(app: Flask) -> None:
    """Serve the built frontend (app/frontend/dist) when present; dev uses the Vite server instead."""
    dist = Path(app.config["FRONTEND_DIR"])

    @app.get("/", defaults={"path": ""})
    @app.get("/<path:path>")
    def spa(path: str):
        if path.startswith("api/"):
            return jsonify({"error": "not found"}), 404
        if not (dist / "index.html").exists():
            return "Frontend not built. Run the Vite dev server (app/frontend: npm run dev).", 404
        if path and (dist / path).is_file():
            return send_from_directory(dist, path)
        return send_from_directory(dist, "index.html")
