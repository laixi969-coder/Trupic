"""Keep public listeners and signed browser sessions scoped to one audience."""

from flask import request
from flask.sessions import SecureCookieSessionInterface
from werkzeug.wrappers import Response


def staff_path(path):
    return path == "/api/admin" or path.startswith("/api/admin/")


def restricted_surface(app, *, staff):
    def serve(environ, start_response):
        path = environ["PATH_INFO"]
        if "//" in path or (path != "/api/health" and staff_path(path) != staff):
            return Response(status=404)(environ, start_response)
        return app(environ, start_response)
    return serve


class StaffSessions(SecureCookieSessionInterface):
    salt = "trupic-operations-session-v1"

    def get_cookie_name(self, app):
        return "trupic_staff"

    def get_cookie_path(self, app):
        return "/api/admin"


class SurfaceSessions(SecureCookieSessionInterface):
    staff = StaffSessions()

    def open_session(self, app, req):
        if staff_path(req.path):
            return self.staff.open_session(app, req)
        return super().open_session(app, req)

    def save_session(self, app, session, response):
        if staff_path(request.path):
            return self.staff.save_session(app, session, response)
        return super().save_session(app, session, response)
