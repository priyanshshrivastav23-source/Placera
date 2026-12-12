import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from flask import current_app, g
from werkzeug.security import generate_password_hash


def get_connection(db_path: str | None = None) -> sqlite3.Connection:
    """Create a standalone SQLite connection with foreign keys enabled."""
    target = db_path or current_app.config["DATABASE_PATH"]
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def get_db() -> sqlite3.Connection:
    """Get request-scoped SQLite connection."""
    if "db" not in g:
        g.db = get_connection()
    return g.db


def close_db(e=None) -> None:
    """Close request-scoped SQLite connection."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


@contextmanager
def transaction(conn: sqlite3.Connection):
    """Explicit SQLite transaction context manager using BEGIN IMMEDIATE."""
    if conn.in_transaction:
        yield conn
        return
    conn.execute("BEGIN IMMEDIATE;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def init_db(db_path: str | None = None, schema_path: str | None = None, seed_path: str | None = None) -> None:
    """Initialize database schema and reference seed data."""
    base_dir = Path(__file__).resolve().parent
    s_path = Path(schema_path or (base_dir / "database" / "schema.sql"))
    r_path = Path(seed_path or (base_dir / "database" / "seed.sql"))

    conn = get_connection(db_path)
    try:
        conn.executescript(s_path.read_text(encoding="utf-8"))
        conn.executescript(r_path.read_text(encoding="utf-8"))
        conn.commit()
    finally:
        conn.close()


def create_admin_user(email: str, password: str, db_path: str | None = None) -> int:
    """Create or update an administrator account securely."""
    if not email or "@" not in email:
        raise ValueError("Valid admin email is required.")
    if not password or len(password) < 8:
        raise ValueError("Admin password must be at least 8 characters.")

    pw_hash = generate_password_hash(password)
    conn = get_connection(db_path)
    try:
        with transaction(conn):
            existing = conn.execute(
                "SELECT user_id, role FROM Users WHERE lower(email) = lower(?)",
                (email.strip(),),
            ).fetchone()
            if existing:
                if existing["role"] != "admin":
                    raise ValueError(f"Email {email} belongs to a non-admin account.")
                conn.execute(
                    "UPDATE Users SET password_hash = ?, is_active = 1, updated_at = datetime('now') WHERE user_id = ?",
                    (pw_hash, existing["user_id"]),
                )
                return existing["user_id"]
            cur = conn.execute(
                "INSERT INTO Users (email, password_hash, role, is_active) VALUES (?, ?, 'admin', 1)",
                (email.strip().lower(), pw_hash),
            )
            return cur.lastrowid
    finally:
        conn.close()


def _create_sample_pdf(path: Path, heading: str, body_lines: list[str]) -> int:
    """Write a valid minimal single-page PDF file for demo student resumes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text_ops = ["BT", "/F1 14 Tf", "50 760 Td", f"({_escape_pdf_text(heading)}) Tj", "/F1 10 Tf", "0 -24 Td"]
    for line in body_lines:
        text_ops.append(f"({_escape_pdf_text(line)}) Tj")
        text_ops.append("0 -16 Td")
    text_ops.append("ET")
    stream_data = "\n".join(text_ops).encode("latin-1", errors="replace")

    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream_data)} >> stream\n".encode("ascii") + stream_data + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    pdf_bytes = bytearray(b"%PDF-1.4\n")
    offsets = []
    for obj in objects:
        offsets.append(len(pdf_bytes))
        pdf_bytes.extend(obj)
    xref_pos = len(pdf_bytes)
    pdf_bytes.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets:
        pdf_bytes.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    pdf_bytes.extend(
        f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    path.write_bytes(bytes(pdf_bytes))
    return len(pdf_bytes)


def _escape_pdf_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def seed_demo_data(
    demo_password: str,
    upload_folder: str | None = None,
    db_path: str | None = None,
) -> dict:
    """Populate realistic relational demo data across all 20 tables."""
    if not demo_password or len(demo_password) < 6:
        raise ValueError("Demo password must be at least 6 characters.")

    init_db(db_path=db_path)
    base_dir = Path(__file__).resolve().parent
    resumes_dir = Path(upload_folder or (base_dir / "uploads" / "resumes"))
    resumes_dir.mkdir(parents=True, exist_ok=True)

    pw_hash = generate_password_hash(demo_password)
    today = datetime.now().date()
    d_plus_20 = (today + timedelta(days=20)).isoformat()
    d_plus_35 = (today + timedelta(days=35)).isoformat()
    d_plus_45 = (today + timedelta(days=45)).isoformat()
    d_minus_5 = (today - timedelta(days=5)).isoformat()
    interview_dt_1 = (datetime.now() + timedelta(days=3)).replace(hour=10, minute=30, second=0, microsecond=0).strftime("%Y-%m-%d %H:%M")
    interview_dt_2 = (datetime.now() + timedelta(days=5)).replace(hour=14, minute=0, second=0, microsecond=0).strftime("%Y-%m-%d %H:%M")

    conn = get_connection(db_path)
    try:
        already = conn.execute("SELECT COUNT(*) FROM Students").fetchone()[0]
        if already > 0:
            return {"status": "already_seeded", "students": already}

        dept_rows = conn.execute("SELECT department_id, code FROM Departments").fetchall()
        dept_map = {r["code"]: r["department_id"] for r in dept_rows}

        skill_rows = conn.execute("SELECT skill_id, name FROM Skills").fetchall()
        skill_map = {r["name"]: r["skill_id"] for r in skill_rows}

        admin_row = conn.execute("SELECT user_id FROM Users WHERE role = 'admin' LIMIT 1").fetchone()
        admin_id = admin_row["user_id"] if admin_row else None

        with transaction(conn):
            # 1. Demo Students
            demo_students = [
                {
                    "email": "aarav.sharma@placera.edu",
                    "name": "Aarav Sharma",
                    "enroll": "PL2023CSE001",
                    "phone": "9876543210",
                    "dept": "CSE",
                    "eyear": 2023,
                    "gyear": 2027,
                    "gender": "Male",
                    "bio": "Backend & distributed systems enthusiast building scalable Python and SQL applications.",
                    "academics": [(5, 8.95, 8.78, 0), (6, 9.15, 8.92, 0)],
                    "skills": [("Python", "Expert"), ("SQL", "Advanced"), ("Flask", "Advanced"), ("Data Structures & Algorithms", "Advanced"), ("Docker", "Intermediate")],
                    "project": ("CampusSync API", "Real-time academic schedule and room booking service.", "Python, Flask, SQLite, Bootstrap"),
                    "cert": ("AWS Certified Cloud Practitioner", "Amazon Web Services", "2025-11-15"),
                },
                {
                    "email": "diya.patel@placera.edu",
                    "name": "Diya Patel",
                    "enroll": "PL2023CSE014",
                    "phone": "9876543211",
                    "dept": "CSE",
                    "eyear": 2023,
                    "gyear": 2027,
                    "gender": "Female",
                    "bio": "Full-stack developer focused on clean database modeling and accessible web interfaces.",
                    "academics": [(5, 9.30, 9.18, 0), (6, 9.40, 9.25, 0)],
                    "skills": [("Java", "Advanced"), ("Spring Boot", "Advanced"), ("SQL", "Expert"), ("JavaScript", "Advanced"), ("System Design", "Intermediate")],
                    "project": ("FinLedger Core", "Double-entry ledger engine with transactional SQL guarantees.", "Java, Spring Boot, PostgreSQL"),
                    "cert": ("Oracle Database SQL Certified Associate", "Oracle", "2026-01-20"),
                },
                {
                    "email": "rohan.verma@placera.edu",
                    "name": "Rohan Verma",
                    "enroll": "PL2023IT008",
                    "phone": "9876543212",
                    "dept": "IT",
                    "eyear": 2023,
                    "gyear": 2027,
                    "gender": "Male",
                    "bio": "Data engineering & analytics undergraduate passionate about ML pipelines.",
                    "academics": [(5, 8.10, 7.95, 0), (6, 8.35, 8.12, 0)],
                    "skills": [("Python", "Advanced"), ("Data Analysis", "Advanced"), ("Machine Learning", "Intermediate"), ("SQL", "Advanced"), ("Git", "Advanced")],
                    "project": ("ChurnSense", "Customer retention predictor using scikit-learn and SQL feature stores.", "Python, Scikit-Learn, SQLite"),
                    "cert": ("Google Data Analytics Professional", "Coursera / Google", "2025-09-10"),
                },
                {
                    "email": "meera.nair@placera.edu",
                    "name": "Meera Nair",
                    "enroll": "PL2023AIDS003",
                    "phone": "9876543213",
                    "dept": "AIDS",
                    "eyear": 2023,
                    "gyear": 2027,
                    "gender": "Female",
                    "bio": "AI & Data Science student working on NLP and applied computer vision.",
                    "academics": [(5, 8.70, 8.55, 0), (6, 8.88, 8.68, 0)],
                    "skills": [("Python", "Expert"), ("Machine Learning", "Advanced"), ("SQL", "Intermediate"), ("Data Structures & Algorithms", "Advanced"), ("Linux", "Intermediate")],
                    "project": ("DocuQuery RAG", "Semantic document retrieval engine for lecture notes.", "Python, FastAPI, SQLite"),
                    "cert": ("DeepLearning.AI Machine Learning Specialization", "DeepLearning.AI", "2026-02-05"),
                },
                {
                    "email": "karthik.reddy@placera.edu",
                    "name": "Karthik Reddy",
                    "enroll": "PL2023ECE021",
                    "phone": "9876543214",
                    "dept": "ECE",
                    "eyear": 2023,
                    "gyear": 2027,
                    "gender": "Male",
                    "bio": "Embedded systems and firmware developer exploring IoT telemetry.",
                    "academics": [(5, 7.45, 7.35, 1), (6, 7.60, 7.48, 1)],
                    "skills": [("C++", "Advanced"), ("Embedded C", "Advanced"), ("VLSI Design", "Intermediate"), ("Linux", "Intermediate"), ("Python", "Intermediate")],
                    "project": ("SmartGrid Node", "Low-power sensor node telemetry over MQTT.", "Embedded C, C++, Python"),
                    "cert": ("ARM Accredited Engineer Basics", "ARM Education", "2025-12-01"),
                },
                {
                    "email": "ananya.iyer@placera.edu",
                    "name": "Ananya Iyer",
                    "enroll": "PL2023MECH009",
                    "phone": "9876543215",
                    "dept": "MECH",
                    "eyear": 2023,
                    "gyear": 2027,
                    "gender": "Female",
                    "bio": "Mechanical engineering senior interested in EV thermal design and CAD automation.",
                    "academics": [(5, 8.20, 8.05, 0), (6, 8.40, 8.18, 0)],
                    "skills": [("AutoCAD", "Expert"), ("Python", "Intermediate"), ("Data Analysis", "Intermediate"), ("SQL", "Beginner")],
                    "project": ("EV Battery Thermal Modeler", "Parametric CAD and thermal airflow analyzer.", "AutoCAD, Python"),
                    "cert": ("Autodesk Certified Professional: AutoCAD", "Autodesk", "2025-10-18"),
                },
            ]

            student_ids = {}
            student_user_ids = {}
            resume_ids = {}

            for st in demo_students:
                u_cur = conn.execute(
                    "INSERT INTO Users (email, password_hash, role, is_active) VALUES (?, ?, 'student', 1)",
                    (st["email"], pw_hash),
                )
                uid = u_cur.lastrowid
                s_cur = conn.execute(
                    """
                    INSERT INTO Students (
                        user_id, full_name, enrollment_number, phone, department_id,
                        enrollment_year, graduation_year, gender, linkedin_url, github_url, bio
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        uid,
                        st["name"],
                        st["enroll"],
                        st["phone"],
                        dept_map[st["dept"]],
                        st["eyear"],
                        st["gyear"],
                        st["gender"],
                        f"https://linkedin.com/in/{st['enroll'].lower()}",
                        f"https://github.com/{st['enroll'].lower()}",
                        st["bio"],
                    ),
                )
                sid = s_cur.lastrowid
                student_ids[st["email"]] = sid
                student_user_ids[st["email"]] = uid

                for sem, sgpa, cgpa, backlogs in st["academics"]:
                    conn.execute(
                        """
                        INSERT INTO Academic_Records (student_id, semester, sgpa, cgpa, active_backlogs, verified_by_admin)
                        VALUES (?, ?, ?, ?, ?, 1)
                        """,
                        (sid, sem, sgpa, cgpa, backlogs),
                    )

                for sk_name, prof in st["skills"]:
                    if sk_name in skill_map:
                        conn.execute(
                            "INSERT INTO Student_Skills (student_id, skill_id, proficiency) VALUES (?, ?, ?)",
                            (sid, skill_map[sk_name], prof),
                        )

                p_title, p_desc, p_stack = st["project"]
                conn.execute(
                    "INSERT INTO Projects (student_id, title, description, tech_stack, start_date, end_date) VALUES (?, ?, ?, ?, '2026-01-10', '2026-04-20')",
                    (sid, p_title, p_desc, p_stack),
                )

                c_name, c_org, c_date = st["cert"]
                conn.execute(
                    "INSERT INTO Certifications (student_id, name, issuing_organization, issue_date, credential_id) VALUES (?, ?, ?, ?, ?)",
                    (sid, c_name, c_org, c_date, f"CRED-{st['enroll']}"),
                )

                stored_name = f"demo_{st['enroll'].lower()}_{uuid.uuid4().hex[:8]}.pdf"
                pdf_path = resumes_dir / stored_name
                size_bytes = _create_sample_pdf(
                    pdf_path,
                    f"{st['name']} - Campus Placement Resume",
                    [
                        f"Enrollment: {st['enroll']} | Department: {st['dept']}",
                        f"Email: {st['email']} | Phone: {st['phone']}",
                        f"Latest CGPA: {st['academics'][-1][2]} | Active Backlogs: {st['academics'][-1][3]}",
                        f"Key Project: {p_title} ({p_stack})",
                        f"Certification: {c_name} ({c_org})",
                    ],
                )
                r_cur = conn.execute(
                    """
                    INSERT INTO Resumes (student_id, title, file_name, stored_filename, file_path, file_size_bytes, is_default)
                    VALUES (?, ?, ?, ?, ?, ?, 1)
                    """,
                    (sid, f"{st['name']} Primary Resume", f"{st['enroll']}_Resume.pdf", stored_name, stored_name, size_bytes),
                )
                resume_ids[st["email"]] = r_cur.lastrowid

            # 2. Companies & Recruiters
            companies_data = [
                ("VertexCloud Systems", "https://vertexcloud.example.com", "Cloud & Enterprise SaaS", "Bengaluru", "Enterprise cloud infrastructure and developer productivity platforms.", "Approved"),
                ("Finova Analytics", "https://finova.example.com", "FinTech & Data Engineering", "Hyderabad", "Real-time payment risk analytics and core banking data platforms.", "Approved"),
                ("Apex Core Engineering", "https://apexcore.example.com", "Core Engineering & EV", "Pune", "Next-generation electric powertrain and embedded telemetry hardware.", "Approved"),
                ("Nebula AI Labs", "https://nebulaai.example.com", "Artificial Intelligence", "Chennai", "Applied machine learning research studio awaiting campus onboarding.", "Pending"),
            ]
            company_ids = {}
            for cname, web, ind, loc, desc, status in companies_data:
                cur = conn.execute(
                    """
                    INSERT INTO Companies (name, website, industry, location, description, approval_status, approved_by, approved_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (cname, web, ind, loc, desc, status, admin_id if status == "Approved" else None, datetime.now().strftime("%Y-%m-%d %H:%M:%S") if status == "Approved" else None),
                )
                company_ids[cname] = cur.lastrowid

            recruiters_data = [
                ("priya.nair@vertexcloud.example.com", "VertexCloud Systems", "Priya Nair", "9811223344", "Senior University Recruiter", "Approved"),
                ("vikram.menon@finova.example.com", "Finova Analytics", "Vikram Menon", "9811223355", "Talent Acquisition Lead", "Approved"),
                ("sanjay.kulkarni@apexcore.example.com", "Apex Core Engineering", "Sanjay Kulkarni", "9811223366", "Campus Hiring Manager", "Approved"),
                ("neha.kapoor@nebulaai.example.com", "Nebula AI Labs", "Neha Kapoor", "9811223377", "Founding Recruiter", "Pending"),
            ]
            recruiter_ids = {}
            recruiter_user_ids = {}
            for remail, cname, rname, rphone, desig, rstatus in recruiters_data:
                u_cur = conn.execute(
                    "INSERT INTO Users (email, password_hash, role, is_active) VALUES (?, ?, 'recruiter', 1)",
                    (remail, pw_hash),
                )
                uid = u_cur.lastrowid
                r_cur = conn.execute(
                    """
                    INSERT INTO Recruiters (user_id, company_id, full_name, phone, designation, approval_status)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (uid, company_ids[cname], rname, rphone, desig, rstatus),
                )
                recruiter_ids[remail] = r_cur.lastrowid
                recruiter_user_ids[remail] = uid

            # 3. Job Postings
            jobs_data = [
                {
                    "key": "vc_sde",
                    "company": "VertexCloud Systems",
                    "recruiter": "priya.nair@vertexcloud.example.com",
                    "title": "Software Development Engineer - I",
                    "desc": "Build resilient distributed microservices, APIs, and internal developer tooling with Python, Java, and SQL.",
                    "type": "Full-time",
                    "amount": 1450000,
                    "currency": "INR",
                    "period": "Per Annum",
                    "min_cgpa": 7.5,
                    "max_backlogs": 0,
                    "location": "Bengaluru",
                    "openings": 5,
                    "deadline": d_plus_35,
                    "approval": "Approved",
                    "status": "Open",
                    "branches": ["CSE", "IT", "AIDS"],
                    "skills": [("Python", 1), ("SQL", 1), ("Data Structures & Algorithms", 1), ("Docker", 0)],
                },
                {
                    "key": "vc_intern",
                    "company": "VertexCloud Systems",
                    "recruiter": "priya.nair@vertexcloud.example.com",
                    "title": "Platform Engineering Summer Intern",
                    "desc": "6-month software engineering internship working on observability pipelines and Flask services.",
                    "type": "Internship",
                    "amount": 55000,
                    "currency": "INR",
                    "period": "Per Month",
                    "min_cgpa": 7.0,
                    "max_backlogs": 0,
                    "location": "Bengaluru (Hybrid)",
                    "openings": 8,
                    "deadline": d_plus_20,
                    "approval": "Approved",
                    "status": "Open",
                    "branches": ["CSE", "IT", "ECE", "AIDS"],
                    "skills": [("Python", 1), ("Flask", 0), ("Git", 1)],
                },
                {
                    "key": "fin_data",
                    "company": "Finova Analytics",
                    "recruiter": "vikram.menon@finova.example.com",
                    "title": "Associate Data Engineer",
                    "desc": "Design ETL workflows, analytical SQL schemas, and fraud-scoring pipelines for real-time fintech systems.",
                    "type": "Full-time",
                    "amount": 1200000,
                    "currency": "INR",
                    "period": "Per Annum",
                    "min_cgpa": 7.8,
                    "max_backlogs": 0,
                    "location": "Hyderabad",
                    "openings": 4,
                    "deadline": d_plus_45,
                    "approval": "Approved",
                    "status": "Open",
                    "branches": ["CSE", "IT", "AIDS"],
                    "skills": [("SQL", 1), ("Python", 1), ("Data Analysis", 1)],
                },
                {
                    "key": "apex_emb",
                    "company": "Apex Core Engineering",
                    "recruiter": "sanjay.kulkarni@apexcore.example.com",
                    "title": "Graduate Embedded & CAD Engineer",
                    "desc": "Work with multidisciplinary teams on EV controller firmware and mechanical CAD verification.",
                    "type": "Full-time",
                    "amount": 950000,
                    "currency": "INR",
                    "period": "Per Annum",
                    "min_cgpa": 7.0,
                    "max_backlogs": 1,
                    "location": "Pune",
                    "openings": 6,
                    "deadline": d_plus_35,
                    "approval": "Approved",
                    "status": "Open",
                    "branches": ["ECE", "EEE", "MECH"],
                    "skills": [("C++", 1), ("Embedded C", 0), ("AutoCAD", 0)],
                },
                {
                    "key": "fin_pending",
                    "company": "Finova Analytics",
                    "recruiter": "vikram.menon@finova.example.com",
                    "title": "Quantitative Analyst Trainee",
                    "desc": "Pending placement cell review: statistical modeling and financial time-series backtesting.",
                    "type": "Full-time",
                    "amount": 1600000,
                    "currency": "INR",
                    "period": "Per Annum",
                    "min_cgpa": 8.5,
                    "max_backlogs": 0,
                    "location": "Mumbai",
                    "openings": 2,
                    "deadline": d_plus_45,
                    "approval": "Pending",
                    "status": "Open",
                    "branches": ["CSE", "AIDS"],
                    "skills": [("Python", 1), ("Machine Learning", 1), ("SQL", 1)],
                },
                {
                    "key": "vc_closed",
                    "company": "VertexCloud Systems",
                    "recruiter": "priya.nair@vertexcloud.example.com",
                    "title": "Early Career Backend Analyst",
                    "desc": "Completed recruitment drive from early cycle.",
                    "type": "Full-time",
                    "amount": 1100000,
                    "currency": "INR",
                    "period": "Per Annum",
                    "min_cgpa": 7.5,
                    "max_backlogs": 0,
                    "location": "Bengaluru",
                    "openings": 2,
                    "deadline": d_minus_5,
                    "approval": "Approved",
                    "status": "Closed",
                    "branches": ["CSE", "IT"],
                    "skills": [("Java", 1), ("SQL", 1)],
                },
            ]

            job_ids = {}
            for jb in jobs_data:
                j_cur = conn.execute(
                    """
                    INSERT INTO Job_Postings (
                        company_id, recruiter_id, title, description, job_type,
                        compensation_amount, compensation_currency, compensation_period,
                        min_cgpa, max_backlogs, location, openings, application_deadline,
                        approval_status, posting_status, approved_by, approved_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        company_ids[jb["company"]],
                        recruiter_ids[jb["recruiter"]],
                        jb["title"],
                        jb["desc"],
                        jb["type"],
                        jb["amount"],
                        jb["currency"],
                        jb["period"],
                        jb["min_cgpa"],
                        jb["max_backlogs"],
                        jb["location"],
                        jb["openings"],
                        jb["deadline"],
                        jb["approval"],
                        jb["status"],
                        admin_id if jb["approval"] == "Approved" else None,
                        datetime.now().strftime("%Y-%m-%d %H:%M:%S") if jb["approval"] == "Approved" else None,
                    ),
                )
                jid = j_cur.lastrowid
                job_ids[jb["key"]] = jid

                for b_code in jb["branches"]:
                    conn.execute(
                        "INSERT INTO Job_Eligible_Branches (job_id, department_id) VALUES (?, ?)",
                        (jid, dept_map[b_code]),
                    )
                for sk_name, mand in jb["skills"]:
                    if sk_name in skill_map:
                        conn.execute(
                            "INSERT INTO Job_Required_Skills (job_id, skill_id, is_mandatory) VALUES (?, ?, ?)",
                            (jid, skill_map[sk_name], mand),
                        )

            # 4. Applications + Status Updates + Interview Rounds + Placement Record
            # Diya Patel -> Selected at VertexCloud Systems (vc_sde) -> Placement_Record
            app1 = conn.execute(
                "INSERT INTO Applications (job_id, student_id, resume_id, cover_note, status) VALUES (?, ?, ?, ?, 'Applied')",
                (job_ids["vc_sde"], student_ids["diya.patel@placera.edu"], resume_ids["diya.patel@placera.edu"], "Excited to contribute to VertexCloud distributed systems."),
            ).lastrowid
            conn.execute("UPDATE Applications SET status = 'Shortlisted' WHERE application_id = ?", (app1,))
            conn.execute("UPDATE Applications SET status = 'Interview' WHERE application_id = ?", (app1,))
            conn.execute(
                """
                INSERT INTO Interview_Rounds (application_id, round_number, round_name, scheduled_at, mode, meeting_link_or_venue, interviewer_name, feedback, result, created_by)
                VALUES (?, 1, 'Technical DSA & SQL Round', ?, 'Online', 'https://meet.placera.edu/vc-101', 'Arjun Rao (Staff SWE)', 'Strong SQL query optimization and clean problem solving.', 'Cleared', ?)
                """,
                (app1, d_minus_5 + " 11:00", recruiter_user_ids["priya.nair@vertexcloud.example.com"]),
            )
            conn.execute(
                """
                INSERT INTO Interview_Rounds (application_id, round_number, round_name, scheduled_at, mode, meeting_link_or_venue, interviewer_name, feedback, result, created_by)
                VALUES (?, 2, 'System Design & Hiring Manager', ?, 'Online', 'https://meet.placera.edu/vc-102', 'Priya Nair', 'Excellent architecture clarity and cultural alignment.', 'Cleared', ?)
                """,
                (app1, d_minus_5 + " 15:30", recruiter_user_ids["priya.nair@vertexcloud.example.com"]),
            )
            conn.execute("UPDATE Applications SET status = 'Selected' WHERE application_id = ?", (app1,))
            conn.execute(
                """
                INSERT INTO Placement_Records (
                    application_id, student_id, company_id, job_id,
                    package_amount, package_currency, package_period, placement_date, offer_status, recorded_by
                ) VALUES (?, ?, ?, ?, 1450000, 'INR', 'Per Annum', ?, 'Accepted', ?)
                """,
                (app1, student_ids["diya.patel@placera.edu"], company_ids["VertexCloud Systems"], job_ids["vc_sde"], today.isoformat(), recruiter_user_ids["priya.nair@vertexcloud.example.com"]),
            )

            # Aarav Sharma -> Interview stage at VertexCloud (vc_sde) & Shortlisted at Finova (fin_data)
            app2 = conn.execute(
                "INSERT INTO Applications (job_id, student_id, resume_id, cover_note, status) VALUES (?, ?, ?, ?, 'Applied')",
                (job_ids["vc_sde"], student_ids["aarav.sharma@placera.edu"], resume_ids["aarav.sharma@placera.edu"], "Passionate about Python backend engineering and API design."),
            ).lastrowid
            conn.execute("UPDATE Applications SET status = 'Shortlisted' WHERE application_id = ?", (app2,))
            conn.execute("UPDATE Applications SET status = 'Interview' WHERE application_id = ?", (app2,))
            conn.execute(
                """
                INSERT INTO Interview_Rounds (application_id, round_number, round_name, scheduled_at, mode, meeting_link_or_venue, interviewer_name, result, created_by)
                VALUES (?, 1, 'Technical Backend & Systems Round', ?, 'Online', 'https://meet.placera.edu/vc-204', 'Arjun Rao (Staff SWE)', 'Pending', ?)
                """,
                (app2, interview_dt_1, recruiter_user_ids["priya.nair@vertexcloud.example.com"]),
            )

            app3 = conn.execute(
                "INSERT INTO Applications (job_id, student_id, resume_id, cover_note, status) VALUES (?, ?, ?, ?, 'Applied')",
                (job_ids["fin_data"], student_ids["aarav.sharma@placera.edu"], resume_ids["aarav.sharma@placera.edu"], "Strong SQL modeling experience from CampusSync API."),
            ).lastrowid
            conn.execute("UPDATE Applications SET status = 'Shortlisted' WHERE application_id = ?", (app3,))

            # Meera Nair -> Selected at Finova Analytics (fin_data)
            app4 = conn.execute(
                "INSERT INTO Applications (job_id, student_id, resume_id, cover_note, status) VALUES (?, ?, ?, ?, 'Applied')",
                (job_ids["fin_data"], student_ids["meera.nair@placera.edu"], resume_ids["meera.nair@placera.edu"], "Applying my ML and SQL pipeline background."),
            ).lastrowid
            conn.execute("UPDATE Applications SET status = 'Shortlisted' WHERE application_id = ?", (app4,))
            conn.execute("UPDATE Applications SET status = 'Interview' WHERE application_id = ?", (app4,))
            conn.execute(
                """
                INSERT INTO Interview_Rounds (application_id, round_number, round_name, scheduled_at, mode, meeting_link_or_venue, interviewer_name, feedback, result, created_by)
                VALUES (?, 1, 'Data Pipeline & SQL Case Study', ?, 'Online', 'https://meet.placera.edu/fin-301', 'Vikram Menon', 'Clear analytical thinking and SQL mastery.', 'Cleared', ?)
                """,
                (app4, d_minus_5 + " 14:00", recruiter_user_ids["vikram.menon@finova.example.com"]),
            )
            conn.execute("UPDATE Applications SET status = 'Selected' WHERE application_id = ?", (app4,))
            conn.execute(
                """
                INSERT INTO Placement_Records (
                    application_id, student_id, company_id, job_id,
                    package_amount, package_currency, package_period, placement_date, offer_status, recorded_by
                ) VALUES (?, ?, ?, ?, 1200000, 'INR', 'Per Annum', ?, 'Offered', ?)
                """,
                (app4, student_ids["meera.nair@placera.edu"], company_ids["Finova Analytics"], job_ids["fin_data"], today.isoformat(), recruiter_user_ids["vikram.menon@finova.example.com"]),
            )

            # Rohan Verma -> Applied to vc_intern & Under Review at fin_data
            conn.execute(
                "INSERT INTO Applications (job_id, student_id, resume_id, cover_note, status) VALUES (?, ?, ?, ?, 'Applied')",
                (job_ids["vc_intern"], student_ids["rohan.verma@placera.edu"], resume_ids["rohan.verma@placera.edu"], "Looking forward to platform observability internship."),
            )
            app5 = conn.execute(
                "INSERT INTO Applications (job_id, student_id, resume_id, cover_note, status) VALUES (?, ?, ?, ?, 'Applied')",
                (job_ids["fin_data"], student_ids["rohan.verma@placera.edu"], resume_ids["rohan.verma@placera.edu"], "Experienced with data analytics and SQL."),
            ).lastrowid
            conn.execute("UPDATE Applications SET status = 'Under Review' WHERE application_id = ?", (app5,))

            # Karthik Reddy -> Interview at Apex Core (apex_emb)
            app6 = conn.execute(
                "INSERT INTO Applications (job_id, student_id, resume_id, cover_note, status) VALUES (?, ?, ?, ?, 'Applied')",
                (job_ids["apex_emb"], student_ids["karthik.reddy@placera.edu"], resume_ids["karthik.reddy@placera.edu"], "Hands-on Embedded C and telemetry background."),
            ).lastrowid
            conn.execute("UPDATE Applications SET status = 'Shortlisted' WHERE application_id = ?", (app6,))
            conn.execute("UPDATE Applications SET status = 'Interview' WHERE application_id = ?", (app6,))
            conn.execute(
                """
                INSERT INTO Interview_Rounds (application_id, round_number, round_name, scheduled_at, mode, meeting_link_or_venue, interviewer_name, result, created_by)
                VALUES (?, 1, 'Firmware & Hardware Fundamentals', ?, 'In-Person', 'Placement Block, Room 302', 'Sanjay Kulkarni', 'Pending', ?)
                """,
                (app6, interview_dt_2, recruiter_user_ids["sanjay.kulkarni@apexcore.example.com"]),
            )

            # Ananya Iyer -> Applied at Apex Core (apex_emb)
            conn.execute(
                "INSERT INTO Applications (job_id, student_id, resume_id, cover_note, status) VALUES (?, ?, ?, ?, 'Applied')",
                (job_ids["apex_emb"], student_ids["ananya.iyer@placera.edu"], resume_ids["ananya.iyer@placera.edu"], "Strong CAD automation & thermal modeling background."),
            )

            # 5. Notifications
            notifs = [
                (student_user_ids["aarav.sharma@placera.edu"], "Interview Scheduled: VertexCloud Systems", f"Round 1 (Technical Backend & Systems Round) scheduled for {interview_dt_1}.", "interview", "/student/interviews"),
                (student_user_ids["aarav.sharma@placera.edu"], "Shortlisted by Finova Analytics", "Your application for Associate Data Engineer has been shortlisted.", "application", f"/student/applications/{app3}"),
                (student_user_ids["diya.patel@placera.edu"], "Congratulations! Selected at VertexCloud Systems", "You have been selected for Software Development Engineer - I (14.5 LPA).", "placement", "/student/placement-history"),
                (student_user_ids["meera.nair@placera.edu"], "Offer Received: Finova Analytics", "You have received an offer for Associate Data Engineer.", "placement", "/student/placement-history"),
                (student_user_ids["karthik.reddy@placera.edu"], "Interview Scheduled: Apex Core Engineering", f"In-person interview scheduled at Placement Block, Room 302 on {interview_dt_2}.", "interview", "/student/interviews"),
                (recruiter_user_ids["priya.nair@vertexcloud.example.com"], "New Application Received", "Rohan Verma applied for Platform Engineering Summer Intern.", "application", "/recruiter/applicants"),
            ]
            for n_uid, n_title, n_msg, n_cat, n_link in notifs:
                conn.execute(
                    "INSERT INTO Notifications (user_id, title, message, category, link_url) VALUES (?, ?, ?, ?, ?)",
                    (n_uid, n_title, n_msg, n_cat, n_link),
                )

            if admin_id:
                conn.execute(
                    "INSERT INTO Notifications (user_id, title, message, category, link_url) VALUES (?, ?, ?, ?, ?)",
                    (admin_id, "Pending Approvals", "1 new company registration (Nebula AI Labs) and 1 job posting await approval.", "admin", "/admin/companies/approvals"),
                )

        return {"status": "seeded", "students": len(demo_students), "jobs": len(jobs_data)}
    finally:
        conn.close()
