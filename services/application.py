import sqlite3
from database import transaction
from services.eligibility import check_student_eligibility
from services.notification import create_notification
from services.placement import create_placement_record_for_application

ALL_APPLICATION_STATUSES = [
    "Applied",
    "Under Review",
    "Shortlisted",
    "Assessment",
    "Interview",
    "Selected",
    "Rejected",
    "Withdrawn",
    "On Hold",
]

VALID_STATUS_TRANSITIONS: dict[str, set[str]] = {
    "Applied": {"Under Review", "Shortlisted", "Assessment", "Interview", "Rejected", "Withdrawn", "On Hold"},
    "Under Review": {"Shortlisted", "Assessment", "Interview", "Selected", "Rejected", "Withdrawn", "On Hold"},
    "Shortlisted": {"Assessment", "Interview", "Selected", "Rejected", "Withdrawn", "On Hold"},
    "Assessment": {"Shortlisted", "Interview", "Selected", "Rejected", "Withdrawn", "On Hold"},
    "Interview": {"Assessment", "Selected", "Rejected", "Withdrawn", "On Hold"},
    "On Hold": {"Under Review", "Shortlisted", "Assessment", "Interview", "Selected", "Rejected", "Withdrawn"},
    "Selected": {"Rejected", "Withdrawn"},
    "Rejected": {"Under Review", "Shortlisted"},
    "Withdrawn": set(),
}


def submit_application(
    conn: sqlite3.Connection,
    student_id: int,
    job_id: int,
    resume_id: int,
    cover_note: str | None,
    actor_user_id: int,
) -> int:
    """
    Submit a student job application inside an explicit SQLite transaction.
    Revalidates eligibility, resume ownership, and duplicate applications.
    """
    with transaction(conn):
        elig = check_student_eligibility(conn, student_id, job_id)
        if not elig["eligible"]:
            raise ValueError("; ".join(elig["reasons"]))

        resume = conn.execute(
            "SELECT resume_id, student_id FROM Resumes WHERE resume_id = ?",
            (resume_id,),
        ).fetchone()
        if not resume or resume["student_id"] != student_id:
            raise ValueError("Selected resume does not belong to your account.")

        cur = conn.execute(
            """
            INSERT INTO Applications (job_id, student_id, resume_id, cover_note, status)
            VALUES (?, ?, ?, ?, 'Applied')
            """,
            (job_id, student_id, resume_id, (cover_note or "").strip() or None),
        )
        app_id = cur.lastrowid

        # Enrich the trigger-inserted initial history row with actor_user_id
        conn.execute(
            """
            UPDATE Application_Status_History
            SET changed_by = ?, remarks = 'Submitted by student'
            WHERE history_id = (
                SELECT MAX(history_id) FROM Application_Status_History WHERE application_id = ?
            )
            """,
            (actor_user_id, app_id),
        )

        info = conn.execute(
            """
            SELECT s.full_name, s.user_id AS student_user_id,
                   j.title AS job_title, c.name AS company_name,
                   r.user_id AS recruiter_user_id
            FROM Students s
            JOIN Job_Postings j ON j.job_id = ?
            JOIN Companies c ON c.company_id = j.company_id
            JOIN Recruiters r ON r.recruiter_id = j.recruiter_id
            WHERE s.student_id = ?
            """,
            (job_id, student_id),
        ).fetchone()

        if info:
            create_notification(
                conn,
                info["student_user_id"],
                f"Application Submitted: {info['company_name']}",
                f"Your application for {info['job_title']} has been submitted successfully.",
                category="application",
                link_url=f"/student/applications/{app_id}",
            )
            create_notification(
                conn,
                info["recruiter_user_id"],
                f"New Applicant: {info['job_title']}",
                f"{info['full_name']} applied for {info['job_title']}.",
                category="application",
                link_url=f"/recruiter/applicants/{app_id}",
            )
        return app_id


def update_application_status(
    conn: sqlite3.Connection,
    application_id: int,
    new_status: str,
    actor_user_id: int,
    remarks: str | None = None,
) -> None:
    """
    Transition an application to a new valid status inside a transaction.
    Trigger creates the Application_Status_History row; this function enriches
    actor & remarks, creates placement record on 'Selected', and notifies student.
    """
    if new_status not in ALL_APPLICATION_STATUSES:
        raise ValueError("Invalid application status.")

    with transaction(conn):
        app_row = conn.execute(
            """
            SELECT a.application_id, a.status, a.student_id, a.job_id,
                   s.user_id AS student_user_id, j.title AS job_title, c.name AS company_name
            FROM Applications a
            JOIN Students s ON s.student_id = a.student_id
            JOIN Job_Postings j ON j.job_id = a.job_id
            JOIN Companies c ON c.company_id = j.company_id
            WHERE a.application_id = ?
            """,
            (application_id,),
        ).fetchone()
        if not app_row:
            raise ValueError("Application not found.")

        old_status = app_row["status"]
        if old_status == new_status:
            return

        allowed = VALID_STATUS_TRANSITIONS.get(old_status, set())
        if new_status not in allowed:
            raise ValueError(f"Cannot transition application from '{old_status}' to '{new_status}'.")

        conn.execute(
            "UPDATE Applications SET status = ?, updated_at = datetime('now') WHERE application_id = ?",
            (new_status, application_id),
        )

        clean_remarks = (remarks or "").strip() or f"Moved from {old_status} to {new_status}"
        conn.execute(
            """
            UPDATE Application_Status_History
            SET changed_by = ?, remarks = ?
            WHERE history_id = (
                SELECT MAX(history_id) FROM Application_Status_History WHERE application_id = ?
            )
            """,
            (actor_user_id, clean_remarks, application_id),
        )

        if new_status == "Selected":
            create_placement_record_for_application(
                conn,
                application_id=application_id,
                recorded_by=actor_user_id,
                offer_status="Offered",
            )

        category = "placement" if new_status == "Selected" else "application"
        create_notification(
            conn,
            app_row["student_user_id"],
            f"Application Update: {app_row['company_name']}",
            f"Your application for {app_row['job_title']} is now '{new_status}'.",
            category=category,
            link_url=f"/student/applications/{application_id}",
        )


def withdraw_application(
    conn: sqlite3.Connection,
    application_id: int,
    student_id: int,
    actor_user_id: int,
) -> None:
    """Allow a student to withdraw an active application."""
    row = conn.execute(
        "SELECT student_id, status FROM Applications WHERE application_id = ?",
        (application_id,),
    ).fetchone()
    if not row or row["student_id"] != student_id:
        raise ValueError("Application not found.")
    if row["status"] in ("Selected", "Withdrawn"):
        raise ValueError(f"Applications in '{row['status']}' state cannot be withdrawn.")
    update_application_status(
        conn,
        application_id,
        "Withdrawn",
        actor_user_id,
        remarks="Withdrawn by student",
    )
