import os
import click
from flask import Flask, g, redirect, render_template
from flask_wtf.csrf import CSRFError, CSRFProtect

from config import Config
from database import close_db, create_admin_user, get_db, init_db, seed_demo_data
from routes.admin import admin_bp
from routes.auth import auth_bp
from routes.recruiter import recruiter_bp
from routes.student import student_bp
from services.auth_utils import dashboard_url_for_role, load_current_user

csrf = CSRFProtect()


def create_app(config_class=Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_class)

    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    csrf.init_app(app)

    app.teardown_appcontext(close_db)
    app.before_request(load_current_user)

    app.register_blueprint(auth_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(recruiter_bp)
    app.register_blueprint(admin_bp)

    @app.context_processor
    def inject_globals():
        college_name = "Campus Placement Portal"
        academic_cycle = "2026-2027"
        try:
            db = get_db()
            rows = db.execute(
                "SELECT setting_key, setting_value FROM System_Settings WHERE setting_key IN ('college_name', 'academic_cycle')"
            ).fetchall()
            for r in rows:
                if r["setting_key"] == "college_name":
                    college_name = r["setting_value"]
                elif r["setting_key"] == "academic_cycle":
                    academic_cycle = r["setting_value"]
        except Exception:
            pass
        return {
            "current_user": g.get("current_user"),
            "current_profile": g.get("current_profile"),
            "unread_notifications": g.get("unread_notifications", 0),
            "college_name": college_name,
            "academic_cycle": academic_cycle,
        }

    @app.template_filter("format_comp")
    def format_comp(amount, currency="INR", period="Per Annum"):
        if amount is None:
            return "—"
        val = float(amount)
        if currency == "INR" and period == "Per Annum" and val >= 100000:
            lpa = val / 100000.0
            return f"₹{lpa:.2f} LPA"
        symbol = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£"}.get(currency, f"{currency} ")
        return f"{symbol}{val:,.0f} / {period}"

    @app.template_filter("initials")
    def initials(name: str):
        if not name:
            return "PL"
        parts = [p for p in str(name).strip().split() if p]
        if len(parts) == 1:
            return parts[0][:2].upper()
        return (parts[0][0] + parts[-1][0]).upper()

    @app.template_filter("status_badge")
    def status_badge(status: str):
        mapping = {
            "Applied": "badge-soft-slate",
            "Under Review": "badge-soft-blue",
            "Shortlisted": "badge-soft-indigo",
            "Assessment": "badge-soft-amber",
            "Interview": "badge-soft-purple",
            "Selected": "badge-soft-emerald",
            "Accepted": "badge-soft-emerald",
            "Cleared": "badge-soft-emerald",
            "Approved": "badge-soft-emerald",
            "Open": "badge-soft-emerald",
            "Placed": "badge-soft-emerald",
            "Offered": "badge-soft-blue",
            "Pending": "badge-soft-amber",
            "On Hold": "badge-soft-amber",
            "Draft": "badge-soft-slate",
            "Closed": "badge-soft-slate",
            "Unplaced": "badge-soft-slate",
            "Rejected": "badge-soft-rose",
            "Failed": "badge-soft-rose",
            "Declined": "badge-soft-rose",
            "Withdrawn": "badge-soft-slate",
            "No Show": "badge-soft-rose",
            "Opted Out": "badge-soft-slate",
        }
        return mapping.get(status, "badge-soft-slate")

    @app.route("/")
    def index():
        if g.get("current_user"):
            return redirect(dashboard_url_for_role(g.current_user["role"]))
        db = get_db()
        stats = db.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM Companies WHERE approval_status = 'Approved') AS companies,
                (SELECT COUNT(*) FROM Job_Postings WHERE approval_status = 'Approved' AND posting_status = 'Open') AS open_jobs,
                (SELECT COUNT(*) FROM Students) AS students,
                (SELECT COUNT(*) FROM Placement_Records WHERE offer_status != 'Declined') AS placements
            """
        ).fetchone()
        return render_template("landing.html", stats=stats)

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("errors/404.html"), 404

    @app.errorhandler(500)
    def server_error(e):
        return render_template("errors/500.html"), 500

    @app.errorhandler(CSRFError)
    def handle_csrf_error(e):
        return render_template("errors/403.html", reason="Security token expired or missing. Please refresh and try again."), 400

    @app.cli.command("init-db")
    def init_db_command():
        """Initialize SQLite schema and reference tables."""
        init_db(
            db_path=app.config["DATABASE_PATH"],
            schema_path=app.config["SCHEMA_PATH"],
            seed_path=app.config["SEED_PATH"],
        )
        click.echo("Initialized PLACERA SQLite database.")

    @app.cli.command("create-admin")
    @click.option("--email", prompt="Admin Email", help="Administrator login email")
    @click.option(
        "--password",
        prompt=True,
        hide_input=True,
        confirmation_prompt=True,
        help="Administrator password (min 8 chars)",
    )
    def create_admin_command(email: str, password: str):
        """Create or update an administrator account securely."""
        uid = create_admin_user(email=email, password=password, db_path=app.config["DATABASE_PATH"])
        click.echo(f"Administrator account ready (user_id={uid}, email={email}).")

    @app.cli.command("seed-demo")
    @click.option(
        "--password",
        envvar="PLACERA_DEMO_PASSWORD",
        prompt=True,
        hide_input=True,
        help="Password to assign to seeded demo student/recruiter accounts",
    )
    def seed_demo_command(password: str):
        """Populate realistic demo dataset for local testing."""
        res = seed_demo_data(
            demo_password=password,
            upload_folder=app.config["UPLOAD_FOLDER"],
            db_path=app.config["DATABASE_PATH"],
        )
        click.echo(f"Demo seed result: {res}")

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=False, host="127.0.0.1", port=5000)
