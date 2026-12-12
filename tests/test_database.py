import sqlite3
import pytest
from database import get_connection


def test_foreign_keys_enabled_and_views_exist(app):
    conn = get_connection(app.config["DATABASE_PATH"])
    try:
        fk = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        assert fk == 1

        views = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'view'").fetchall()
        }
        assert {
            "vw_student_latest_academics",
            "vw_student_application_details",
            "vw_eligible_opportunities",
            "vw_department_placement_stats",
            "vw_company_recruitment_stats",
        }.issubset(views)

        dept_stats = conn.execute("SELECT * FROM vw_department_placement_stats").fetchall()
        assert len(dept_stats) >= 7
    finally:
        conn.close()


def test_academic_cgpa_check_constraint(app):
    conn = get_connection(app.config["DATABASE_PATH"])
    try:
        sid = conn.execute("SELECT student_id FROM Students LIMIT 1").fetchone()[0]
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO Academic_Records (student_id, semester, sgpa, cgpa, active_backlogs) VALUES (?, 8, 10.5, 9.0, 0)",
                (sid,),
            )
    finally:
        conn.close()


def test_resume_ownership_trigger_blocks_other_student_resume(app):
    conn = get_connection(app.config["DATABASE_PATH"])
    try:
        students = conn.execute("SELECT student_id FROM Students ORDER BY student_id LIMIT 2").fetchall()
        s1, s2 = students[0]["student_id"], students[1]["student_id"]
        s2_resume = conn.execute("SELECT resume_id FROM Resumes WHERE student_id = ? LIMIT 1", (s2,)).fetchone()[0]
        open_job = conn.execute(
            "SELECT job_id FROM Job_Postings WHERE approval_status = 'Approved' AND posting_status = 'Open' LIMIT 1"
        ).fetchone()[0]

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO Applications (job_id, student_id, resume_id, status) VALUES (?, ?, ?, 'Applied')",
                (open_job, s1, s2_resume),
            )
    finally:
        conn.close()


def test_placement_record_requires_selected_status(app):
    conn = get_connection(app.config["DATABASE_PATH"])
    try:
        app_row = conn.execute(
            """
            SELECT a.application_id, a.student_id, a.job_id, j.company_id
            FROM Applications a
            JOIN Job_Postings j ON j.job_id = a.job_id
            WHERE a.status != 'Selected'
            LIMIT 1
            """
        ).fetchone()
        assert app_row is not None
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO Placement_Records (
                    application_id, student_id, company_id, job_id,
                    package_amount, package_currency, package_period
                ) VALUES (?, ?, ?, ?, 1000000, 'INR', 'Per Annum')
                """,
                (app_row["application_id"], app_row["student_id"], app_row["company_id"], app_row["job_id"]),
            )
    finally:
        conn.close()
