import csv
import io
from flask import (
    Blueprint,
    Response,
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
from services.auth_utils import is_valid_email, role_required
from services.notification import (
    create_notification,
    get_user_notifications,
    mark_all_as_read,
    mark_as_read,
    notify_eligible_students_for_job,
)
from services.placement import (
    create_placement_record_for_application,
    get_placement_summary_stats,
    update_offer_status,
)

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/dashboard")
@role_required("admin")
def dashboard():
    db = get_db()
    summary = get_placement_summary_stats(db)

    dept_stats = db.execute("SELECT * FROM vw_department_placement_stats ORDER BY department_code").fetchall()
    company_stats = db.execute(
        "SELECT * FROM vw_company_recruitment_stats WHERE approval_status = 'Approved' ORDER BY total_hires DESC, total_applications DESC LIMIT 8"
    ).fetchall()
    app_status_dist = db.execute(
        "SELECT status, COUNT(*) AS cnt FROM Applications GROUP BY status ORDER BY cnt DESC"
    ).fetchall()

    pending_companies = db.execute(
        "SELECT * FROM Companies WHERE approval_status = 'Pending' ORDER BY created_at DESC LIMIT 5"
    ).fetchall()
    pending_jobs = db.execute(
        """
        SELECT j.*, c.name AS company_name
        FROM Job_Postings j
        JOIN Companies c ON c.company_id = j.company_id
        WHERE j.approval_status = 'Pending'
        ORDER BY j.created_at DESC
        LIMIT 5
        """
    ).fetchall()

    recent_registrations = db.execute(
        """
        SELECT u.user_id, u.email, u.role, u.created_at, u.is_active,
               COALESCE(s.full_name, r.full_name, u.email) AS display_name
        FROM Users u
        LEFT JOIN Students s ON s.user_id = u.user_id
        LEFT JOIN Recruiters r ON r.user_id = u.user_id
        ORDER BY u.created_at DESC
        LIMIT 6
        """
    ).fetchall()

    recent_placements = db.execute(
        """
        SELECT pr.*, s.full_name AS student_name, d.code AS dept_code, c.name AS company_name, j.title AS job_title
        FROM Placement_Records pr
        JOIN Students s ON s.student_id = pr.student_id
        JOIN Departments d ON d.department_id = s.department_id
        JOIN Companies c ON c.company_id = pr.company_id
        JOIN Job_Postings j ON j.job_id = pr.job_id
        ORDER BY pr.created_at DESC
        LIMIT 5
        """
    ).fetchall()

    return render_template(
        "admin/dashboard.html",
        summary=summary,
        dept_stats=dept_stats,
        company_stats=company_stats,
        app_status_dist=app_status_dist,
        pending_companies=pending_companies,
        pending_jobs=pending_jobs,
        recent_registrations=recent_registrations,
        recent_placements=recent_placements,
    )


@admin_bp.route("/students")
@role_required("admin")
def students():
    db = get_db()
    q = (request.args.get("q") or "").strip()
    dept_id = request.args.get("department_id", type=int)
    placement_status = (request.args.get("placement_status") or "").strip()

    sql = """
        SELECT s.*, u.email, u.is_active, d.code AS dept_code, d.name AS dept_name,
               la.latest_cgpa, la.latest_backlogs
        FROM Students s
        JOIN Users u ON u.user_id = s.user_id
        JOIN Departments d ON d.department_id = s.department_id
        LEFT JOIN vw_student_latest_academics la ON la.student_id = s.student_id
        WHERE 1=1
    """
    params: list = []
    if q:
        sql += " AND (lower(s.full_name) LIKE ? OR lower(s.enrollment_number) LIKE ? OR lower(u.email) LIKE ?)"
        lk = f"%{q.lower()}%"
        params.extend([lk, lk, lk])
    if dept_id:
        sql += " AND s.department_id = ?"
        params.append(dept_id)
    if placement_status:
        sql += " AND s.placement_status = ?"
        params.append(placement_status)
    sql += " ORDER BY s.full_name ASC"

    student_list = db.execute(sql, params).fetchall()
    departments = db.execute("SELECT department_id, code, name FROM Departments ORDER BY name").fetchall()
    return render_template(
        "admin/students.html",
        students=student_list,
        departments=departments,
        filters={"q": q, "department_id": dept_id, "placement_status": placement_status},
    )


@admin_bp.route("/students/<int:student_id>", methods=["GET", "POST"])
@role_required("admin")
def student_detail(student_id: int):
    db = get_db()
    student = db.execute(
        """
        SELECT s.*, u.email, u.is_active, u.created_at AS user_created_at, d.code AS dept_code, d.name AS dept_name
        FROM Students s
        JOIN Users u ON u.user_id = s.user_id
        JOIN Departments d ON d.department_id = s.department_id
        WHERE s.student_id = ?
        """,
        (student_id,),
    ).fetchone()
    if not student:
        abort(404)

    if request.method == "POST":
        action = request.form.get("action")
        if action == "toggle_active":
            new_active = 0 if student["is_active"] else 1
            with transaction(db):
                db.execute("UPDATE Users SET is_active = ? WHERE user_id = ?", (new_active, student["user_id"]))
            flash(f"Student account {'activated' if new_active else 'deactivated'}.", "success")
        elif action == "verify_academic":
            record_id = request.form.get("record_id", type=int)
            with transaction(db):
                db.execute(
                    "UPDATE Academic_Records SET verified_by_admin = 1 WHERE record_id = ? AND student_id = ?",
                    (record_id, student_id),
                )
            flash("Academic record marked as verified.", "success")
        return redirect(url_for("admin.student_detail", student_id=student_id))

    academics = db.execute("SELECT * FROM Academic_Records WHERE student_id = ? ORDER BY semester ASC", (student_id,)).fetchall()
    skills = db.execute(
        "SELECT s.name, ss.proficiency FROM Student_Skills ss JOIN Skills s ON s.skill_id = ss.skill_id WHERE ss.student_id = ? ORDER BY s.name",
        (student_id,),
    ).fetchall()
    projects = db.execute("SELECT * FROM Projects WHERE student_id = ?", (student_id,)).fetchall()
    certifications = db.execute("SELECT * FROM Certifications WHERE student_id = ?", (student_id,)).fetchall()
    resumes = db.execute("SELECT * FROM Resumes WHERE student_id = ? ORDER BY is_default DESC, uploaded_at DESC", (student_id,)).fetchall()
    applications = db.execute(
        "SELECT * FROM vw_student_application_details WHERE student_id = ? ORDER BY applied_at DESC",
        (student_id,),
    ).fetchall()
    placements = db.execute(
        """
        SELECT pr.*, c.name AS company_name, j.title AS job_title
        FROM Placement_Records pr
        JOIN Companies c ON c.company_id = pr.company_id
        JOIN Job_Postings j ON j.job_id = pr.job_id
        WHERE pr.student_id = ?
        """,
        (student_id,),
    ).fetchall()

    return render_template(
        "admin/student_detail.html",
        student=student,
        academics=academics,
        skills=skills,
        projects=projects,
        certifications=certifications,
        resumes=resumes,
        applications=applications,
        placements=placements,
    )


@admin_bp.route("/resumes/<int:resume_id>/download")
@role_required("admin")
def download_resume(resume_id: int):
    db = get_db()
    resume = db.execute("SELECT * FROM Resumes WHERE resume_id = ?", (resume_id,)).fetchone()
    if not resume:
        abort(404)
    return send_from_directory(
        current_app.config["UPLOAD_FOLDER"],
        resume["stored_filename"],
        as_attachment=request.args.get("download") == "1",
        download_name=resume["file_name"],
        mimetype="application/pdf",
    )


@admin_bp.route("/recruiters", methods=["GET", "POST"])
@role_required("admin")
def recruiters():
    db = get_db()
    if request.method == "POST":
        recruiter_id = request.form.get("recruiter_id", type=int)
        decision = request.form.get("decision")
        rec = db.execute("SELECT * FROM Recruiters WHERE recruiter_id = ?", (recruiter_id,)).fetchone()
        if rec and decision in ("Approved", "Rejected"):
            with transaction(db):
                db.execute("UPDATE Recruiters SET approval_status = ? WHERE recruiter_id = ?", (decision, recruiter_id))
                create_notification(
                    db,
                    rec["user_id"],
                    f"Recruiter Account {decision}",
                    f"Your recruiter account status has been updated to '{decision}' by the Placement Office.",
                    category="account",
                    link_url="/recruiter/dashboard",
                )
            flash(f"Recruiter status updated to {decision}.", "success")
        return redirect(url_for("admin.recruiters"))

    status_filter = (request.args.get("status") or "").strip()
    sql = """
        SELECT r.*, u.email, u.is_active, c.name AS company_name, c.approval_status AS company_status
        FROM Recruiters r
        JOIN Users u ON u.user_id = r.user_id
        JOIN Companies c ON c.company_id = r.company_id
        WHERE 1=1
    """
    params: list = []
    if status_filter:
        sql += " AND r.approval_status = ?"
        params.append(status_filter)
    sql += " ORDER BY r.created_at DESC"
    recruiter_list = db.execute(sql, params).fetchall()
    return render_template("admin/recruiters.html", recruiters=recruiter_list, status_filter=status_filter)


@admin_bp.route("/recruiters/<int:recruiter_id>", methods=["GET", "POST"])
@role_required("admin")
def recruiter_detail(recruiter_id: int):
    db = get_db()
    rec = db.execute(
        """
        SELECT r.*, u.email, u.is_active, u.created_at AS user_created_at,
               c.name AS company_name, c.industry, c.location, c.website, c.approval_status AS company_status
        FROM Recruiters r
        JOIN Users u ON u.user_id = r.user_id
        JOIN Companies c ON c.company_id = r.company_id
        WHERE r.recruiter_id = ?
        """,
        (recruiter_id,),
    ).fetchone()
    if not rec:
        abort(404)

    if request.method == "POST":
        action = request.form.get("action")
        with transaction(db):
            if action == "approve":
                db.execute("UPDATE Recruiters SET approval_status = 'Approved' WHERE recruiter_id = ?", (recruiter_id,))
                create_notification(db, rec["user_id"], "Recruiter Account Approved", "You can now submit job postings.", category="account", link_url="/recruiter/dashboard")
                flash("Recruiter approved.", "success")
            elif action == "reject":
                db.execute("UPDATE Recruiters SET approval_status = 'Rejected' WHERE recruiter_id = ?", (recruiter_id,))
                flash("Recruiter rejected.", "info")
            elif action == "toggle_active":
                new_val = 0 if rec["is_active"] else 1
                db.execute("UPDATE Users SET is_active = ? WHERE user_id = ?", (new_val, rec["user_id"]))
                flash("User active status toggled.", "success")
        return redirect(url_for("admin.recruiter_detail", recruiter_id=recruiter_id))

    jobs = db.execute(
        "SELECT * FROM Job_Postings WHERE recruiter_id = ? ORDER BY created_at DESC",
        (recruiter_id,),
    ).fetchall()
    return render_template("admin/recruiter_detail.html", recruiter=rec, jobs=jobs)


@admin_bp.route("/companies", methods=["GET", "POST"])
@role_required("admin")
def companies():
    db = get_db()
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()
        website = (request.form.get("website") or "").strip() or None
        industry = (request.form.get("industry") or "").strip()
        location = (request.form.get("location") or "").strip()
        description = (request.form.get("description") or "").strip() or None

        if not name or not industry or not location:
            flash("Company name, industry, and location are required.", "danger")
        elif db.execute("SELECT 1 FROM Companies WHERE lower(name) = lower(?)", (name,)).fetchone():
            flash("A company with that name already exists.", "danger")
        else:
            with transaction(db):
                db.execute(
                    """
                    INSERT INTO Companies (name, website, industry, location, description, approval_status, approved_by, approved_at)
                    VALUES (?, ?, ?, ?, ?, 'Approved', ?, datetime('now'))
                    """,
                    (name, website, industry, location, description, g.current_user["user_id"]),
                )
            flash(f"Company '{name}' added and approved.", "success")
            return redirect(url_for("admin.companies"))

    company_list = db.execute("SELECT * FROM vw_company_recruitment_stats ORDER BY company_name ASC").fetchall()
    return render_template("admin/companies.html", companies=company_list)


@admin_bp.route("/companies/approvals", methods=["GET", "POST"])
@role_required("admin")
def company_approvals():
    db = get_db()
    if request.method == "POST":
        company_id = request.form.get("company_id", type=int)
        decision = request.form.get("decision")
        if company_id and decision in ("Approved", "Rejected"):
            with transaction(db):
                db.execute(
                    """
                    UPDATE Companies
                    SET approval_status = ?, approved_by = ?, approved_at = datetime('now')
                    WHERE company_id = ?
                    """,
                    (decision, g.current_user["user_id"], company_id),
                )
                if decision == "Approved":
                    db.execute(
                        "UPDATE Recruiters SET approval_status = 'Approved' WHERE company_id = ? AND approval_status = 'Pending'",
                        (company_id,),
                    )
                else:
                    db.execute(
                        "UPDATE Recruiters SET approval_status = 'Rejected' WHERE company_id = ? AND approval_status = 'Pending'",
                        (company_id,),
                    )
                recs = db.execute("SELECT user_id FROM Recruiters WHERE company_id = ?", (company_id,)).fetchall()
                co = db.execute("SELECT name FROM Companies WHERE company_id = ?", (company_id,)).fetchone()
                for r in recs:
                    create_notification(
                        db,
                        r["user_id"],
                        f"Company Registration {decision}",
                        f"{co['name'] if co else 'Your company'} registration was {decision.lower()} by the Placement Office.",
                        category="account",
                        link_url="/recruiter/dashboard",
                    )
            flash(f"Company registration {decision.lower()}.", "success")
        return redirect(url_for("admin.company_approvals"))

    pending_companies = db.execute(
        """
        SELECT c.*, COUNT(r.recruiter_id) AS recruiter_count
        FROM Companies c
        LEFT JOIN Recruiters r ON r.company_id = c.company_id
        WHERE c.approval_status = 'Pending'
        GROUP BY c.company_id
        ORDER BY c.created_at ASC
        """
    ).fetchall()
    reviewed_companies = db.execute(
        "SELECT * FROM Companies WHERE approval_status != 'Pending' ORDER BY approved_at DESC LIMIT 15"
    ).fetchall()
    return render_template(
        "admin/company_approvals.html",
        pending_companies=pending_companies,
        reviewed_companies=reviewed_companies,
    )


@admin_bp.route("/departments", methods=["GET", "POST"])
@role_required("admin")
def departments():
    db = get_db()
    if request.method == "POST":
        code = (request.form.get("code") or "").strip().upper()
        name = (request.form.get("name") or "").strip()
        if not code or not name:
            flash("Department code and name are required.", "danger")
        elif db.execute("SELECT 1 FROM Departments WHERE upper(code) = ? OR lower(name) = lower(?)", (code, name)).fetchone():
            flash("Department code or name already exists.", "danger")
        else:
            with transaction(db):
                db.execute("INSERT INTO Departments (code, name) VALUES (?, ?)", (code, name))
            flash(f"Department {code} added.", "success")
            return redirect(url_for("admin.departments"))

    dept_stats = db.execute("SELECT * FROM vw_department_placement_stats ORDER BY department_code").fetchall()
    return render_template("admin/departments.html", departments=dept_stats)


@admin_bp.route("/academics", methods=["GET", "POST"])
@role_required("admin")
def academics():
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "verify":
            record_id = request.form.get("record_id", type=int)
            with transaction(db):
                db.execute("UPDATE Academic_Records SET verified_by_admin = 1 WHERE record_id = ?", (record_id,))
            flash("Academic record verified.", "success")
        elif action == "save":
            student_id = request.form.get("student_id", type=int)
            semester = request.form.get("semester", type=int)
            sgpa = request.form.get("sgpa", type=float)
            cgpa = request.form.get("cgpa", type=float)
            backlogs = request.form.get("active_backlogs", type=int)
            if (
                not student_id
                or not semester
                or not (1 <= semester <= 10)
                or sgpa is None
                or not (0 <= sgpa <= 10)
                or cgpa is None
                or not (0 <= cgpa <= 10)
                or backlogs is None
                or backlogs < 0
            ):
                flash("Invalid academic record input.", "danger")
            else:
                with transaction(db):
                    db.execute(
                        """
                        INSERT INTO Academic_Records (student_id, semester, sgpa, cgpa, active_backlogs, verified_by_admin)
                        VALUES (?, ?, ?, ?, ?, 1)
                        ON CONFLICT(student_id, semester) DO UPDATE SET
                            sgpa = excluded.sgpa,
                            cgpa = excluded.cgpa,
                            active_backlogs = excluded.active_backlogs,
                            verified_by_admin = 1,
                            updated_at = datetime('now')
                        """,
                        (student_id, semester, round(sgpa, 2), round(cgpa, 2), backlogs),
                    )
                flash("Academic record saved and verified.", "success")
        return redirect(url_for("admin.academics"))

    unverified_only = request.args.get("unverified") == "1"
    sql = """
        SELECT ar.*, s.full_name AS student_name, s.enrollment_number, d.code AS dept_code
        FROM Academic_Records ar
        JOIN Students s ON s.student_id = ar.student_id
        JOIN Departments d ON d.department_id = s.department_id
    """
    if unverified_only:
        sql += " WHERE ar.verified_by_admin = 0"
    sql += " ORDER BY ar.verified_by_admin ASC, s.full_name ASC, ar.semester ASC"

    records = db.execute(sql).fetchall()
    students = db.execute("SELECT student_id, full_name, enrollment_number FROM Students ORDER BY full_name").fetchall()
    return render_template("admin/academics.html", records=records, students=students, unverified_only=unverified_only)


@admin_bp.route("/jobs", methods=["GET", "POST"])
@role_required("admin")
def jobs():
    db = get_db()
    if request.method == "POST":
        job_id = request.form.get("job_id", type=int)
        posting_status = request.form.get("posting_status")
        if job_id and posting_status in ("Open", "Closed", "Draft"):
            with transaction(db):
                db.execute(
                    "UPDATE Job_Postings SET posting_status = ?, updated_at = datetime('now') WHERE job_id = ?",
                    (posting_status, job_id),
                )
            flash(f"Job posting status updated to {posting_status}.", "success")
        return redirect(url_for("admin.jobs"))

    status_filter = (request.args.get("status") or "").strip()
    sql = """
        SELECT j.*, c.name AS company_name, r.full_name AS recruiter_name,
               COUNT(DISTINCT a.application_id) AS applicant_count
        FROM Job_Postings j
        JOIN Companies c ON c.company_id = j.company_id
        JOIN Recruiters r ON r.recruiter_id = j.recruiter_id
        LEFT JOIN Applications a ON a.job_id = j.job_id
        WHERE 1=1
    """
    params: list = []
    if status_filter in ("Open", "Closed", "Draft"):
        sql += " AND j.posting_status = ?"
        params.append(status_filter)
    elif status_filter in ("Pending", "Approved", "Rejected"):
        sql += " AND j.approval_status = ?"
        params.append(status_filter)
    sql += " GROUP BY j.job_id ORDER BY j.created_at DESC"

    job_list = db.execute(sql, params).fetchall()
    return render_template("admin/jobs.html", jobs=job_list, status_filter=status_filter)


@admin_bp.route("/jobs/approvals", methods=["GET", "POST"])
@role_required("admin")
def job_approvals():
    db = get_db()
    if request.method == "POST":
        job_id = request.form.get("job_id", type=int)
        decision = request.form.get("decision")
        job = db.execute(
            """
            SELECT j.job_id, j.title, c.name AS company_name, r.user_id AS recruiter_user_id
            FROM Job_Postings j
            JOIN Companies c ON c.company_id = j.company_id
            JOIN Recruiters r ON r.recruiter_id = j.recruiter_id
            WHERE j.job_id = ?
            """,
            (job_id,),
        ).fetchone()
        if job and decision in ("Approved", "Rejected"):
            with transaction(db):
                db.execute(
                    """
                    UPDATE Job_Postings
                    SET approval_status = ?, approved_by = ?, approved_at = datetime('now'), updated_at = datetime('now')
                    WHERE job_id = ?
                    """,
                    (decision, g.current_user["user_id"], job_id),
                )
                create_notification(
                    db,
                    job["recruiter_user_id"],
                    f"Job Posting {decision}: {job['title']}",
                    f"Your job posting '{job['title']}' has been {decision.lower()} by the Placement Office.",
                    category="job",
                    link_url=f"/recruiter/jobs/{job_id}",
                )
                if decision == "Approved":
                    notified = notify_eligible_students_for_job(db, job_id)
                else:
                    notified = 0
            flash(
                f"Job posting {decision.lower()}." + (f" Notified {notified} eligible students." if notified else ""),
                "success",
            )
        return redirect(url_for("admin.job_approvals"))

    pending_jobs = db.execute(
        """
        SELECT j.*, c.name AS company_name, r.full_name AS recruiter_name
        FROM Job_Postings j
        JOIN Companies c ON c.company_id = j.company_id
        JOIN Recruiters r ON r.recruiter_id = j.recruiter_id
        WHERE j.approval_status = 'Pending'
        ORDER BY j.created_at ASC
        """
    ).fetchall()
    return render_template("admin/job_approvals.html", pending_jobs=pending_jobs)


@admin_bp.route("/applications")
@role_required("admin")
def applications():
    db = get_db()
    status_filter = (request.args.get("status") or "").strip()
    company_id = request.args.get("company_id", type=int)
    dept_id = request.args.get("department_id", type=int)

    sql = "SELECT * FROM vw_student_application_details WHERE 1=1"
    params: list = []
    if status_filter:
        sql += " AND status = ?"
        params.append(status_filter)
    if company_id:
        sql += " AND company_id = ?"
        params.append(company_id)
    if dept_id:
        sql += " AND department_id = ?"
        params.append(dept_id)
    sql += " ORDER BY applied_at DESC"

    app_list = db.execute(sql, params).fetchall()
    companies = db.execute("SELECT company_id, name FROM Companies ORDER BY name").fetchall()
    departments = db.execute("SELECT department_id, code FROM Departments ORDER BY code").fetchall()
    return render_template(
        "admin/applications.html",
        applications=app_list,
        companies=companies,
        departments=departments,
        statuses=ALL_APPLICATION_STATUSES,
        filters={"status": status_filter, "company_id": company_id, "department_id": dept_id},
    )


@admin_bp.route("/applications/<int:app_id>", methods=["GET", "POST"])
@role_required("admin")
def application_detail(app_id: int):
    db = get_db()
    app_row = db.execute(
        "SELECT * FROM vw_student_application_details WHERE application_id = ?",
        (app_id,),
    ).fetchone()
    if not app_row:
        abort(404)

    if request.method == "POST":
        new_status = request.form.get("status") or ""
        remarks = request.form.get("remarks") or ""
        try:
            update_application_status(db, app_id, new_status, g.current_user["user_id"], remarks=remarks)
            flash(f"Application status updated to '{new_status}'.", "success")
        except ValueError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("admin.application_detail", app_id=app_id))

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
        "admin/application_detail.html",
        application=app_row,
        rounds=rounds,
        history=history,
        statuses=ALL_APPLICATION_STATUSES,
    )


@admin_bp.route("/interviews", methods=["GET", "POST"])
@role_required("admin")
def interviews():
    db = get_db()
    if request.method == "POST":
        round_id = request.form.get("round_id", type=int)
        result = (request.form.get("result") or "Pending").strip()
        feedback = (request.form.get("feedback") or "").strip() or None
        if round_id and result in ("Pending", "Cleared", "Failed", "No Show"):
            with transaction(db):
                db.execute(
                    "UPDATE Interview_Rounds SET result = ?, feedback = ?, updated_at = datetime('now') WHERE round_id = ?",
                    (result, feedback, round_id),
                )
            flash("Interview round updated.", "success")
        return redirect(url_for("admin.interviews"))

    rounds = db.execute(
        """
        SELECT ir.*, s.full_name AS student_name, s.enrollment_number,
               j.title AS job_title, c.name AS company_name, a.status AS application_status
        FROM Interview_Rounds ir
        JOIN Applications a ON a.application_id = ir.application_id
        JOIN Students s ON s.student_id = a.student_id
        JOIN Job_Postings j ON j.job_id = a.job_id
        JOIN Companies c ON c.company_id = j.company_id
        ORDER BY ir.scheduled_at DESC
        """
    ).fetchall()
    return render_template("admin/interviews.html", rounds=rounds)


@admin_bp.route("/placements", methods=["GET", "POST"])
@role_required("admin")
def placements():
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "update_offer":
            placement_id = request.form.get("placement_id", type=int)
            offer_status = request.form.get("offer_status")
            try:
                update_offer_status(db, placement_id, offer_status)
                flash("Placement offer status updated.", "success")
            except ValueError as exc:
                flash(str(exc), "danger")
        elif action == "create_from_app":
            app_id = request.form.get("application_id", type=int)
            p_date = (request.form.get("placement_date") or "").strip() or None
            try:
                with transaction(db):
                    create_placement_record_for_application(db, app_id, g.current_user["user_id"], "Offered", p_date)
                flash("Placement record created.", "success")
            except Exception as exc:
                flash(str(exc), "danger")
        return redirect(url_for("admin.placements"))

    records = db.execute(
        """
        SELECT pr.*, s.full_name AS student_name, s.enrollment_number, d.code AS dept_code,
               c.name AS company_name, j.title AS job_title, j.job_type
        FROM Placement_Records pr
        JOIN Students s ON s.student_id = pr.student_id
        JOIN Departments d ON d.department_id = s.department_id
        JOIN Companies c ON c.company_id = pr.company_id
        JOIN Job_Postings j ON j.job_id = pr.job_id
        ORDER BY pr.placement_date DESC, pr.placement_id DESC
        """
    ).fetchall()

    selected_without_record = db.execute(
        """
        SELECT a.application_id, s.full_name AS student_name, c.name AS company_name, j.title AS job_title
        FROM Applications a
        JOIN Students s ON s.student_id = a.student_id
        JOIN Job_Postings j ON j.job_id = a.job_id
        JOIN Companies c ON c.company_id = j.company_id
        LEFT JOIN Placement_Records pr ON pr.application_id = a.application_id
        WHERE a.status = 'Selected' AND pr.placement_id IS NULL
        """
    ).fetchall()
    return render_template(
        "admin/placements.html",
        records=records,
        selected_without_record=selected_without_record,
    )


@admin_bp.route("/reports")
@role_required("admin")
def reports():
    db = get_db()
    summary = get_placement_summary_stats(db)
    dept_stats = db.execute("SELECT * FROM vw_department_placement_stats ORDER BY placement_percentage DESC").fetchall()
    company_stats = db.execute("SELECT * FROM vw_company_recruitment_stats ORDER BY total_hires DESC, total_applications DESC").fetchall()
    placed_students = db.execute(
        """
        SELECT pr.*, s.full_name AS student_name, s.enrollment_number, d.code AS dept_code,
               c.name AS company_name, j.title AS job_title
        FROM Placement_Records pr
        JOIN Students s ON s.student_id = pr.student_id
        JOIN Departments d ON d.department_id = s.department_id
        JOIN Companies c ON c.company_id = pr.company_id
        JOIN Job_Postings j ON j.job_id = pr.job_id
        WHERE pr.offer_status != 'Declined'
        ORDER BY pr.package_amount DESC
        """
    ).fetchall()
    app_status_report = db.execute(
        """
        SELECT status, COUNT(*) AS total,
               ROUND(COUNT(*) * 100.0 / NULLIF((SELECT COUNT(*) FROM Applications), 0), 2) AS percentage
        FROM Applications
        GROUP BY status
        ORDER BY total DESC
        """
    ).fetchall()

    return render_template(
        "admin/reports.html",
        summary=summary,
        dept_stats=dept_stats,
        company_stats=company_stats,
        placed_students=placed_students,
        app_status_report=app_status_report,
    )


@admin_bp.route("/reports/export.csv")
@role_required("admin")
def export_reports_csv():
    db = get_db()
    rows = db.execute(
        """
        SELECT s.enrollment_number, s.full_name, d.code AS department, c.name AS company,
               j.title AS role, pr.package_amount, pr.package_currency, pr.package_period,
               pr.placement_date, pr.offer_status
        FROM Placement_Records pr
        JOIN Students s ON s.student_id = pr.student_id
        JOIN Departments d ON d.department_id = s.department_id
        JOIN Companies c ON c.company_id = pr.company_id
        JOIN Job_Postings j ON j.job_id = pr.job_id
        ORDER BY pr.placement_date DESC
        """
    ).fetchall()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Enrollment", "Student Name", "Department", "Company", "Role", "Package", "Currency", "Period", "Placement Date", "Offer Status"])
    for r in rows:
        writer.writerow([
            r["enrollment_number"],
            r["full_name"],
            r["department"],
            r["company"],
            r["role"],
            r["package_amount"],
            r["package_currency"],
            r["package_period"],
            r["placement_date"],
            r["offer_status"],
        ])

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=placera_placement_report.csv"},
    )


@admin_bp.route("/notifications", methods=["GET", "POST"])
@role_required("admin")
def notifications():
    db = get_db()
    user_id = g.current_user["user_id"]

    if request.method == "POST":
        action = request.form.get("action")
        if action == "mark_all":
            with transaction(db):
                mark_all_as_read(db, user_id)
            flash("All notifications marked as read.", "success")
        elif action == "mark_read":
            nid = request.form.get("notification_id", type=int)
            with transaction(db):
                if nid:
                    mark_as_read(db, nid, user_id)
        elif action == "broadcast":
            audience = request.form.get("audience") or "students"
            title = (request.form.get("title") or "").strip()
            message = (request.form.get("message") or "").strip()
            if not title or not message:
                flash("Broadcast title and message are required.", "danger")
            else:
                with transaction(db):
                    if audience == "students":
                        targets = db.execute("SELECT user_id FROM Users WHERE role = 'student' AND is_active = 1").fetchall()
                    elif audience == "recruiters":
                        targets = db.execute("SELECT user_id FROM Users WHERE role = 'recruiter' AND is_active = 1").fetchall()
                    else:
                        targets = db.execute("SELECT user_id FROM Users WHERE is_active = 1 AND user_id != ?", (user_id,)).fetchall()
                    for t in targets:
                        create_notification(db, t["user_id"], title, message, category="announcement")
                flash(f"Announcement sent to {len(targets)} accounts.", "success")
        return redirect(url_for("admin.notifications"))

    my_notifs = get_user_notifications(db, user_id, limit=100)
    return render_template("admin/notifications.html", notifications=my_notifs)


@admin_bp.route("/accounts", methods=["GET", "POST"])
@role_required("admin")
def accounts():
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "toggle_active":
            target_uid = request.form.get("user_id", type=int)
            if target_uid == g.current_user["user_id"]:
                flash("You cannot deactivate your own active admin session.", "warning")
            else:
                target = db.execute("SELECT is_active FROM Users WHERE user_id = ?", (target_uid,)).fetchone()
                if target:
                    with transaction(db):
                        db.execute("UPDATE Users SET is_active = ? WHERE user_id = ?", (0 if target["is_active"] else 1, target_uid))
                    flash("Account status updated.", "success")
        elif action == "create_admin":
            email = (request.form.get("email") or "").strip().lower()
            password = request.form.get("password") or ""
            if not is_valid_email(email) or len(password) < 8:
                flash("Valid email and password (min 8 chars) required.", "danger")
            elif db.execute("SELECT 1 FROM Users WHERE lower(email) = ?", (email,)).fetchone():
                flash("An account with this email already exists.", "danger")
            else:
                with transaction(db):
                    db.execute(
                        "INSERT INTO Users (email, password_hash, role, is_active) VALUES (?, ?, 'admin', 1)",
                        (email, generate_password_hash(password)),
                    )
                flash(f"Administrator account {email} created.", "success")
        return redirect(url_for("admin.accounts"))

    role_filter = (request.args.get("role") or "").strip()
    sql = """
        SELECT u.user_id, u.email, u.role, u.is_active, u.created_at, u.last_login,
               COALESCE(s.full_name, r.full_name, 'Placement Admin') AS display_name
        FROM Users u
        LEFT JOIN Students s ON s.user_id = u.user_id
        LEFT JOIN Recruiters r ON r.user_id = u.user_id
        WHERE 1=1
    """
    params: list = []
    if role_filter in ("student", "recruiter", "admin"):
        sql += " AND u.role = ?"
        params.append(role_filter)
    sql += " ORDER BY u.created_at DESC"
    users = db.execute(sql, params).fetchall()
    return render_template("admin/accounts.html", users=users, role_filter=role_filter)


@admin_bp.route("/settings", methods=["GET", "POST"])
@role_required("admin")
def settings():
    db = get_db()
    user_id = g.current_user["user_id"]

    if request.method == "POST":
        action = request.form.get("action")
        if action == "update_policy":
            college_name_val = (request.form.get("college_name") or "").strip()
            academic_cycle_val = (request.form.get("academic_cycle") or "").strip()
            if not college_name_val or not academic_cycle_val:
                flash("College / Institution Name and Placement Year / Cycle are required.", "danger")
                return redirect(url_for("admin.settings"))

            keys = ["college_name", "academic_cycle", "max_offers_per_student", "allow_placed_upgrade", "upgrade_min_multiplier"]
            with transaction(db):
                for key in keys:
                    val = (request.form.get(key) or "").strip()
                    if val:
                        db.execute(
                            """
                            INSERT INTO System_Settings (setting_key, setting_value, updated_at)
                            VALUES (?, ?, datetime('now'))
                            ON CONFLICT(setting_key) DO UPDATE SET
                                setting_value = excluded.setting_value,
                                updated_at = datetime('now')
                            """,
                            (key, val),
                        )
            flash("Institution details and placement policy settings updated.", "success")
        elif action == "change_password":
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
                flash("Admin password updated.", "success")
        return redirect(url_for("admin.settings"))

    rows = db.execute("SELECT setting_key, setting_value, description FROM System_Settings").fetchall()
    settings_map = {r["setting_key"]: r for r in rows}
    return render_template("admin/settings.html", settings_map=settings_map)
