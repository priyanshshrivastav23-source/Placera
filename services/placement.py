import sqlite3
from datetime import datetime
from database import transaction


def create_placement_record_for_application(
    conn: sqlite3.Connection,
    application_id: int,
    recorded_by: int | None,
    offer_status: str = "Offered",
    placement_date: str | None = None,
) -> int:
    """
    Create a placement record for a Selected application if one does not already exist.
    Database triggers validate status='Selected' and mark student as Placed.
    """
    existing = conn.execute(
        "SELECT placement_id FROM Placement_Records WHERE application_id = ?",
        (application_id,),
    ).fetchone()
    if existing:
        return existing["placement_id"]

    app_info = conn.execute(
        """
        SELECT a.application_id, a.student_id, a.job_id, a.status,
               j.company_id, j.compensation_amount, j.compensation_currency, j.compensation_period
        FROM Applications a
        JOIN Job_Postings j ON j.job_id = a.job_id
        WHERE a.application_id = ?
        """,
        (application_id,),
    ).fetchone()
    if not app_info:
        raise ValueError("Application not found.")
    if app_info["status"] != "Selected":
        raise ValueError("Placement record can only be created for a Selected application.")

    p_date = placement_date or datetime.now().date().isoformat()
    cur = conn.execute(
        """
        INSERT INTO Placement_Records (
            application_id, student_id, company_id, job_id,
            package_amount, package_currency, package_period,
            placement_date, offer_status, recorded_by
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            app_info["application_id"],
            app_info["student_id"],
            app_info["company_id"],
            app_info["job_id"],
            app_info["compensation_amount"],
            app_info["compensation_currency"],
            app_info["compensation_period"],
            p_date,
            offer_status,
            recorded_by,
        ),
    )
    return cur.lastrowid


def update_offer_status(
    conn: sqlite3.Connection,
    placement_id: int,
    new_offer_status: str,
    student_id: int | None = None,
) -> None:
    """Update offer_status ('Offered', 'Accepted', 'Declined') and sync Students.placement_status."""
    if new_offer_status not in ("Offered", "Accepted", "Declined"):
        raise ValueError("Invalid offer status.")

    with transaction(conn):
        rec = conn.execute(
            "SELECT placement_id, student_id FROM Placement_Records WHERE placement_id = ?",
            (placement_id,),
        ).fetchone()
        if not rec:
            raise ValueError("Placement record not found.")
        if student_id is not None and rec["student_id"] != student_id:
            raise ValueError("Unauthorized placement record access.")

        conn.execute(
            "UPDATE Placement_Records SET offer_status = ? WHERE placement_id = ?",
            (new_offer_status, placement_id),
        )

        active_count = conn.execute(
            "SELECT COUNT(*) FROM Placement_Records WHERE student_id = ? AND offer_status != 'Declined'",
            (rec["student_id"],),
        ).fetchone()[0]
        new_student_status = "Placed" if active_count > 0 else "Unplaced"
        conn.execute(
            """
            UPDATE Students
            SET placement_status = CASE WHEN placement_status = 'Opted Out' THEN 'Opted Out' ELSE ? END,
                updated_at = datetime('now')
            WHERE student_id = ?
            """,
            (new_student_status, rec["student_id"]),
        )


def get_placement_summary_stats(conn: sqlite3.Connection) -> dict:
    """Aggregate campus-wide placement statistics via raw SQL queries."""
    counts = conn.execute(
        """
        SELECT
            (SELECT COUNT(*) FROM Students) AS total_students,
            (SELECT COUNT(*) FROM Students WHERE placement_status = 'Placed') AS placed_students,
            (SELECT COUNT(*) FROM Recruiters) AS total_recruiters,
            (SELECT COUNT(*) FROM Companies) AS total_companies,
            (SELECT COUNT(*) FROM Companies WHERE approval_status = 'Pending') AS pending_companies,
            (SELECT COUNT(*) FROM Job_Postings) AS total_jobs,
            (SELECT COUNT(*) FROM Job_Postings WHERE approval_status = 'Pending') AS pending_jobs,
            (SELECT COUNT(*) FROM Applications) AS total_applications,
            (SELECT COUNT(*) FROM Placement_Records WHERE offer_status != 'Declined') AS total_offers
        """
    ).fetchone()

    pkg = conn.execute(
        """
        SELECT
            ROUND(COALESCE(AVG(package_amount), 0.0), 2) AS avg_package,
            ROUND(COALESCE(MAX(package_amount), 0.0), 2) AS highest_package,
            ROUND(COALESCE(MIN(package_amount), 0.0), 2) AS lowest_package
        FROM Placement_Records
        WHERE offer_status != 'Declined'
          AND package_period = 'Per Annum'
        """
    ).fetchone()

    total_students = counts["total_students"] or 0
    placed_students = counts["placed_students"] or 0
    placement_pct = round((placed_students * 100.0 / total_students), 2) if total_students else 0.0

    return {
        "total_students": total_students,
        "placed_students": placed_students,
        "placement_percentage": placement_pct,
        "total_recruiters": counts["total_recruiters"] or 0,
        "total_companies": counts["total_companies"] or 0,
        "pending_companies": counts["pending_companies"] or 0,
        "total_jobs": counts["total_jobs"] or 0,
        "pending_jobs": counts["pending_jobs"] or 0,
        "total_applications": counts["total_applications"] or 0,
        "total_offers": counts["total_offers"] or 0,
        "avg_package": pkg["avg_package"] or 0.0,
        "highest_package": pkg["highest_package"] or 0.0,
        "lowest_package": pkg["lowest_package"] or 0.0,
    }
