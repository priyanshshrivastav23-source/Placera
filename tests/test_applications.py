from datetime import datetime, timedelta
from database import get_connection
from tests.conftest import login_as


def test_eligibility_check_and_application_flow(client, app):
    # Karthik (ECE, CGPA 7.48, 1 backlog) should be ineligible for VertexCloud SDE (CSE/IT/AIDS, CGPA 7.5, 0 backlogs)
    login_as(client, "karthik.reddy@placera.edu")
    conn = get_connection(app.config["DATABASE_PATH"])
    try:
        vc_sde_id = conn.execute("SELECT job_id FROM Job_Postings WHERE title = 'Software Development Engineer - I'").fetchone()[0]
        vc_intern_id = conn.execute("SELECT job_id FROM Job_Postings WHERE title = 'Platform Engineering Summer Intern'").fetchone()[0]
        karthik_resume = conn.execute(
            "SELECT r.resume_id FROM Resumes r JOIN Students s ON s.student_id = r.student_id JOIN Users u ON u.user_id = s.user_id WHERE u.email = 'karthik.reddy@placera.edu'"
        ).fetchone()[0]
    finally:
        conn.close()

    detail = client.get(f"/student/opportunities/{vc_sde_id}")
    assert detail.status_code == 200
    assert b"Not Eligible" in detail.data

    # Backend enforces eligibility even on direct POST
    bad_apply = client.post(
        f"/student/opportunities/{vc_sde_id}",
        data={"resume_id": str(karthik_resume), "cover_note": "Trying anyway"},
        follow_redirects=True,
    )
    assert b"not in the eligible branches list" in bad_apply.data

    # Also ineligible for vc_intern due to 1 active backlog > 0 max_backlogs
    bad_intern = client.post(
        f"/student/opportunities/{vc_intern_id}",
        data={"resume_id": str(karthik_resume), "cover_note": "Trying intern"},
        follow_redirects=True,
    )
    assert b"Active backlogs" in bad_intern.data

    # Aarav (CSE, CGPA 8.92, 0 backlogs) applies to vc_intern successfully and cannot apply twice
    client.post("/auth/logout")
    login_as(client, "aarav.sharma@placera.edu")
    conn = get_connection(app.config["DATABASE_PATH"])
    try:
        aarav_resume = conn.execute(
            "SELECT r.resume_id FROM Resumes r JOIN Students s ON s.student_id = r.student_id JOIN Users u ON u.user_id = s.user_id WHERE u.email = 'aarav.sharma@placera.edu'"
        ).fetchone()[0]
    finally:
        conn.close()

    apply_resp = client.post(
        f"/student/opportunities/{vc_intern_id}",
        data={"resume_id": str(aarav_resume), "cover_note": "Ready for internship"},
        follow_redirects=True,
    )
    assert apply_resp.status_code == 200
    assert b"Application submitted successfully" in apply_resp.data

    # Duplicate application blocked
    dup_apply = client.post(
        f"/student/opportunities/{vc_intern_id}",
        data={"resume_id": str(aarav_resume), "cover_note": "Second try"},
        follow_redirects=True,
    )
    assert b"already applied" in dup_apply.data


def test_recruiter_and_admin_end_to_end_workflow(client, app):
    # 1. Admin approves Nebula AI Labs and the pending Quantitative Analyst Trainee job
    login_as(client, "admin@placera.edu", "TestAdmin#2026")
    conn = get_connection(app.config["DATABASE_PATH"])
    try:
        nebula_id = conn.execute("SELECT company_id FROM Companies WHERE name = 'Nebula AI Labs'").fetchone()[0]
        quant_job_id = conn.execute("SELECT job_id FROM Job_Postings WHERE title = 'Quantitative Analyst Trainee'").fetchone()[0]
    finally:
        conn.close()

    c_app = client.post(
        "/admin/companies/approvals",
        data={"company_id": str(nebula_id), "decision": "Approved"},
        follow_redirects=True,
    )
    assert b"approved" in c_app.data.lower()

    j_app = client.post(
        "/admin/jobs/approvals",
        data={"job_id": str(quant_job_id), "decision": "Approved"},
        follow_redirects=True,
    )
    assert b"Notified" in j_app.data

    # Admin reports & CSV export work
    assert client.get("/admin/reports").status_code == 200
    csv_resp = client.get("/admin/reports/export.csv")
    assert csv_resp.status_code == 200
    assert b"Enrollment,Student Name,Department" in csv_resp.data

    # 2. Recruiter Priya creates a new job, filters applicants, schedules interview, selects candidate
    client.post("/auth/logout")
    login_as(client, "priya.nair@vertexcloud.example.com")

    deadline = (datetime.now().date() + timedelta(days=30)).isoformat()
    new_job = client.post(
        "/recruiter/jobs/create",
        data={
            "title": "Cloud Reliability Engineer",
            "job_type": "Full-time",
            "compensation_amount": "1500000",
            "compensation_currency": "INR",
            "compensation_period": "Per Annum",
            "min_cgpa": "8.0",
            "max_backlogs": "0",
            "openings": "2",
            "application_deadline": deadline,
            "location": "Bengaluru",
            "posting_status": "Open",
            "description": "Manage cloud infrastructure and reliability SLAs.",
            "eligible_departments": ["1", "2"],
            "required_skills": ["1", "6"],
        },
        follow_redirects=True,
    )
    assert new_job.status_code == 200
    assert b"Cloud Reliability Engineer" in new_job.data

    # Select Aarav in vc_sde application -> verify Placement_Record & student status updated
    conn = get_connection(app.config["DATABASE_PATH"])
    try:
        aarav_app_id = conn.execute(
            """
            SELECT a.application_id
            FROM Applications a
            JOIN Students s ON s.student_id = a.student_id
            JOIN Job_Postings j ON j.job_id = a.job_id
            WHERE s.enrollment_number = 'PL2023CSE001'
              AND j.title = 'Software Development Engineer - I'
            """
        ).fetchone()[0]
    finally:
        conn.close()

    sel_resp = client.post(
        f"/recruiter/applicants/{aarav_app_id}",
        data={"action": "update_status", "status": "Selected", "remarks": "Strong final round performance"},
        follow_redirects=True,
    )
    assert sel_resp.status_code == 200
    assert b"Selected" in sel_resp.data

    conn = get_connection(app.config["DATABASE_PATH"])
    try:
        pr = conn.execute("SELECT * FROM Placement_Records WHERE application_id = ?", (aarav_app_id,)).fetchone()
        st = conn.execute("SELECT placement_status FROM Students WHERE enrollment_number = 'PL2023CSE001'").fetchone()
        assert pr is not None
        assert pr["package_amount"] == 1450000
        assert st["placement_status"] == "Placed"
    finally:
        conn.close()

    assert client.get("/recruiter/reports").status_code == 200
