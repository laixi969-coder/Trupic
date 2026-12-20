"""Read-only reporting process. Operational sessions are verified by the core."""

import json
import os
import sqlite3
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from flask import Flask, jsonify, request

from .analytics import PAGES, report
from .response_headers import apply_security_headers


def report_connection(database):
    connection = sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA temp_store=MEMORY")
    connection.execute("BEGIN")
    return connection


def core_superuser(cookie):
    core = HTTPConnection("127.0.0.1", int(os.getenv("TRUPIC_STAFF_PORT", 7346)), timeout=3)
    with closing(core):
        core.request("GET", "/api/admin/session", headers={"Cookie": "trupic_staff=" + cookie})
        response = core.getresponse()
        if response.status != 200:
            raise ConnectionError("登录服务响应异常")
        return json.load(response).get("superuser") is True


def create_app(database=None, authorize=core_superuser):
    app = Flask(__name__, static_folder=None)
    data = Path(os.getenv("TRUPIC_DATA", Path(__file__).resolve().parents[1] / ".trupic"))
    database = database or data / "studio.sqlite3"

    manifest = Path(__file__).resolve().parents[1] / "VERSION"
    version = manifest.read_text().strip() if manifest.is_file() else "dev"

    @app.after_request
    def private(response):
        is_https = request.is_secure or os.getenv("TRUPIC_COOKIE_SECURE") == "1"
        return apply_security_headers(response, is_api=True, https=is_https)

    @app.get("/health")
    def health():
        with closing(report_connection(database)) as c:
            c.execute("SELECT stamp FROM analytics_start").fetchone()
        return jsonify(ok=True, version=version)

    @app.get("/api/admin/analytics/<page>")
    def read(page):
        if page not in PAGES:
            return jsonify(error="报表不存在。"), 404
        cookie = request.cookies.get("trupic_staff", "")
        try:
            authorized = bool(cookie) and authorize(cookie)
        except (OSError, HTTPException, ValueError):
            return jsonify(error="登录验证服务暂不可用，请稍后刷新。"), 503
        if not authorized:
            return jsonify(error="请使用超级管理员账号登录运营后台。"), 403
        try:
            with closing(report_connection(database)) as c:
                return jsonify(report(c, page, request.args))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400

    @app.errorhandler(sqlite3.Error)
    def unavailable(exc):
        app.logger.exception("Report database unavailable")
        return jsonify(error="报表数据暂不可用，请稍后刷新。"), 503

    return app


if __name__ == "__main__":
    from waitress import serve

    serve(create_app(), host="127.0.0.1", port=int(os.getenv("TRUPIC_REPORT_PORT", 7344)), threads=4)
