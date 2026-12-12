import sqlite3
from datetime import datetime


def _get_setting(conn: sqlite3.Connection, key: str, default: str) -> str:
    row = conn.execute(
        "SELECT setting_value FROM System_Settings WHERE setting_key = ?",
        (key,),
    ).fetchone()
    return row["setting_value"] if row else default


def check_student_eligibility(conn: sqlite3.Connection, student_id: int, job_id: int) -> dict:
    """
    Evaluate backend placement eligibility for a student against a job posting.
    Explicitly checks job status, deadline, eligible branches (never treats empty as all),
    latest semester CGPA, active backlogs, placement policy, and duplicate applications.
    """
    student = conn.execute(
        """
        SELECT s.student_id, s.department_id, s.placement_status,
               d.code AS dept_code, d.name AS dept_name,
               la.latest_semester, la.latest_cgpa, la.latest_backlogs
        FROM Students s
        JOIN Departments d ON d.department_id = s.department_id
        LEFT JOIN vw_student_latest_academics la ON la.student_id = s.student_id
        WHERE s.student_id = ?
        """,
        (student_id,),
    ).fetchone()

    job = conn.execute(
        """
        SELECT j.*, c.name AS company_name, c.approval_status AS company_approval_status
        FROM Job_Postings j
        JOIN Companies c ON c.company_id = j.company_id
        WHERE j.job_id = ?
        """,
        (job_id,),
    ).fetchone()

    if not student or not job:
        return {
            "eligible": False,
            "reasons": ["Student profile or job posting could not be found."],
            "checks": {},
            "already_applied": False,
        }

    reasons: list[str] = []
    checks: dict[str, bool] = {}

    # 1. Job & Company approval/open status
    is_open = (
        job["company_approval_status"] == "Approved"
        and job["approval_status"] == "Approved"
        and job["posting_status"] == "Open"
    )
    checks["posting_status"] = is_open
    if not is_open:
        reasons.append("This opportunity is not currently approved and open for applications.")

    # 2. Deadline check
    today_str = datetime.now().date().isoformat()
    deadline_ok = bool(job["application_deadline"] and job["application_deadline"] >= today_str)
    checks["deadline"] = deadline_ok
    if not deadline_ok:
        reasons.append(f"Application deadline ({job['application_deadline']}) has passed.")

    # 3. Eligible branches (explicitly defined; empty branch list means none eligible)
    branch_rows = conn.execute(
        "SELECT department_id FROM Job_Eligible_Branches WHERE job_id = ?",
        (job_id,),
    ).fetchall()
    eligible_dept_ids = {r["department_id"] for r in branch_rows}
    if not eligible_dept_ids:
        dept_ok = False
        reasons.append("No eligible departments are configured for this job posting.")
    else:
        dept_ok = student["department_id"] in eligible_dept_ids
        if not dept_ok:
            reasons.append(f"Department {student['dept_code']} is not in the eligible branches list.")
    checks["department"] = dept_ok

    # 4. Academic record presence, CGPA, and backlogs
    has_academics = student["latest_semester"] is not None
    current_cgpa = float(student["latest_cgpa"]) if has_academics else 0.0
    active_backlogs = int(student["latest_backlogs"]) if has_academics else 0

    if not has_academics:
        cgpa_ok = False
        backlogs_ok = False
        reasons.append("No semester academic records found. Add your latest academic record first.")
    else:
        cgpa_ok = current_cgpa >= float(job["min_cgpa"])
        if not cgpa_ok:
            reasons.append(
                f"Latest CGPA ({current_cgpa:.2f}) is below the minimum requirement ({float(job['min_cgpa']):.2f})."
            )
        backlogs_ok = active_backlogs <= int(job["max_backlogs"])
        if not backlogs_ok:
            reasons.append(
                f"Active backlogs ({active_backlogs}) exceed maximum allowed ({int(job['max_backlogs'])})."
            )
    checks["cgpa"] = cgpa_ok
    checks["backlogs"] = backlogs_ok

    # 5. Placement policy check
    policy_ok = True
    if student["placement_status"] == "Opted Out":
        policy_ok = False
        reasons.append("You have opted out of campus placements in your settings.")
    else:
        active_offers = conn.execute(
            """
            SELECT pr.package_amount, pr.package_currency, pr.package_period
            FROM Placement_Records pr
            WHERE pr.student_id = ? AND pr.offer_status != 'Declined'
            """,
            (student_id,),
        ).fetchall()
        max_offers = int(_get_setting(conn, "max_offers_per_student", "2"))
        if len(active_offers) >= max_offers:
            policy_ok = False
            reasons.append(f"Maximum placement offers limit ({max_offers}) reached.")
        elif len(active_offers) > 0 and job["job_type"] == "Full-time":
            allow_upgrade = _get_setting(conn, "allow_placed_upgrade", "1") == "1"
            if not allow_upgrade:
                policy_ok = False
                reasons.append("College placement policy restricts already-placed students from full-time applications.")
            elif job["compensation_period"] == "Per Annum":
                multiplier = float(_get_setting(conn, "upgrade_min_multiplier", "1.3"))
                annual_offers = [
                    float(o["package_amount"])
                    for o in active_offers
                    if o["package_period"] == "Per Annum" and o["package_currency"] == job["compensation_currency"]
                ]
                if annual_offers:
                    highest_existing = max(annual_offers)
                    required_pkg = highest_existing * multiplier
                    if float(job["compensation_amount"]) < required_pkg:
                        policy_ok = False
                        reasons.append(
                            f"Upgrade policy requires at least {multiplier:.1f}x of existing package ({job['compensation_currency']} {required_pkg:,.0f} Per Annum)."
                        )
    checks["placement_policy"] = policy_ok

    # 6. Duplicate application check
    existing_app = conn.execute(
        "SELECT application_id, status FROM Applications WHERE job_id = ? AND student_id = ?",
        (job_id, student_id),
    ).fetchone()
    already_applied = existing_app is not None
    checks["not_already_applied"] = not already_applied
    if already_applied:
        reasons.append(f"You have already applied to this posting (Current status: {existing_app['status']}).")

    return {
        "eligible": len(reasons) == 0,
        "reasons": reasons,
        "checks": checks,
        "student_cgpa": current_cgpa if has_academics else None,
        "student_backlogs": active_backlogs if has_academics else None,
        "student_department_code": student["dept_code"],
        "already_applied": already_applied,
        "existing_application_id": existing_app["application_id"] if existing_app else None,
        "existing_application_status": existing_app["status"] if existing_app else None,
    }


def get_student_profile_completion(conn: sqlite3.Connection, student_id: int) -> dict:
    """Compute student profile completion percentage based on actual database records."""
    st = conn.execute(
        "SELECT phone, gender, date_of_birth, address, linkedin_url, github_url, bio FROM Students WHERE student_id = ?",
        (student_id,),
    ).fetchone()
    if not st:
        return {"percentage": 0, "completed": [], "missing": []}

    acad_cnt = conn.execute("SELECT COUNT(*) FROM Academic_Records WHERE student_id = ?", (student_id,)).fetchone()[0]
    skill_cnt = conn.execute("SELECT COUNT(*) FROM Student_Skills WHERE student_id = ?", (student_id,)).fetchone()[0]
    proj_cnt = conn.execute("SELECT COUNT(*) FROM Projects WHERE student_id = ?", (student_id,)).fetchone()[0]
    cert_cnt = conn.execute("SELECT COUNT(*) FROM Certifications WHERE student_id = ?", (student_id,)).fetchone()[0]
    resume_cnt = conn.execute("SELECT COUNT(*) FROM Resumes WHERE student_id = ?", (student_id,)).fetchone()[0]

    criteria = [
        ("Basic contact & bio", bool(st["phone"] and st["bio"])),
        ("Personal & social links", bool(st["linkedin_url"] or st["github_url"])),
        ("Academic record", acad_cnt > 0),
        ("Skills (at least 1)", skill_cnt > 0),
        ("Projects (at least 1)", proj_cnt > 0),
        ("Certifications (at least 1)", cert_cnt > 0),
        ("PDF Resume uploaded", resume_cnt > 0),
    ]
    completed = [label for label, ok in criteria if ok]
    missing = [label for label, ok in criteria if not ok]
    pct = int(round((len(completed) / len(criteria)) * 100))
    return {"percentage": pct, "completed": completed, "missing": missing}
