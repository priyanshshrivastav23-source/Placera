from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from database import get_db, transaction
from services.auth_utils import dashboard_url_for_role, is_valid_email
from services.notification import create_notification

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if g.get("current_user"):
        return redirect(dashboard_url_for_role(g.current_user["role"]))

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        remember_me = request.form.get("remember_me") == "on"

        if not is_valid_email(email) or not password:
            flash("Please enter a valid email address and password.", "danger")
            return render_template("auth/login.html", email=email), 400

        db = get_db()
        user = db.execute(
            "SELECT user_id, email, password_hash, role, is_active FROM Users WHERE lower(email) = ?",
            (email,),
        ).fetchone()

        if not user or not check_password_hash(user["password_hash"], password):
            flash("Invalid email address or password.", "danger")
            return render_template("auth/login.html", email=email), 401

        if not user["is_active"]:
            flash("Your account has been deactivated. Please contact the placement office.", "danger")
            return render_template("auth/login.html", email=email), 403

        session.clear()
        session["user_id"] = user["user_id"]
        session["role"] = user["role"]
        session.permanent = remember_me

        with transaction(db):
            db.execute(
                "UPDATE Users SET last_login = datetime('now') WHERE user_id = ?",
                (user["user_id"],),
            )

        flash("Welcome back to PLACERA.", "success")
        return redirect(dashboard_url_for_role(user["role"]))

    return render_template("auth/login.html", email="")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if g.get("current_user"):
        return redirect(dashboard_url_for_role(g.current_user["role"]))

    db = get_db()
    departments = db.execute("SELECT department_id, code, name FROM Departments ORDER BY name").fetchall()
    selected_role = (request.form.get("role") or request.args.get("role") or "student").strip().lower()
    if selected_role not in ("student", "recruiter"):
        selected_role = "student"

    if request.method == "POST":
        role = (request.form.get("role") or "").strip().lower()
        if role not in ("student", "recruiter"):
            flash("Public registration is only available for Students and Recruiters.", "danger")
            return render_template(
                "auth/register.html",
                departments=departments,
                selected_role="student",
                form_data=request.form,
            ), 400

        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        if len(password) < 8:
            flash("Password must be at least 8 characters long.", "danger")
            return render_template(
                "auth/register.html",
                departments=departments,
                selected_role=role,
                form_data=request.form,
            ), 400
        if password != confirm_password:
            flash("Password and Confirm Password do not match.", "danger")
            return render_template(
                "auth/register.html",
                departments=departments,
                selected_role=role,
                form_data=request.form,
            ), 400

        if role == "student":
            full_name = (request.form.get("full_name") or "").strip()
            enrollment_number = (request.form.get("enrollment_number") or "").strip().upper()
            email = (request.form.get("email") or "").strip().lower()
            phone = (request.form.get("phone") or "").strip()
            department_id = request.form.get("department_id", type=int)
            enrollment_year = request.form.get("enrollment_year", type=int)
            graduation_year = request.form.get("graduation_year", type=int)

            errors = []
            if not full_name:
                errors.append("Full Name is required.")
            if not enrollment_number:
                errors.append("College Enrollment Number / Student ID is required.")
            if not is_valid_email(email):
                errors.append("Valid Email Address is required.")
            if not phone or len(phone) < 7:
                errors.append("Valid Phone Number is required.")
            if not department_id:
                errors.append("Department is required.")
            if not enrollment_year or not graduation_year or graduation_year < enrollment_year:
                errors.append("Valid Enrollment Year and Graduation Year are required.")

            if not errors:
                if db.execute("SELECT 1 FROM Users WHERE lower(email) = ?", (email,)).fetchone():
                    errors.append("An account with this email address already exists.")
                if db.execute("SELECT 1 FROM Students WHERE upper(enrollment_number) = ?", (enrollment_number,)).fetchone():
                    errors.append("This College Enrollment Number is already registered.")
                if not db.execute("SELECT 1 FROM Departments WHERE department_id = ?", (department_id,)).fetchone():
                    errors.append("Selected department does not exist.")

            if errors:
                for err in errors:
                    flash(err, "danger")
                return render_template(
                    "auth/register.html",
                    departments=departments,
                    selected_role="student",
                    form_data=request.form,
                ), 400

            pw_hash = generate_password_hash(password)
            with transaction(db):
                u_cur = db.execute(
                    "INSERT INTO Users (email, password_hash, role, is_active) VALUES (?, ?, 'student', 1)",
                    (email, pw_hash),
                )
                uid = u_cur.lastrowid
                db.execute(
                    """
                    INSERT INTO Students (
                        user_id, full_name, enrollment_number, phone, department_id,
                        enrollment_year, graduation_year
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (uid, full_name, enrollment_number, phone, department_id, enrollment_year, graduation_year),
                )
                create_notification(
                    db,
                    uid,
                    "Welcome to PLACERA",
                    "Complete your academic records, skills, and upload your PDF resume to apply for campus opportunities.",
                    category="general",
                    link_url="/student/profile",
                )

            flash("Student account created successfully! Please sign in.", "success")
            return redirect(url_for("auth.login"))

        else:
            recruiter_name = (request.form.get("recruiter_name") or "").strip()
            official_email = (request.form.get("official_email") or "").strip().lower()
            phone = (request.form.get("recruiter_phone") or "").strip()
            company_name = (request.form.get("company_name") or "").strip()
            company_website = (request.form.get("company_website") or "").strip()
            industry = (request.form.get("industry") or "").strip()
            company_location = (request.form.get("company_location") or "").strip()
            designation = (request.form.get("designation") or "").strip()

            errors = []
            if not recruiter_name:
                errors.append("Recruiter Name is required.")
            if not is_valid_email(official_email):
                errors.append("Valid Official Email Address is required.")
            if not phone or len(phone) < 7:
                errors.append("Valid Phone Number is required.")
            if not company_name:
                errors.append("Company Name is required.")
            if not industry:
                errors.append("Industry is required.")
            if not company_location:
                errors.append("Company Location is required.")
            if not designation:
                errors.append("Designation is required.")
            if not errors and db.execute("SELECT 1 FROM Users WHERE lower(email) = ?", (official_email,)).fetchone():
                errors.append("An account with this official email address already exists.")

            if errors:
                for err in errors:
                    flash(err, "danger")
                return render_template(
                    "auth/register.html",
                    departments=departments,
                    selected_role="recruiter",
                    form_data=request.form,
                ), 400

            pw_hash = generate_password_hash(password)
            with transaction(db):
                u_cur = db.execute(
                    "INSERT INTO Users (email, password_hash, role, is_active) VALUES (?, ?, 'recruiter', 1)",
                    (official_email, pw_hash),
                )
                uid = u_cur.lastrowid

                existing_co = db.execute(
                    "SELECT company_id, approval_status FROM Companies WHERE lower(name) = lower(?)",
                    (company_name,),
                ).fetchone()
                if existing_co:
                    company_id = existing_co["company_id"]
                else:
                    c_cur = db.execute(
                        """
                        INSERT INTO Companies (name, website, industry, location, approval_status)
                        VALUES (?, ?, ?, ?, 'Pending')
                        """,
                        (company_name, company_website or None, industry, company_location),
                    )
                    company_id = c_cur.lastrowid

                db.execute(
                    """
                    INSERT INTO Recruiters (user_id, company_id, full_name, phone, designation, approval_status)
                    VALUES (?, ?, ?, ?, ?, 'Pending')
                    """,
                    (uid, company_id, recruiter_name, phone, designation),
                )

                admins = db.execute("SELECT user_id FROM Users WHERE role = 'admin' AND is_active = 1").fetchall()
                for adm in admins:
                    create_notification(
                        db,
                        adm["user_id"],
                        "New Recruiter Registration",
                        f"{recruiter_name} ({company_name}) registered and awaits placement office approval.",
                        category="admin",
                        link_url="/admin/companies/approvals",
                    )

            flash(
                "Recruiter registration submitted! Your company and account are pending Placement Cell approval.",
                "success",
            )
            return redirect(url_for("auth.login"))

    return render_template(
        "auth/register.html",
        departments=departments,
        selected_role=selected_role,
        form_data={},
    )


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        if not is_valid_email(email):
            flash("Please enter a valid email address.", "danger")
            return render_template("auth/forgot_password.html"), 400
        db = get_db()
        user = db.execute("SELECT user_id, role FROM Users WHERE lower(email) = ?", (email,)).fetchone()
        if user:
            admins = db.execute("SELECT user_id FROM Users WHERE role = 'admin' AND is_active = 1").fetchall()
            with transaction(db):
                for adm in admins:
                    create_notification(
                        db,
                        adm["user_id"],
                        "Password Reset Requested",
                        f"User {email} requested a password reset via the Sign In portal.",
                        category="admin",
                        link_url="/admin/accounts",
                    )
        flash(
            "If an account exists for that email, a password reset request has been logged with the Placement Office Administrator.",
            "info",
        )
        return redirect(url_for("auth.login"))
    return render_template("auth/forgot_password.html")


@auth_bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been signed out of PLACERA.", "info")
    return redirect(url_for("auth.login"))
