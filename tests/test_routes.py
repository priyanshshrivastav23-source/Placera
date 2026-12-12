from tests.conftest import login_as


def test_all_pages_render_without_errors(client):
    # Public / Auth pages
    landing = client.get("/")
    assert landing.status_code == 200
    assert b"CAMPUS PLACEMENT, SIMPLIFIED." in landing.data
    assert b"01 /" not in landing.data
    assert b"Placera Institute of Technology" not in landing.data

    for url in ["/auth/login", "/auth/register", "/auth/forgot-password"]:
        assert client.get(url).status_code == 200, f"Failed on {url}"

    # All 15 Student pages
    login_as(client, "aarav.sharma@placera.edu")
    student_urls = [
        "/student/dashboard",
        "/student/profile",
        "/student/academics",
        "/student/skills",
        "/student/projects",
        "/student/certifications",
        "/student/resumes",
        "/student/opportunities",
        "/student/opportunities/1",
        "/student/applications",
        "/student/applications/2",
        "/student/interviews",
        "/student/notifications",
        "/student/placement-history",
        "/student/settings",
    ]
    for url in student_urls:
        assert client.get(url).status_code == 200, f"Student page failed: {url}"

    # All 13 Recruiter pages
    client.post("/auth/logout")
    login_as(client, "priya.nair@vertexcloud.example.com")
    recruiter_urls = [
        "/recruiter/dashboard",
        "/recruiter/profile",
        "/recruiter/company",
        "/recruiter/jobs/create",
        "/recruiter/jobs",
        "/recruiter/jobs/1",
        "/recruiter/applicants",
        "/recruiter/applicants/1",
        "/recruiter/shortlisted",
        "/recruiter/interviews",
        "/recruiter/reports",
        "/recruiter/notifications",
        "/recruiter/settings",
    ]
    for url in recruiter_urls:
        assert client.get(url).status_code == 200, f"Recruiter page failed: {url}"

    # All 19 Admin pages
    client.post("/auth/logout")
    login_as(client, "admin@placera.edu", "TestAdmin#2026")
    admin_urls = [
        "/admin/dashboard",
        "/admin/students",
        "/admin/students/1",
        "/admin/recruiters",
        "/admin/recruiters/1",
        "/admin/companies",
        "/admin/companies/approvals",
        "/admin/departments",
        "/admin/academics",
        "/admin/jobs",
        "/admin/jobs/approvals",
        "/admin/applications",
        "/admin/applications/1",
        "/admin/interviews",
        "/admin/placements",
        "/admin/reports",
        "/admin/notifications",
        "/admin/accounts",
        "/admin/settings",
    ]
    for url in admin_urls:
        assert client.get(url).status_code == 200, f"Admin page failed: {url}"


def test_admin_can_update_college_name_and_placement_year(client):
    # Student cannot access admin settings
    login_as(client, "aarav.sharma@placera.edu")
    stu_dash = client.get("/student/dashboard")
    assert b"Placera Institute of Technology" not in stu_dash.data
    assert b"Campus Placement Portal" in stu_dash.data
    assert client.post("/admin/settings", data={"action": "update_policy", "college_name": "Hack"}).status_code == 403

    # Admin updates college name and placement year
    client.post("/auth/logout")
    login_as(client, "admin@placera.edu", "TestAdmin#2026")
    resp = client.post(
        "/admin/settings",
        data={
            "action": "update_policy",
            "college_name": "National Institute of Engineering",
            "academic_cycle": "2027-2028",
            "max_offers_per_student": "2",
            "allow_placed_upgrade": "1",
            "upgrade_min_multiplier": "1.3",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"National Institute of Engineering" in resp.data
    assert b"2027-2028" in resp.data

    # Reflected for logged-in student & recruiter
    client.post("/auth/logout")
    login_as(client, "aarav.sharma@placera.edu")
    s_html = client.get("/student/dashboard").data
    assert b"National Institute of Engineering" in s_html
    assert b"2027-2028" in s_html

    client.post("/auth/logout")
    login_as(client, "priya.nair@vertexcloud.example.com")
    r_html = client.get("/recruiter/dashboard").data
    assert b"National Institute of Engineering" in r_html
    assert b"2027-2028" in r_html

