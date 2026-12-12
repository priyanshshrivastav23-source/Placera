from tests.conftest import login_as


def test_student_signup_login_and_role_redirect(client):
    resp = client.post(
        "/auth/register",
        data={
            "role": "student",
            "full_name": "Kiran Bose",
            "enrollment_number": "PL2023CSE099",
            "email": "kiran.bose@placera.edu",
            "phone": "9876500099",
            "department_id": "1",
            "enrollment_year": "2023",
            "graduation_year": "2027",
            "password": "Password#123",
            "confirm_password": "Password#123",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "/auth/login" in resp.location

    # Duplicate email blocked
    dup_resp = client.post(
        "/auth/register",
        data={
            "role": "student",
            "full_name": "Kiran Clone",
            "enrollment_number": "PL2023CSE100",
            "email": "kiran.bose@placera.edu",
            "phone": "9876500100",
            "department_id": "1",
            "enrollment_year": "2023",
            "graduation_year": "2027",
            "password": "Password#123",
            "confirm_password": "Password#123",
        },
    )
    assert dup_resp.status_code == 400
    assert b"already exists" in dup_resp.data

    login_resp = login_as(client, "kiran.bose@placera.edu", "Password#123")
    assert login_resp.status_code == 302
    assert "/student/dashboard" in login_resp.location


def test_public_admin_registration_rejected(client):
    resp = client.post(
        "/auth/register",
        data={
            "role": "admin",
            "email": "fakeadmin@placera.edu",
            "password": "Password#123",
            "confirm_password": "Password#123",
        },
    )
    assert resp.status_code == 400


def test_recruiter_signup_pending_and_restricted(client):
    resp = client.post(
        "/auth/register",
        data={
            "role": "recruiter",
            "recruiter_name": "Ritu Sen",
            "official_email": "ritu@quantumsys.example.com",
            "recruiter_phone": "9811002233",
            "designation": "HR Manager",
            "company_name": "QuantumSys Corp",
            "company_website": "https://quantumsys.example.com",
            "industry": "Enterprise AI",
            "company_location": "Bengaluru",
            "password": "Password#123",
            "confirm_password": "Password#123",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302

    login_resp = login_as(client, "ritu@quantumsys.example.com", "Password#123")
    assert login_resp.status_code == 302
    assert "/recruiter/dashboard" in login_resp.location

    # Pending recruiter cannot access create job route until approved
    create_resp = client.get("/recruiter/jobs/create", follow_redirects=False)
    assert create_resp.status_code == 302
    assert "/recruiter/dashboard" in create_resp.location


def test_rbac_cross_role_isolation(client):
    # Student cannot access admin or recruiter routes
    login_as(client, "aarav.sharma@placera.edu")
    assert client.get("/admin/dashboard").status_code == 403
    assert client.get("/recruiter/dashboard").status_code == 403

    # Logout and login as recruiter -> cannot access student or admin
    client.post("/auth/logout")
    login_as(client, "priya.nair@vertexcloud.example.com")
    assert client.get("/student/dashboard").status_code == 403
    assert client.get("/admin/dashboard").status_code == 403

    # Admin login -> redirected to admin dashboard
    client.post("/auth/logout")
    adm = login_as(client, "admin@placera.edu", "TestAdmin#2026")
    assert adm.status_code == 302
    assert "/admin/dashboard" in adm.location
    assert client.get("/admin/dashboard").status_code == 200


def test_csrf_protection_enabled_in_production_config(tmp_path):
    import re
    from app import create_app
    from config import Config
    from database import create_admin_user, init_db

    db_file = tmp_path / "csrf_test.db"

    class CsrfTestConfig(Config):
        TESTING = True
        DATABASE_PATH = str(db_file)
        UPLOAD_FOLDER = str(tmp_path / "resumes")

    app = create_app(CsrfTestConfig)
    init_db(db_path=str(db_file))
    create_admin_user("admin@placera.edu", "TestAdmin#2026", db_path=str(db_file))

    c = app.test_client()
    # Missing CSRF token is rejected with 400
    bad = c.post("/auth/login", data={"email": "admin@placera.edu", "password": "TestAdmin#2026"})
    assert bad.status_code == 400

    # Valid CSRF token from login form succeeds
    page = c.get("/auth/login").data.decode("utf-8")
    m = re.search(r'name="csrf_token" value="([^"]+)"', page)
    assert m is not None
    ok = c.post(
        "/auth/login",
        data={"csrf_token": m.group(1), "email": "admin@placera.edu", "password": "TestAdmin#2026"},
        follow_redirects=False,
    )
    assert ok.status_code == 302
    assert "/admin/dashboard" in ok.location

