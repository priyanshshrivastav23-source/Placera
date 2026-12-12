from pathlib import Path

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from database import get_db, transaction
from services.application import ALL_APPLICATION_STATUSES, update_application_status
from services.auth_utils import approved_recruiter_required, role_required
from services.notification import create_notification, get_user_notifications, mark_all_as_read, mark_as_read

recruiter_bp = Blueprint("recruiter", __name__, url_prefix="/recruiter")


def _get_recruiter() -> tuple[int, int]:
    profile = g.get("current_profile")
    if not profile:
        abort(403)
    return profile["recruiter_id"], profile["company_id"]


@recruiter_bp.route("/dashboard")
@role_required("recruiter")
def dashboard():
    db = get_db()
    recruiter_id, company_id = _get_recruiter()
    user_id = g.current_user["user_id"]

    company = db.execute("SELECT * FROM Companies WHERE company_id = ?", (company_id,)).fetchone()
    stats = db.execute(
        """
        SELECT
            (SELECT COUNT(*) FROM Job_Postings WHERE company_id = ? AND approval_status = 'Approved' AND posting_status = 'Open') AS active_jobs,
            (SELECT COUNT(*) FROM Applications a JOIN Job_Postings j ON j.job_id = a.job_id WHERE j.company_id = ?) AS total_applicants,
            (SELECT COUNT(*) FROM Applications a JOIN Job_Postings j ON j.job_id = a.job_id WHERE j.company_id = ? AND a.status IN ('Shortlisted', 'Assessment', 'Interview')) AS shortlisted_applicants,
            (SELECT COUNT(*) FROM Interview_Rounds ir JOIN Applications a ON a.application_id = ir.application_id JOIN Job_Postings j ON j.job_id = a.job_id WHERE j.company_id = ? AND ir.result = 'Pending') AS scheduled_interviews,
            (SELECT COUNT(*) FROM Applications a JOIN Job_Postings j ON j.job_id = a.job_id WHERE j.company_id = ? AND a.status = 'Selected') AS selected_candidates
        """,
        (company_id, company_id, company_id, company_id, company_id),
    ).fetchone()

    recent_applications = db.execute(
        """
        SELECT * FROM vw_student_application_details
        WHERE company_id = ?
        ORDER BY applied_at DESC
        LIMIT 6
        """,
        (company_id,),
    ).fetchall()

    job_performance = db.execute(
        """
        SELECT j.job_id, j.title, j.job_type, j.approval_status, j.posting_status, j.openings,
               COUNT(a.application_id) AS applicant_count,
               SUM(CASE WHEN a.status IN ('Shortlisted', 'Assessment', 'Interview', 'Selected') THEN 1 ELSE 0 END) AS shortlisted_count,
               SUM(CASE WHEN a.status = 'Selected' THEN 1 ELSE 0 END) AS selected_count
        FROM Job_Postings j
        LEFT JOIN Applications a ON a.job_id = j.job_id
        WHERE j.company_id = ?
        GROUP BY j.job_id
        ORDER BY j.created_at DESC
        LIMIT 6
        """,
        (company_id,),
    ).fetchall()

    status_dist = db.execute(
        """
        SELECT a.status, COUNT(*) AS cnt
        FROM Applications a
        JOIN Job_Postings j ON j.job_id = a.job_id
        WHERE j.company_id = ?
        GROUP BY a.status
        ORDER BY cnt DESC
        """,
        (company_id,),
    ).fetchall()

    notifications = get_user_notifications(db, user_id, limit=5)

    return render_template(
        "recruiter/dashboard.html",
        recruiter=g.current_profile,
        company=company,
        stats=stats,
        recent_applications=recent_applications,
        job_performance=job_performance,
        status_dist=status_dist,
        notifications=notifications,
    )


@recruiter_bp.route("/profile", methods=["GET", "POST"])
@role_required("recruiter")
def profile():
    db = get_db()
    recruiter_id, _ = _get_recruiter()

    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        phone = (request.form.get("phone") or "").strip()
        designation = (request.form.get("designation") or "").strip()
        if not full_name or not phone or not designation:
            flash("All recruiter profile fields are required.", "danger")
        else:
            with transaction(db):
                db.execute(
                    "UPDATE Recruiters SET full_name = ?, phone = ?, designation = ? WHERE recruiter_id = ?",
                    (full_name, phone, designation, recruiter_id),
                )
            flash("Recruiter profile updated.", "success")
            return redirect(url_for("recruiter.profile"))

    recruiter = db.execute(
        """
        SELECT r.*, u.email, c.name AS company_name, c.approval_status AS company_approval_status
        FROM Recruiters r
        JOIN Users u ON u.user_id = r.user_id
        JOIN Companies c ON c.company_id = r.company_id
        WHERE r.recruiter_id = ?
        """,
        (recruiter_id,),
    ).fetchone()
    return render_template("recruiter/profile.html", recruiter=recruiter)


@recruiter_bp.route("/company", methods=["GET", "POST"])
@role_required("recruiter")
def company():
    db = get_db()
    _, company_id = _get_recruiter()

    if request.method == "POST":
        website = (request.form.get("website") or "").strip() or None
        industry = (request.form.get("industry") or "").strip()
        location = (request.form.get("location") or "").strip()
        description = (request.form.get("description") or "").strip() or None

        if not industry or not location:
            flash("Industry and headquarters location are required.", "danger")
        else:
            with transaction(db):
                db.execute(
                    """
                    UPDATE Companies
                    SET website = ?, industry = ?, location = ?, description = ?
                    WHERE company_id = ?
                    """,
                    (website, industry, location, description, company_id),
                )
            flash("Company profile updated.", "success")
            return redirect(url_for("recruiter.company"))

    company_row = db.execute("SELECT * FROM Companies WHERE company_id = ?", (company_id,)).fetchone()
    return render_template("recruiter/company.html", company=company_row)


@recruiter_bp.route("/jobs/create", methods=["GET", "POST"])
@role_required("recruiter")
@approved_recruiter_required
def create_job():
    db = get_db()
    recruiter_id, company_id = _get_recruiter()
    departments = db.execute("SELECT department_id, code, name FROM Departments ORDER BY name").fetchall()
    skills = db.execute("SELECT skill_id, name, category FROM Skills ORDER BY name").fetchall()

    if request.method == "POST":
        title = (request.form.get("title") or "").strip()
        description = (request.form.get("description") or "").strip()
        job_type = (request.form.get("job_type") or "").strip()
        comp_amount = request.form.get("compensation_amount", type=float)
        comp_currency = (request.form.get("compensation_currency") or "INR").strip()
        comp_period = (request.form.get("compensation_period") or "").strip()
        min_cgpa = request.form.get("min_cgpa", type=float)
        max_backlogs = request.form.get("max_backlogs", type=int)
        location = (request.form.get("location") or "").strip()
        openings = request.form.get("openings", type=int)
        deadline = (request.form.get("application_deadline") or "").strip()
        posting_status = (request.form.get("posting_status") or "Open").strip()
        eligible_depts = [int(x) for x in request.form.getlist("eligible_departments") if x.isdigit()]
        required_skills = [int(x) for x in request.form.getlist("required_skills") if x.isdigit()]

        errors = []
        if not title or not description or not location or not deadline:
            errors.append("Title, description, location, and application deadline are required.")
        if job_type not in ("Full-time", "Internship", "Part-time"):
            errors.append("Invalid job type.")
        if comp_amount is None or comp_amount < 0:
            errors.append("Valid compensation amount is required.")
        if comp_currency not in ("INR", "USD", "EUR", "GBP"):
            errors.append("Invalid compensation currency.")
        if comp_period not in ("Per Annum", "Per Month", "Total Stipend"):
            errors.append("Invalid compensation pay period.")
        if min_cgpa is None or not (0.0 <= min_cgpa <= 10.0):
            errors.append("Minimum CGPA must be between 0.0 and 10.0.")
        if max_backlogs is None or max_backlogs < 0:
            errors.append("Maximum backlogs must be 0 or greater.")
        if openings is None or openings < 1:
            errors.append("Openings must be at least 1.")
        if posting_status not in ("Open", "Draft"):
            posting_status = "Open"
        if not eligible_depts:
            errors.append("Please explicitly select at least one eligible department.")

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template(
                "recruiter/job_create.html",
                departments=departments,
                skills=skills,
                form_data=request.form,
                selected_depts=set(eligible_depts),
                selected_skills=set(required_skills),
            ), 400

        with transaction(db):
            cur = db.execute(
                """
                INSERT INTO Job_Postings (
                    company_id, recruiter_id, title, description, job_type,
                    compensation_amount, compensation_currency, compensation_period,
                    min_cgpa, max_backlogs, location, openings, application_deadline,
                    approval_status, posting_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?)
                """,
                (
                    company_id,
                    recruiter_id,
                    title,
                    description,
                    job_type,
                    comp_amount,
                    comp_currency,
                    comp_period,
                    round(min_cgpa, 2),
                    max_backlogs,
                    location,
                    openings,
                    deadline,
                    posting_status,
                ),
            )
            job_id = cur.lastrowid

            for dept_id in eligible_depts:
                db.execute(
                    "INSERT INTO Job_Eligible_Branches (job_id, department_id) VALUES (?, ?)",
                    (job_id, dept_id),
                )
            for sk_id in required_skills:
                db.execute(
                    "INSERT INTO Job_Required_Skills (job_id, skill_id, is_mandatory) VALUES (?, ?, 1)",
                    (job_id, sk_id),
                )

            admins = db.execute("SELECT user_id FROM Users WHERE role = 'admin' AND is_active = 1").fetchall()
            for adm in admins:
                create_notification(
                    db,
                    adm["user_id"],
                    "Job Posting Awaiting Approval",
                    f"{g.current_profile['company_name']} submitted '{title}' for placement approval.",
                    category="admin",
                    link_url="/admin/jobs/approvals",
                )

        flash("Job posting created and submitted for Placement Cell approval.", "success")
        return redirect(url_for("recruiter.job_detail", job_id=job_id))

    return render_template(
        "recruiter/job_create.html",
        departments=departments,
        skills=skills,
        form_data={},
        selected_depts=set(),
        selected_skills=set(),
    )


@recruiter_bp.route("/jobs")
@role_required("recruiter")
def jobs():
    db = get_db()
    _, company_id = _get_recruiter()
    status_tab = (request.args.get("tab") or "all").strip().lower()

    sql = """
        SELECT j.*,
               COUNT(DISTINCT a.application_id) AS applicant_count,
               SUM(CASE WHEN a.status = 'Selected' THEN 1 ELSE 0 END) AS hired_count
        FROM Job_Postings j
        LEFT JOIN Applications a ON a.job_id = j.job_id
        WHERE j.company_id = ?
    """
    params: list = [company_id]
    if status_tab == "active":
        sql += " AND j.approval_status = 'Approved' AND j.posting_status = 'Open'"
    elif status_tab == "pending":
        sql += " AND j.approval_status = 'Pending'"
    elif status_tab == "closed":
        sql += " AND j.posting_status = 'Closed'"
    elif status_tab == "draft":
        sql += " AND j.posting_status = 'Draft'"

    sql += " GROUP BY j.job_id ORDER BY j.created_at DESC"
    job_list = db.execute(sql, params).fetchall()
    return render_template("recruiter/jobs.html", jobs=job_list, status_tab=status_tab)


@recruiter_bp.route("/jobs/<int:job_id>", methods=["GET", "POST"])
@role_required("recruiter")
def job_detail(job_id: int):
    db = get_db()
    _, company_id = _get_recruiter()

    job = db.execute(
        """
        SELECT j.*, c.name AS company_name, c.location AS company_location
        FROM Job_Postings j
        JOIN Companies c ON c.company_id = j.company_id
        WHERE j.job_id = ? AND j.company_id = ?
        """,
        (job_id, company_id),
    ).fetchone()
    if not job:
        abort(404)

    departments = db.execute("SELECT department_id, code, name FROM Departments ORDER BY name").fetchall()
    skills = db.execute("SELECT skill_id, name FROM Skills ORDER BY name").fetchall()

    if request.method == "POST":
        if g.current_profile["approval_status"] != "Approved" or g.current_profile["company_approval_status"] != "Approved":
            flash("Approval is required before modifying job postings.", "warning")
            return redirect(url_for("recruiter.job_detail", job_id=job_id))

        action = request.form.get("action") or "edit"
        if action == "toggle_status":
            new_status = "Closed" if job["posting_status"] == "Open" else "Open"
            with transaction(db):
                db.execute(
                    "UPDATE Job_Postings SET posting_status = ?, updated_at = datetime('now') WHERE job_id = ? AND company_id = ?",
                    (new_status, job_id, company_id),
                )
            flash(f"Job posting status changed to '{new_status}'.", "success")
            return redirect(url_for("recruiter.job_detail", job_id=job_id))

        title = (request.form.get("title") or "").strip()
        description = (request.form.get("description") or "").strip()
        location = (request.form.get("location") or "").strip()
        deadline = (request.form.get("application_deadline") or "").strip()
        min_cgpa = request.form.get("min_cgpa", type=float)
        max_backlogs = request.form.get("max_backlogs", type=int)
        openings = request.form.get("openings", type=int)
        posting_status = (request.form.get("posting_status") or job["posting_status"]).strip()
        eligible_depts = [int(x) for x in request.form.getlist("eligible_departments") if x.isdigit()]
        required_skills = [int(x) for x in request.form.getlist("required_skills") if x.isdigit()]

        if not title or not description or not location or not deadline or not eligible_depts:
            flash("Please complete all required fields and select at least one eligible department.", "danger")
        elif min_cgpa is None or not (0.0 <= min_cgpa <= 10.0) or max_backlogs is None or max_backlogs < 0 or not openings or openings < 1:
            flash("Invalid CGPA, backlogs, or openings values.", "danger")
        else:
            with transaction(db):
                db.execute(
                    """
                    UPDATE Job_Postings
                    SET title = ?, description = ?, location = ?, application_deadline = ?,
                        min_cgpa = ?, max_backlogs = ?, openings = ?, posting_status = ?,
                        updated_at = datetime('now')
                    WHERE job_id = ? AND company_id = ?
                    """,
                    (title, description, location, deadline, round(min_cgpa, 2), max_backlogs, openings, posting_status, job_id, company_id),
                )
                db.execute("DELETE FROM Job_Eligible_Branches WHERE job_id = ?", (job_id,))
                for d_id in eligible_depts:
                    db.execute("INSERT INTO Job_Eligible_Branches (job_id, department_id) VALUES (?, ?)", (job_id, d_id))
                db.execute("DELETE FROM Job_Required_Skills WHERE job_id = ?", (job_id,))
                for s_id in required_skills:
                    db.execute("INSERT INTO Job_Required_Skills (job_id, skill_id, is_mandatory) VALUES (?, ?, 1)", (job_id, s_id))
            flash("Job posting updated successfully.", "success")
            return redirect(url_for("recruiter.job_detail", job_id=job_id))

    selected_depts = {
        r["department_id"]
        for r in db.execute("SELECT department_id FROM Job_Eligible_Branches WHERE job_id = ?", (job_id,)).fetchall()
    }
    selected_skills = {
        r["skill_id"]
        for r in db.execute("SELECT skill_id FROM Job_Required_Skills WHERE job_id = ?", (job_id,)).fetchall()
    }
    applicants = db.execute(
        "SELECT * FROM vw_student_application_details WHERE job_id = ? ORDER BY applied_at DESC",
        (job_id,),
    ).fetchall()

    return render_template(
        "recruiter/job_detail.html",
        job=job,
        departments=departments,
        skills=skills,
        selected_depts=selected_depts,
        selected_skills=selected_skills,
        applicants=applicants,
    )


@recruiter_bp.route("/applicants")
@role_required("recruiter")
def applicants():
    db = get_db()
    _, company_id = _get_recruiter()

    job_id = request.args.get("job_id", type=int)
    dept_id = request.args.get("department_id", type=int)
    min_cgpa = request.args.get("min_cgpa", type=float)
    skill_id = request.args.get("skill_id", type=int)
    status = (request.args.get("status") or "").strip()
    q = (request.args.get("q") or "").strip()

    sql = """
        SELECT DISTINCT v.*
        FROM vw_student_application_details v
        LEFT JOIN Student_Skills ss ON ss.student_id = v.student_id
        WHERE v.company_id = ?
    """
    params: list = [company_id]
    if job_id:
        sql += " AND v.job_id = ?"
        params.append(job_id)
    if dept_id:
        sql += " AND v.department_id = ?"
        params.append(dept_id)
    if min_cgpa is not None:
        sql += " AND v.current_cgpa >= ?"
        params.append(min_cgpa)
    if skill_id:
        sql += " AND ss.skill_id = ?"
        params.append(skill_id)
    if status:
        sql += " AND v.status = ?"
        params.append(status)
    if q:
        sql += " AND (lower(v.student_name) LIKE ? OR lower(v.enrollment_number) LIKE ?)"
        params.extend([f"%{q.lower()}%", f"%{q.lower()}%"])
    sql += " ORDER BY v.applied_at DESC"

    applicant_rows = db.execute(sql, params).fetchall()
    company_jobs = db.execute("SELECT job_id, title FROM Job_Postings WHERE company_id = ? ORDER BY title", (company_id,)).fetchall()
    departments = db.execute("SELECT department_id, code, name FROM Departments ORDER BY name").fetchall()
    skills = db.execute("SELECT skill_id, name FROM Skills ORDER BY name").fetchall()

    return render_template(
        "recruiter/applicants.html",
        applicants=applicant_rows,
        company_jobs=company_jobs,
        departments=departments,
        skills=skills,
        statuses=ALL_APPLICATION_STATUSES,
        filters={
            "job_id": job_id,
            "department_id": dept_id,
            "min_cgpa": min_cgpa,
            "skill_id": skill_id,
            "status": status,
            "q": q,
        },
    )


@recruiter_bp.route("/applicants/<int:app_id>", methods=["GET", "POST"])
@role_required("recruiter")
def applicant_detail(app_id: int):
    db = get_db()
    _, company_id = _get_recruiter()

    app_row = db.execute(
        "SELECT * FROM vw_student_application_details WHERE application_id = ? AND company_id = ?",
        (app_id, company_id),
    ).fetchone()
    if not app_row:
        abort(403)

    if request.method == "POST":
        if g.current_profile["approval_status"] != "Approved" or g.current_profile["company_approval_status"] != "Approved":
            flash("Approval is required before updating applicant statuses.", "warning")
            return redirect(url_for("recruiter.applicant_detail", app_id=app_id))

        action = request.form.get("action") or "update_status"
        if action == "update_status":
            new_status = request.form.get("status") or ""
            remarks = request.form.get("remarks") or ""
            try:
                update_application_status(db, app_id, new_status, g.current_user["user_id"], remarks=remarks)
                flash(f"Application status updated to '{new_status}'.", "success")
            except ValueError as exc:
                flash(str(exc), "danger")
        elif action == "schedule_interview":
            round_number = request.form.get("round_number", type=int)
            round_name = (request.form.get("round_name") or "").strip()
            scheduled_at = (request.form.get("scheduled_at") or "").strip().replace("T", " ")
            mode = (request.form.get("mode") or "Online").strip()
            venue = (request.form.get("meeting_link_or_venue") or "").strip() or None
            interviewer = (request.form.get("interviewer_name") or "").strip() or None

            if not round_number or round_number < 1 or not round_name or not scheduled_at or mode not in ("Online", "In-Person", "Phone"):
                flash("Please provide valid round number, name, schedule time, and mode.", "danger")
            else:
                try:
                    with transaction(db):
                        db.execute(
                            """
                            INSERT INTO Interview_Rounds (
                                application_id, round_number, round_name, scheduled_at, mode,
                                meeting_link_or_venue, interviewer_name, created_by
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (app_id, round_number, round_name, scheduled_at, mode, venue, interviewer, g.current_user["user_id"]),
                        )
                        if app_row["status"] in ("Applied", "Under Review", "Shortlisted", "Assessment"):
                            db.execute("UPDATE Applications SET status = 'Interview' WHERE application_id = ?", (app_id,))
                        student_user = db.execute("SELECT user_id FROM Students WHERE student_id = ?", (app_row["student_id"],)).fetchone()
                        if student_user:
                            create_notification(
                                db,
                                student_user["user_id"],
                                f"Interview Scheduled: {app_row['company_name']}",
                                f"Round {round_number} ({round_name}) scheduled on {scheduled_at} ({mode}).",
                                category="interview",
                                link_url="/student/interviews",
                            )
                    flash("Interview round scheduled and student notified.", "success")
                except Exception as exc:
                    flash(f"Could not schedule round (check duplicate round number): {exc}", "danger")
        return redirect(url_for("recruiter.applicant_detail", app_id=app_id))

    student = db.execute("SELECT * FROM Students WHERE student_id = ?", (app_row["student_id"],)).fetchone()
    academics = db.execute(
        "SELECT * FROM Academic_Records WHERE student_id = ? ORDER BY semester ASC",
        (app_row["student_id"],),
    ).fetchall()
    student_skills = db.execute(
        """
        SELECT s.name, ss.proficiency FROM Student_Skills ss
        JOIN Skills s ON s.skill_id = ss.skill_id
        WHERE ss.student_id = ? ORDER BY s.name
        """,
        (app_row["student_id"],),
    ).fetchall()
    projects = db.execute("SELECT * FROM Projects WHERE student_id = ?", (app_row["student_id"],)).fetchall()
    certifications = db.execute("SELECT * FROM Certifications WHERE student_id = ?", (app_row["student_id"],)).fetchall()
    rounds = db.execute(
        "SELECT * FROM Interview_Rounds WHERE application_id = ? ORDER BY round_number ASC",
        (app_id,),
    ).fetchall()
    history = db.execute(
        """
        SELECT h.*, u.email AS changed_by_email
        FROM Application_Status_History h
        LEFT JOIN Users u ON u.user_id = h.changed_by
        WHERE h.application_id = ? ORDER BY h.changed_at ASC, h.history_id ASC
        """,
        (app_id,),
    ).fetchall()

    return render_template(
        "recruiter/applicant_detail.html",
        application=app_row,
        student=student,
        academics=academics,
        student_skills=student_skills,
        projects=projects,
        certifications=certifications,
        rounds=rounds,
        history=history,
        statuses=ALL_APPLICATION_STATUSES,
    )


@recruiter_bp.route("/applicants/<int:app_id>/resume")
@role_required("recruiter")
def download_applicant_resume(app_id: int):
    db = get_db()
    _, company_id = _get_recruiter()
    row = db.execute(
        """
        SELECT r.stored_filename, r.file_name
        FROM Applications a
        JOIN Job_Postings j ON j.job_id = a.job_id
        JOIN Resumes r ON r.resume_id = a.resume_id
        WHERE a.application_id = ? AND j.company_id = ?
        """,
        (app_id, company_id),
    ).fetchone()
    if not row:
        abort(403)
    return send_from_directory(
        current_app.config["UPLOAD_FOLDER"],
        row["stored_filename"],
        as_attachment=request.args.get("download") == "1",
        download_name=row["file_name"],
        mimetype="application/pdf",
    )


@recruiter_bp.route("/shortlisted")
@role_required("recruiter")
def shortlisted():
    db = get_db()
    _, company_id = _get_recruiter()
    rows = db.execute(
        """
        SELECT * FROM vw_student_application_details
        WHERE company_id = ? AND status IN ('Shortlisted', 'Assessment', 'Interview', 'Selected')
        ORDER BY updated_at DESC
        """,
        (company_id,),
    ).fetchall()
    return render_template("recruiter/shortlisted.html", candidates=rows)


@recruiter_bp.route("/interviews", methods=["GET", "POST"])
@role_required("recruiter")
def interviews():
    db = get_db()
    _, company_id = _get_recruiter()

    if request.method == "POST":
        if g.current_profile["approval_status"] != "Approved" or g.current_profile["company_approval_status"] != "Approved":
            flash("Approval is required before updating interviews.", "warning")
            return redirect(url_for("recruiter.interviews"))

        action = request.form.get("action")
        if action == "update_result":
            round_id = request.form.get("round_id", type=int)
            result = (request.form.get("result") or "Pending").strip()
            feedback = (request.form.get("feedback") or "").strip() or None

            round_row = db.execute(
                """
                SELECT ir.round_id, ir.round_name, ir.round_number, a.application_id, s.user_id AS student_user_id,
                       j.title AS job_title, c.name AS company_name
                FROM Interview_Rounds ir
                JOIN Applications a ON a.application_id = ir.application_id
                JOIN Job_Postings j ON j.job_id = a.job_id
                JOIN Companies c ON c.company_id = j.company_id
                JOIN Students s ON s.student_id = a.student_id
                WHERE ir.round_id = ? AND j.company_id = ?
                """,
                (round_id, company_id),
            ).fetchone()
            if not round_row or result not in ("Pending", "Cleared", "Failed", "No Show"):
                flash("Invalid interview round or result.", "danger")
            else:
                with transaction(db):
                    db.execute(
                        "UPDATE Interview_Rounds SET result = ?, feedback = ?, updated_at = datetime('now') WHERE round_id = ?",
                        (result, feedback, round_id),
                    )
                    if result != "Pending":
                        create_notification(
                            db,
                            round_row["student_user_id"],
                            f"Interview Result: {round_row['company_name']}",
                            f"Round {round_row['round_number']} ({round_row['round_name']}) marked as '{result}'.",
                            category="interview",
                            link_url=f"/student/applications/{round_row['application_id']}",
                        )
                flash("Interview evaluation saved.", "success")
            return redirect(url_for("recruiter.interviews"))

    rounds = db.execute(
        """
        SELECT ir.*, a.status AS application_status, s.full_name AS student_name, s.enrollment_number,
               j.title AS job_title, j.job_id
        FROM Interview_Rounds ir
        JOIN Applications a ON a.application_id = ir.application_id
        JOIN Students s ON s.student_id = a.student_id
        JOIN Job_Postings j ON j.job_id = a.job_id
        WHERE j.company_id = ?
        ORDER BY ir.scheduled_at DESC
        """,
        (company_id,),
    ).fetchall()
    return render_template("recruiter/interviews.html", rounds=rounds)


@recruiter_bp.route("/reports")
@role_required("recruiter")
def reports():
    db = get_db()
    _, company_id = _get_recruiter()

    per_job = db.execute(
        """
        SELECT j.job_id, j.title, j.job_type, j.openings,
               COUNT(DISTINCT a.application_id) AS total_applicants,
               SUM(CASE WHEN a.status IN ('Shortlisted', 'Assessment', 'Interview', 'Selected') THEN 1 ELSE 0 END) AS shortlisted,
               SUM(CASE WHEN a.status = 'Selected' THEN 1 ELSE 0 END) AS selected
        FROM Job_Postings j
        LEFT JOIN Applications a ON a.job_id = j.job_id
        WHERE j.company_id = ?
        GROUP BY j.job_id
        ORDER BY total_applicants DESC
        """,
        (company_id,),
    ).fetchall()

    interview_stats = db.execute(
        """
        SELECT
            COUNT(*) AS total_rounds,
            SUM(CASE WHEN ir.result = 'Cleared' THEN 1 ELSE 0 END) AS cleared_rounds,
            SUM(CASE WHEN ir.result = 'Failed' THEN 1 ELSE 0 END) AS failed_rounds,
            SUM(CASE WHEN ir.result = 'Pending' THEN 1 ELSE 0 END) AS pending_rounds
        FROM Interview_Rounds ir
        JOIN Applications a ON a.application_id = ir.application_id
        JOIN Job_Postings j ON j.job_id = a.job_id
        WHERE j.company_id = ?
        """,
        (company_id,),
    ).fetchone()

    dept_interest = db.execute(
        """
        SELECT d.code AS dept_code, COUNT(a.application_id) AS app_count,
               SUM(CASE WHEN a.status = 'Selected' THEN 1 ELSE 0 END) AS selected_count
        FROM Applications a
        JOIN Job_Postings j ON j.job_id = a.job_id
        JOIN Students s ON s.student_id = a.student_id
        JOIN Departments d ON d.department_id = s.department_id
        WHERE j.company_id = ?
        GROUP BY d.department_id, d.code
        ORDER BY app_count DESC
        """,
        (company_id,),
    ).fetchall()

    return render_template(
        "recruiter/reports.html",
        per_job=per_job,
        interview_stats=interview_stats,
        dept_interest=dept_interest,
    )


@recruiter_bp.route("/notifications", methods=["GET", "POST"])
@role_required("recruiter")
def notifications():
    db = get_db()
    user_id = g.current_user["user_id"]
    if request.method == "POST":
        action = request.form.get("action")
        with transaction(db):
            if action == "mark_all":
                mark_all_as_read(db, user_id)
                flash("All notifications marked as read.", "success")
            elif action == "mark_read":
                nid = request.form.get("notification_id", type=int)
                if nid:
                    mark_as_read(db, nid, user_id)
        return redirect(url_for("recruiter.notifications"))

    notifs = get_user_notifications(db, user_id, limit=100)
    return render_template("recruiter/notifications.html", notifications=notifs)


@recruiter_bp.route("/settings", methods=["GET", "POST"])
@role_required("recruiter")
def settings():
    db = get_db()
    user_id = g.current_user["user_id"]
    if request.method == "POST":
        current_pw = request.form.get("current_password") or ""
        new_pw = request.form.get("new_password") or ""
        confirm_pw = request.form.get("confirm_password") or ""
        user = db.execute("SELECT password_hash FROM Users WHERE user_id = ?", (user_id,)).fetchone()
        if not check_password_hash(user["password_hash"], current_pw):
            flash("Current password is incorrect.", "danger")
        elif len(new_pw) < 8 or new_pw != confirm_pw:
            flash("New password must be at least 8 characters and match confirmation.", "danger")
        else:
            with transaction(db):
                db.execute(
                    "UPDATE Users SET password_hash = ?, updated_at = datetime('now') WHERE user_id = ?",
                    (generate_password_hash(new_pw), user_id),
                )
            flash("Password updated successfully.", "success")
        return redirect(url_for("recruiter.settings"))
    return render_template("recruiter/settings.html")
