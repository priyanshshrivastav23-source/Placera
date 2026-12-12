from functools import wraps
import re
from flask import flash, g, redirect, session, url_for, abort
from database import get_db
from services.notification import get_unread_count


EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def is_valid_email(email: str) -> bool:
    return bool(email and EMAIL_REGEX.match(email.strip()))


def load_current_user() -> None:
    """Populate g.current_user, g.current_profile, and g.unread_notifications from session."""
    g.current_user = None
    g.current_profile = None
    g.unread_notifications = 0

    user_id = session.get("user_id")
    if not user_id:
        return

    db = get_db()
    user = db.execute(
        "SELECT user_id, email, role, is_active, created_at, last_login FROM Users WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if not user or not user["is_active"]:
        session.clear()
        return

    g.current_user = user
    g.unread_notifications = get_unread_count(db, user["user_id"])

    if user["role"] == "student":
        g.current_profile = db.execute(
            """
            SELECT s.*, d.code AS department_code, d.name AS department_name
            FROM Students s
            JOIN Departments d ON d.department_id = s.department_id
            WHERE s.user_id = ?
            """,
            (user["user_id"],),
        ).fetchone()
    elif user["role"] == "recruiter":
        g.current_profile = db.execute(
            """
            SELECT r.*, c.name AS company_name, c.approval_status AS company_approval_status,
                   c.industry AS company_industry, c.location AS company_location
            FROM Recruiters r
            JOIN Companies c ON c.company_id = r.company_id
            WHERE r.user_id = ?
            """,
            (user["user_id"],),
        ).fetchone()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("current_user") is None:
            flash("Please sign in to access this page.", "warning")
            return redirect(url_for("auth.login"))
        return view(*args, **kwargs)

    return wrapped


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = g.get("current_user")
            if user is None:
                flash("Please sign in to continue.", "warning")
                return redirect(url_for("auth.login"))
            if user["role"] not in roles:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def approved_recruiter_required(view):
    """Ensure recruiter and their company are both Approved before performing recruitment actions."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = g.get("current_user")
        if user is None:
            return redirect(url_for("auth.login"))
        if user["role"] != "recruiter":
            abort(403)
        profile = g.get("current_profile")
        if not profile:
            abort(403)
        if profile["approval_status"] != "Approved" or profile["company_approval_status"] != "Approved":
            flash(
                "Your recruiter account or company registration is awaiting placement administrator approval.",
                "warning",
            )
            return redirect(url_for("recruiter.dashboard"))
        return view(*args, **kwargs)

    return wrapped


def dashboard_url_for_role(role: str) -> str:
    if role == "student":
        return url_for("student.dashboard")
    if role == "recruiter":
        return url_for("recruiter.dashboard")
    if role == "admin":
        return url_for("admin.dashboard")
    return url_for("auth.login")
