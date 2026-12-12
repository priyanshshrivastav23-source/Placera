import os
import uuid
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
from werkzeug.utils import secure_filename

from database import get_db, transaction
from services.application import submit_application, withdraw_application
from services.auth_utils import role_required
from services.eligibility import check_student_eligibility, get_student_profile_completion
from services.notification import get_user_notifications, mark_all_as_read, mark_as_read
from services.placement import update_offer_status

student_bp = Blueprint("student", __name__, url_prefix="/student")


def _get_student_id() -> int:
    profile = g.get("current_profile")
    if not profile:
        abort(403)
    return profile["student_id"]


@student_bp.route("/dashboard")
@role_required("student")
def dashboard():
    db = get_db()
    student_id = _get_student_id()
    user_id = g.current_user["user_id"]

    completion = get_student_profile_completion(db, student_id)
    latest_acad = db.execute(
        "SELECT * FROM vw_student_latest_academics WHERE student_id = ?",
        (student_id,),
    ).fetchone()

    open_jobs = db.execute(
        """
        SELECT * FROM vw_eligible_opportunities
        WHERE application_deadline >= date('now')
        ORDER BY created_at DESC
        """
    ).fetchall()

    eligible_jobs = []
    for job in open_jobs:
        elig = check_student_eligibility(db, student_id, job["job_id"])
        if elig["eligible"] or elig["already_applied"]:
            eligible_jobs.append((job, elig))

    app_stats = db.execute(
        """
        SELECT
            COUNT(*) AS total_apps,
            SUM(CASE WHEN status IN ('Shortlisted', 'Assessment', 'Interview', 'Selected') THEN 1 ELSE 0 END) AS shortlisted_apps,
            SUM(CASE WHEN status = 'Selected' THEN 1 ELSE 0 END) AS selected_apps
        FROM Applications
        WHERE student_id = ?
        """,
        (student_id,),
    ).fetchone()

    status_breakdown = db.execute(
        """
        SELECT status, COUNT(*) AS cnt
        FROM Applications
        WHERE student_id = ?
        GROUP BY status
        ORDER BY cnt DESC
        """,
        (student_id,),
    ).fetchall()

    upcoming_interviews = db.execute(
        """
        SELECT ir.*, j.title AS job_title, c.name AS company_name, a.application_id
        FROM Interview_Rounds ir
        JOIN Applications a ON a.application_id = ir.application_id
        JOIN Job_Postings j ON j.job_id = a.job_id
        JOIN Companies c ON c.company_id = j.company_id
        WHERE a.student_id = ? AND ir.result = 'Pending'
        ORDER BY ir.scheduled_at ASC
        LIMIT 5
        """,
        (student_id,),
    ).fetchall()

    recent_apps = db.execute(
        """
        SELECT * FROM vw_student_application_details
        WHERE student_id = ?
        ORDER BY applied_at DESC
        LIMIT 5
        """,
        (student_id,),
    ).fetchall()

    recent_notifications = get_user_notifications(db, user_id, limit=5)

    return render_template(
        "student/dashboard.html",
        student=g.current_profile,
        completion=completion,
        latest_acad=latest_acad,
        total_open_jobs=len(open_jobs),
        eligible_count=sum(1 for _, e in eligible_jobs if e["eligible"]),
        app_stats=app_stats,
        status_breakdown=status_breakdown,
        recent_opportunities=open_jobs[:4],
        upcoming_interviews=upcoming_interviews,
        recent_apps=recent_apps,
        recent_notifications=recent_notifications,
    )


@student_bp.route("/profile", methods=["GET", "POST"])
@role_required("student")
def profile():
    db = get_db()
    student_id = _get_student_id()
    departments = db.execute("SELECT department_id, code, name FROM Departments ORDER BY name").fetchall()

    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        phone = (request.form.get("phone") or "").strip()
        gender = (request.form.get("gender") or "").strip() or None
        dob = (request.form.get("date_of_birth") or "").strip() or None
        address = (request.form.get("address") or "").strip() or None
        linkedin_url = (request.form.get("linkedin_url") or "").strip() or None
        github_url = (request.form.get("github_url") or "").strip() or None
        portfolio_url = (request.form.get("portfolio_url") or "").strip() or None
        bio = (request.form.get("bio") or "").strip() or None

        if not full_name or not phone:
            flash("Full name and phone number are required.", "danger")
        elif gender and gender not in ("Male", "Female", "Non-Binary", "Prefer Not to Say"):
            flash("Invalid gender selection.", "danger")
        else:
            with transaction(db):
                db.execute(
                    """
                    UPDATE Students
                    SET full_name = ?, phone = ?, gender = ?, date_of_birth = ?, address = ?,
                        linkedin_url = ?, github_url = ?, portfolio_url = ?, bio = ?,
                        updated_at = datetime('now')
                    WHERE student_id = ?
                    """,
                    (full_name, phone, gender, dob, address, linkedin_url, github_url, portfolio_url, bio, student_id),
                )
            flash("Profile updated successfully.", "success")
            return redirect(url_for("student.profile"))

    student = db.execute(
        """
        SELECT s.*, d.code AS department_code, d.name AS department_name
        FROM Students s
        JOIN Departments d ON d.department_id = s.department_id
        WHERE s.student_id = ?
        """,
        (student_id,),
    ).fetchone()
    completion = get_student_profile_completion(db, student_id)
    return render_template("student/profile.html", student=student, departments=departments, completion=completion)


@student_bp.route("/academics", methods=["GET", "POST"])
@role_required("student")
def academics():
    db = get_db()
    student_id = _get_student_id()

    if request.method == "POST":
        action = request.form.get("action") or "save"
        if action == "delete":
            record_id = request.form.get("record_id", type=int)
            with transaction(db):
                db.execute(
                    "DELETE FROM Academic_Records WHERE record_id = ? AND student_id = ?",
                    (record_id, student_id),
                )
            flash("Academic record removed.", "info")
            return redirect(url_for("student.academics"))

        semester = request.form.get("semester", type=int)
        sgpa = request.form.get("sgpa", type=float)
        cgpa = request.form.get("cgpa", type=float)
        active_backlogs = request.form.get("active_backlogs", type=int)

        if (
            semester is None
            or not (1 <= semester <= 10)
            or sgpa is None
            or not (0.0 <= sgpa <= 10.0)
            or cgpa is None
            or not (0.0 <= cgpa <= 10.0)
            or active_backlogs is None
            or active_backlogs < 0
        ):
            flash("Please provide valid semester (1-10), SGPA (0-10), CGPA (0-10), and non-negative backlogs.", "danger")
        else:
            with transaction(db):
                existing = db.execute(
                    "SELECT record_id FROM Academic_Records WHERE student_id = ? AND semester = ?",
                    (student_id, semester),
                ).fetchone()
                if existing:
                    db.execute(
                        """
                        UPDATE Academic_Records
                        SET sgpa = ?, cgpa = ?, active_backlogs = ?, verified_by_admin = 0, updated_at = datetime('now')
                        WHERE record_id = ? AND student_id = ?
                        """,
                        (round(sgpa, 2), round(cgpa, 2), active_backlogs, existing["record_id"], student_id),
                    )
                    flash(f"Semester {semester} academic record updated.", "success")
                else:
                    db.execute(
                        """
                        INSERT INTO Academic_Records (student_id, semester, sgpa, cgpa, active_backlogs, verified_by_admin)
                        VALUES (?, ?, ?, ?, ?, 0)
                        """,
                        (student_id, semester, round(sgpa, 2), round(cgpa, 2), active_backlogs),
                    )
                    flash(f"Semester {semester} academic record added.", "success")
            return redirect(url_for("student.academics"))

    records = db.execute(
        "SELECT * FROM Academic_Records WHERE student_id = ? ORDER BY semester ASC",
        (student_id,),
    ).fetchall()
    latest = db.execute("SELECT * FROM vw_student_latest_academics WHERE student_id = ?", (student_id,)).fetchone()
    return render_template("student/academics.html", records=records, latest=latest)


@student_bp.route("/skills", methods=["GET", "POST"])
@role_required("student")
def skills():
    db = get_db()
    student_id = _get_student_id()

    if request.method == "POST":
        action = request.form.get("action") or "add"
        if action == "delete":
            skill_id = request.form.get("skill_id", type=int)
            with transaction(db):
                db.execute(
                    "DELETE FROM Student_Skills WHERE student_id = ? AND skill_id = ?",
                    (student_id, skill_id),
                )
            flash("Skill removed from your profile.", "info")
            return redirect(url_for("student.skills"))

        skill_id = request.form.get("skill_id", type=int)
        custom_skill = (request.form.get("custom_skill") or "").strip()
        proficiency = (request.form.get("proficiency") or "Intermediate").strip()

        if proficiency not in ("Beginner", "Intermediate", "Advanced", "Expert"):
            flash("Invalid proficiency level.", "danger")
        elif not skill_id and not custom_skill:
            flash("Select a skill or enter a custom skill name.", "danger")
        else:
            with transaction(db):
                if custom_skill:
                    row = db.execute("SELECT skill_id FROM Skills WHERE lower(name) = lower(?)", (custom_skill,)).fetchone()
                    if row:
                        skill_id = row["skill_id"]
                    else:
                        skill_id = db.execute(
                            "INSERT INTO Skills (name, category) VALUES (?, 'Technical')",
                            (custom_skill,),
                        ).lastrowid
                db.execute(
                    """
                    INSERT INTO Student_Skills (student_id, skill_id, proficiency)
                    VALUES (?, ?, ?)
                    ON CONFLICT(student_id, skill_id) DO UPDATE SET proficiency = excluded.proficiency
                    """,
                    (student_id, skill_id, proficiency),
                )
            flash("Skill saved successfully.", "success")
            return redirect(url_for("student.skills"))

    my_skills = db.execute(
        """
        SELECT s.skill_id, s.name, s.category, ss.proficiency
        FROM Student_Skills ss
        JOIN Skills s ON s.skill_id = ss.skill_id
        WHERE ss.student_id = ?
        ORDER BY s.name
        """,
        (student_id,),
    ).fetchall()
    all_skills = db.execute("SELECT skill_id, name, category FROM Skills ORDER BY name").fetchall()
    return render_template("student/skills.html", my_skills=my_skills, all_skills=all_skills)


@student_bp.route("/projects", methods=["GET", "POST"])
@role_required("student")
def projects():
    db = get_db()
    student_id = _get_student_id()

    if request.method == "POST":
        action = request.form.get("action") or "add"
        if action == "delete":
            project_id = request.form.get("project_id", type=int)
            with transaction(db):
                db.execute("DELETE FROM Projects WHERE project_id = ? AND student_id = ?", (project_id, student_id))
            flash("Project deleted.", "info")
            return redirect(url_for("student.projects"))

        title = (request.form.get("title") or "").strip()
        description = (request.form.get("description") or "").strip()
        tech_stack = (request.form.get("tech_stack") or "").strip()
        project_url = (request.form.get("project_url") or "").strip() or None
        start_date = (request.form.get("start_date") or "").strip() or None
        end_date = (request.form.get("end_date") or "").strip() or None

        if not title or not description or not tech_stack:
            flash("Title, description, and tech stack are required.", "danger")
        else:
            with transaction(db):
                db.execute(
                    """
                    INSERT INTO Projects (student_id, title, description, tech_stack, project_url, start_date, end_date)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (student_id, title, description, tech_stack, project_url, start_date, end_date),
                )
            flash("Project added to your portfolio.", "success")
            return redirect(url_for("student.projects"))

    project_list = db.execute(
        "SELECT * FROM Projects WHERE student_id = ? ORDER BY project_id DESC",
        (student_id,),
    ).fetchall()
    return render_template("student/projects.html", projects=project_list)


@student_bp.route("/certifications", methods=["GET", "POST"])
@role_required("student")
def certifications():
    db = get_db()
    student_id = _get_student_id()

    if request.method == "POST":
        action = request.form.get("action") or "add"
        if action == "delete":
            cert_id = request.form.get("certification_id", type=int)
            with transaction(db):
                db.execute(
                    "DELETE FROM Certifications WHERE certification_id = ? AND student_id = ?",
                    (cert_id, student_id),
                )
            flash("Certification deleted.", "info")
            return redirect(url_for("student.certifications"))

        name = (request.form.get("name") or "").strip()
        issuing_org = (request.form.get("issuing_organization") or "").strip()
        issue_date = (request.form.get("issue_date") or "").strip()
        expiry_date = (request.form.get("expiry_date") or "").strip() or None
        credential_id = (request.form.get("credential_id") or "").strip() or None
        credential_url = (request.form.get("credential_url") or "").strip() or None

        if not name or not issuing_org or not issue_date:
            flash("Certification name, issuing organization, and issue date are required.", "danger")
        else:
            with transaction(db):
                db.execute(
                    """
                    INSERT INTO Certifications (
                        student_id, name, issuing_organization, issue_date, expiry_date, credential_id, credential_url
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (student_id, name, issuing_org, issue_date, expiry_date, credential_id, credential_url),
                )
            flash("Certification added.", "success")
            return redirect(url_for("student.certifications"))

    certs = db.execute(
        "SELECT * FROM Certifications WHERE student_id = ? ORDER BY issue_date DESC",
        (student_id,),
    ).fetchall()
    return render_template("student/certifications.html", certifications=certs)


@student_bp.route("/resumes", methods=["GET", "POST"])
@role_required("student")
def resumes():
    db = get_db()
    student_id = _get_student_id()

    if request.method == "POST":
        action = request.form.get("action") or "upload"
        if action == "set_default":
            resume_id = request.form.get("resume_id", type=int)
            with transaction(db):
                cur = db.execute(
                    "UPDATE Resumes SET is_default = 1 WHERE resume_id = ? AND student_id = ?",
                    (resume_id, student_id),
                )
                if cur.rowcount == 0:
                    flash("Resume not found.", "danger")
                else:
                    flash("Default resume updated.", "success")
            return redirect(url_for("student.resumes"))

        if action == "delete":
            resume_id = request.form.get("resume_id", type=int)
            used = db.execute("SELECT 1 FROM Applications WHERE resume_id = ?", (resume_id,)).fetchone()
            if used:
                flash("This resume is attached to an existing application and cannot be deleted.", "warning")
                return redirect(url_for("student.resumes"))

            row = db.execute(
                "SELECT stored_filename FROM Resumes WHERE resume_id = ? AND student_id = ?",
                (resume_id, student_id),
            ).fetchone()
            if not row:
                flash("Resume not found.", "danger")
                return redirect(url_for("student.resumes"))

            with transaction(db):
                db.execute("DELETE FROM Resumes WHERE resume_id = ? AND student_id = ?", (resume_id, student_id))
            file_path = Path(current_app.config["UPLOAD_FOLDER"]) / row["stored_filename"]
            if file_path.exists():
                file_path.unlink()
            flash("Resume deleted.", "info")
            return redirect(url_for("student.resumes"))

        title = (request.form.get("title") or "").strip()
        is_default = 1 if request.form.get("is_default") == "on" else 0
        uploaded_file = request.files.get("resume_file")

        if not title:
            flash("Please enter a resume title (e.g., Software Engineering Resume).", "danger")
            return redirect(url_for("student.resumes"))
        if not uploaded_file or not uploaded_file.filename:
            flash("Please select a PDF file to upload.", "danger")
            return redirect(url_for("student.resumes"))

        original_name = secure_filename(uploaded_file.filename)
        if not original_name.lower().endswith(".pdf"):
            flash("Only PDF files are permitted for resume uploads.", "danger")
            return redirect(url_for("student.resumes"))

        file_bytes = uploaded_file.read()
        if not file_bytes.startswith(b"%PDF-"):
            flash("Invalid file content: uploaded file must be a valid PDF document.", "danger")
            return redirect(url_for("student.resumes"))
        if len(file_bytes) == 0 or len(file_bytes) > current_app.config["MAX_CONTENT_LENGTH"]:
            flash("Resume file size must be between 1 byte and 5 MB.", "danger")
            return redirect(url_for("student.resumes"))

        upload_dir = Path(current_app.config["UPLOAD_FOLDER"])
        upload_dir.mkdir(parents=True, exist_ok=True)
        stored_name = f"stu_{student_id}_{uuid.uuid4().hex[:12]}.pdf"
        dest = upload_dir / stored_name
        dest.write_bytes(file_bytes)

        existing_count = db.execute("SELECT COUNT(*) FROM Resumes WHERE student_id = ?", (student_id,)).fetchone()[0]
        if existing_count == 0:
            is_default = 1

        try:
            with transaction(db):
                db.execute(
                    """
                    INSERT INTO Resumes (student_id, title, file_name, stored_filename, file_path, file_size_bytes, is_default)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (student_id, title, original_name, stored_name, stored_name, len(file_bytes), is_default),
                )
        except Exception:
            if dest.exists():
                dest.unlink()
            raise

        flash("Resume uploaded successfully.", "success")
        return redirect(url_for("student.resumes"))

    resume_list = db.execute(
        "SELECT * FROM Resumes WHERE student_id = ? ORDER BY is_default DESC, uploaded_at DESC",
        (student_id,),
    ).fetchall()
    return render_template("student/resumes.html", resumes=resume_list)


@student_bp.route("/resumes/<int:resume_id>/download")
@role_required("student")
def download_resume(resume_id: int):
    db = get_db()
    student_id = _get_student_id()
    resume = db.execute(
        "SELECT * FROM Resumes WHERE resume_id = ? AND student_id = ?",
        (resume_id, student_id),
    ).fetchone()
    if not resume:
        abort(403)
    return send_from_directory(
        current_app.config["UPLOAD_FOLDER"],
        resume["stored_filename"],
        as_attachment=request.args.get("download") == "1",
        download_name=resume["file_name"],
        mimetype="application/pdf",
    )


@student_bp.route("/opportunities")
@role_required("student")
def opportunities():
    db = get_db()
    student_id = _get_student_id()

    q = (request.args.get("q") or "").strip()
    job_type = (request.args.get("job_type") or "").strip()
    eligible_only = request.args.get("eligible_only") == "1"

    sql = "SELECT * FROM vw_eligible_opportunities WHERE 1=1"
    params: list = []
    if q:
        sql += " AND (lower(title) LIKE ? OR lower(company_name) LIKE ? OR lower(location) LIKE ?)"
        like_q = f"%{q.lower()}%"
        params.extend([like_q, like_q, like_q])
    if job_type in ("Full-time", "Internship", "Part-time"):
        sql += " AND job_type = ?"
        params.append(job_type)
    sql += " ORDER BY application_deadline ASC, created_at DESC"

    jobs = db.execute(sql, params).fetchall()
    items = []
    for job in jobs:
        elig = check_student_eligibility(db, student_id, job["job_id"])
        if eligible_only and not elig["eligible"]:
            continue
        branches = db.execute(
            """
            SELECT d.code FROM Job_Eligible_Branches jeb
            JOIN Departments d ON d.department_id = jeb.department_id
            WHERE jeb.job_id = ? ORDER BY d.code
            """,
            (job["job_id"],),
        ).fetchall()
        items.append({"job": job, "eligibility": elig, "branches": [b["code"] for b in branches]})

    return render_template(
        "student/opportunities.html",
        items=items,
        q=q,
        job_type=job_type,
        eligible_only=eligible_only,
    )


@student_bp.route("/opportunities/<int:job_id>", methods=["GET", "POST"])
@role_required("student")
def opportunity_detail(job_id: int):
    db = get_db()
    student_id = _get_student_id()

    job = db.execute(
        """
        SELECT j.*, c.name AS company_name, c.industry AS company_industry,
               c.location AS company_location, c.website AS company_website,
               c.description AS company_description, c.approval_status AS company_approval_status
        FROM Job_Postings j
        JOIN Companies c ON c.company_id = j.company_id
        WHERE j.job_id = ?
        """,
        (job_id,),
    ).fetchone()
    if not job or job["approval_status"] != "Approved" or job["company_approval_status"] != "Approved":
        abort(404)

    if request.method == "POST":
        resume_id = request.form.get("resume_id", type=int)
        cover_note = request.form.get("cover_note")
        if not resume_id:
            flash("Please upload or select a PDF resume before applying.", "danger")
            return redirect(url_for("student.opportunity_detail", job_id=job_id))
        try:
            app_id = submit_application(
                db,
                student_id=student_id,
                job_id=job_id,
                resume_id=resume_id,
                cover_note=cover_note,
                actor_user_id=g.current_user["user_id"],
            )
            flash("Application submitted successfully!", "success")
            return redirect(url_for("student.application_detail", app_id=app_id))
        except ValueError as exc:
            flash(str(exc), "danger")
            return redirect(url_for("student.opportunity_detail", job_id=job_id))

    eligibility = check_student_eligibility(db, student_id, job_id)
    branches = db.execute(
        """
        SELECT d.code, d.name FROM Job_Eligible_Branches jeb
        JOIN Departments d ON d.department_id = jeb.department_id
        WHERE jeb.job_id = ? ORDER BY d.code
        """,
        (job_id,),
    ).fetchall()
    skills = db.execute(
        """
        SELECT s.name, jrs.is_mandatory FROM Job_Required_Skills jrs
        JOIN Skills s ON s.skill_id = jrs.skill_id
        WHERE jrs.job_id = ? ORDER BY jrs.is_mandatory DESC, s.name
        """,
        (job_id,),
    ).fetchall()
    resumes = db.execute(
        "SELECT * FROM Resumes WHERE student_id = ? ORDER BY is_default DESC, uploaded_at DESC",
        (student_id,),
    ).fetchall()

    return render_template(
        "student/opportunity_detail.html",
        job=job,
        eligibility=eligibility,
        branches=branches,
        skills=skills,
        resumes=resumes,
    )


@student_bp.route("/applications")
@role_required("student")
def applications():
    db = get_db()
    student_id = _get_student_id()
    status_filter = (request.args.get("status") or "").strip()

    sql = "SELECT * FROM vw_student_application_details WHERE student_id = ?"
    params: list = [student_id]
    if status_filter:
        sql += " AND status = ?"
        params.append(status_filter)
    sql += " ORDER BY applied_at DESC"

    apps = db.execute(sql, params).fetchall()
    return render_template("student/applications.html", applications=apps, status_filter=status_filter)


@student_bp.route("/applications/<int:app_id>", methods=["GET", "POST"])
@role_required("student")
def application_detail(app_id: int):
    db = get_db()
    student_id = _get_student_id()

    app_row = db.execute(
        "SELECT * FROM vw_student_application_details WHERE application_id = ? AND student_id = ?",
        (app_id, student_id),
    ).fetchone()
    if not app_row:
        abort(404)

    if request.method == "POST" and request.form.get("action") == "withdraw":
        try:
            withdraw_application(db, app_id, student_id, g.current_user["user_id"])
            flash("Application withdrawn.", "info")
        except ValueError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("student.application_detail", app_id=app_id))

    history = db.execute(
        """
        SELECT h.*, u.email AS changed_by_email, u.role AS changed_by_role
        FROM Application_Status_History h
        LEFT JOIN Users u ON u.user_id = h.changed_by
        WHERE h.application_id = ?
        ORDER BY h.changed_at ASC, h.history_id ASC
        """,
        (app_id,),
    ).fetchall()
    rounds = db.execute(
        "SELECT * FROM Interview_Rounds WHERE application_id = ? ORDER BY round_number ASC",
        (app_id,),
    ).fetchall()

    return render_template(
        "student/application_detail.html",
        application=app_row,
        history=history,
        rounds=rounds,
    )


@student_bp.route("/interviews")
@role_required("student")
def interviews():
    db = get_db()
    student_id = _get_student_id()
    rounds = db.execute(
        """
        SELECT ir.*, a.application_id, a.status AS application_status,
               j.title AS job_title, c.name AS company_name
        FROM Interview_Rounds ir
        JOIN Applications a ON a.application_id = ir.application_id
        JOIN Job_Postings j ON j.job_id = a.job_id
        JOIN Companies c ON c.company_id = j.company_id
        WHERE a.student_id = ?
        ORDER BY ir.scheduled_at DESC
        """,
        (student_id,),
    ).fetchall()
    return render_template("student/interviews.html", rounds=rounds)


@student_bp.route("/notifications", methods=["GET", "POST"])
@role_required("student")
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
        return redirect(url_for("student.notifications"))

    unread_only = request.args.get("filter") == "unread"
    notifs = get_user_notifications(db, user_id, unread_only=unread_only, limit=100)
    return render_template("student/notifications.html", notifications=notifs, unread_only=unread_only)


@student_bp.route("/placement-history", methods=["GET", "POST"])
@role_required("student")
def placement_history():
    db = get_db()
    student_id = _get_student_id()

    if request.method == "POST":
        placement_id = request.form.get("placement_id", type=int)
        offer_status = request.form.get("offer_status")
        try:
            update_offer_status(db, placement_id, offer_status, student_id=student_id)
            flash(f"Offer marked as {offer_status}.", "success")
        except ValueError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("student.placement_history"))

    placements = db.execute(
        """
        SELECT pr.*, c.name AS company_name, c.location AS company_location,
               j.title AS job_title, j.job_type
        FROM Placement_Records pr
        JOIN Companies c ON c.company_id = pr.company_id
        JOIN Job_Postings j ON j.job_id = pr.job_id
        WHERE pr.student_id = ?
        ORDER BY pr.placement_date DESC
        """,
        (student_id,),
    ).fetchall()

    stats = db.execute(
        """
        SELECT
            COUNT(*) AS total_applications,
            SUM(CASE WHEN status = 'Selected' THEN 1 ELSE 0 END) AS selections,
            SUM(CASE WHEN status = 'Rejected' THEN 1 ELSE 0 END) AS rejections,
            SUM(CASE WHEN status IN ('Applied', 'Under Review', 'Shortlisted', 'Assessment', 'Interview', 'On Hold') THEN 1 ELSE 0 END) AS active_apps
        FROM Applications
        WHERE student_id = ?
        """,
        (student_id,),
    ).fetchone()

    return render_template("student/placement_history.html", placements=placements, stats=stats)


@student_bp.route("/settings", methods=["GET", "POST"])
@role_required("student")
def settings():
    db = get_db()
    user_id = g.current_user["user_id"]
    student_id = _get_student_id()

    if request.method == "POST":
        action = request.form.get("action")
        if action == "change_password":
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
            return redirect(url_for("student.settings"))

        elif action == "toggle_opt_out":
            opt_out = request.form.get("opt_out") == "1"
            with transaction(db):
                has_active_offer = db.execute(
                    "SELECT COUNT(*) FROM Placement_Records WHERE student_id = ? AND offer_status != 'Declined'",
                    (student_id,),
                ).fetchone()[0]
                if opt_out and has_active_offer > 0:
                    flash("You have active placement offers; contact the Placement Office to opt out.", "warning")
                else:
                    new_status = "Opted Out" if opt_out else ("Placed" if has_active_offer > 0 else "Unplaced")
                    db.execute(
                        "UPDATE Students SET placement_status = ?, updated_at = datetime('now') WHERE student_id = ?",
                        (new_status, student_id),
                    )
                    flash(f"Placement participation updated to '{new_status}'.", "success")
            return redirect(url_for("student.settings"))

    return render_template("student/settings.html", student=g.current_profile)
