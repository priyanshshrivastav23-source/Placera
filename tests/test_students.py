import io
from database import get_connection
from tests.conftest import login_as


def test_student_profile_academics_skills_projects_certs(client):
    login_as(client, "aarav.sharma@placera.edu")

    assert client.get("/student/dashboard").status_code == 200

    # Profile update
    p_resp = client.post(
        "/student/profile",
        data={
            "full_name": "Aarav Sharma",
            "phone": "9876543210",
            "gender": "Male",
            "bio": "Updated backend systems bio.",
        },
        follow_redirects=True,
    )
    assert p_resp.status_code == 200
    assert b"Profile updated successfully" in p_resp.data

    # Academic update (invalid CGPA > 10 rejected)
    bad_acad = client.post(
        "/student/academics",
        data={"action": "save", "semester": "7", "sgpa": "11.2", "cgpa": "9.0", "active_backlogs": "0"},
        follow_redirects=True,
    )
    assert b"valid semester" in bad_acad.data

    good_acad = client.post(
        "/student/academics",
        data={"action": "save", "semester": "7", "sgpa": "9.20", "cgpa": "8.98", "active_backlogs": "0"},
        follow_redirects=True,
    )
    assert b"Semester 7 academic record added" in good_acad.data

    # Skills, Projects, Certifications
    sk_resp = client.post(
        "/student/skills",
        data={"action": "add", "custom_skill": "FastAPI", "proficiency": "Advanced"},
        follow_redirects=True,
    )
    assert b"FastAPI" in sk_resp.data

    pr_resp = client.post(
        "/student/projects",
        data={"action": "add", "title": "QueryOptimizer", "tech_stack": "Python, SQLite", "description": "SQL planner prototype."},
        follow_redirects=True,
    )
    assert b"QueryOptimizer" in pr_resp.data

    ct_resp = client.post(
        "/student/certifications",
        data={"action": "add", "name": "Docker Essentials", "issuing_organization": "Docker", "issue_date": "2026-03-01"},
        follow_redirects=True,
    )
    assert b"Docker Essentials" in ct_resp.data


def test_resume_upload_validation_and_ownership(client, app):
    login_as(client, "aarav.sharma@placera.edu")

    # Non-PDF magic bytes rejected
    bad_upload = client.post(
        "/student/resumes",
        data={
            "action": "upload",
            "title": "Fake Resume",
            "resume_file": (io.BytesIO(b"not a pdf"), "fake.pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"must be a valid PDF document" in bad_upload.data

    # Valid PDF upload succeeds
    good_upload = client.post(
        "/student/resumes",
        data={
            "action": "upload",
            "title": "Aarav Backend CV",
            "resume_file": (io.BytesIO(b"%PDF-1.4\n1 0 obj <<>> endobj\n%%EOF"), "aarav_cv.pdf"),
            "is_default": "on",
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Resume uploaded successfully" in good_upload.data
    assert b"Aarav Backend CV" in good_upload.data

    # Student cannot download another student's resume
    conn = get_connection(app.config["DATABASE_PATH"])
    try:
        diya_resume_id = conn.execute(
            """
            SELECT r.resume_id FROM Resumes r
            JOIN Students s ON s.student_id = r.student_id
            JOIN Users u ON u.user_id = s.user_id
            WHERE u.email = 'diya.patel@placera.edu' LIMIT 1
            """
        ).fetchone()[0]
    finally:
        conn.close()

    assert client.get(f"/student/resumes/{diya_resume_id}/download").status_code == 403
