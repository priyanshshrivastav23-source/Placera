# PLACERA — Integrated Campus Recruitment and Placement Management System

**Tagline:** *Connecting Talent with Opportunity.*

PLACERA is a full-stack, database-driven campus recruitment and placement management platform built with **Flask**, **SQLite (`sqlite3` with raw SQL)**, **Jinja2**, **Bootstrap 5**, and **Chart.js**. It enforces strict role-based separation across **Students**, **Recruiters**, and **Placement Cell Administrators**.

---

## Key Features

### Student Portal (15 Dedicated Pages)
- **Dashboard:** Profile completion score, current CGPA, eligible opportunities count, application pipeline chart, upcoming interviews, and notifications.
- **Profile & Portfolio:** Personal profile, semester-wise academic records (SGPA/CGPA/backlogs), skills with proficiency levels, projects, certifications, and multi-resume PDF management (upload, preview, download, default resume selection).
- **Opportunities & Applications:** Live backend eligibility checking (department, latest CGPA, active backlogs, deadline, posting status, and placement policy), transactional application submission, status timeline, interview schedule, offer acceptance/decline, and placement history.

### Recruiter Portal (13 Dedicated Pages)
- **Organization & Profile:** Recruiter profile and company profile management with admin approval gating.
- **Job & Drive Management:** Create, edit, and close full-time, internship, and part-time postings with explicit department eligibility, required skills, and unambiguous compensation (`amount`, `currency`, `period`).
- **Applicant Pipeline & Interviews:** Multi-filter applicant search (job, department, min CGPA, skill, status), authorized resume viewing/downloading, status updates, interview round scheduling, feedback recording, and recruitment analytics reports.

### Placement Cell Admin Portal (19 Dedicated Pages)
- **Command Center & Analytics:** Campus-wide KPIs, department-wise placement chart, company-wise recruitment chart, application status distribution, and CSV report export.
- **Approvals & Governance:** Company registration approval queue, job posting approval queue (automatically notifying eligible students upon approval), academic record verification, department management, placement records, broadcast notifications, user account activation/deactivation, and college placement policy settings.

---

## Database Architecture (SQLite + Raw SQL)

- **20 Normalized Tables (3NF):** `Users`, `Departments`, `Students`, `Academic_Records`, `Skills`, `Student_Skills`, `Resumes`, `Projects`, `Certifications`, `Companies`, `Recruiters`, `Job_Postings`, `Job_Eligible_Branches`, `Job_Required_Skills`, `Applications`, `Interview_Rounds`, `Application_Status_History`, `Notifications`, `Placement_Records`, and `System_Settings`.
- **Foreign Keys:** `PRAGMA foreign_keys = ON;` enforced on every database connection.
- **5 SQL Views:** `vw_student_latest_academics` (correlated subquery), `vw_student_application_details`, `vw_eligible_opportunities`, `vw_department_placement_stats`, and `vw_company_recruitment_stats`.
- **8 Triggers:** Resume ownership verification on application insert/update, automatic `Application_Status_History` audit logging, placement record validation (`status = 'Selected'`), automatic `Students.placement_status = 'Placed'` sync, and single default resume enforcement.
- **Explicit Transactions:** `BEGIN IMMEDIATE` / `COMMIT` / `ROLLBACK` for application submission, status transitions, and placement record creation.

---

## Setup & Running Locally

### 1. Create Virtual Environment & Install Dependencies
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Initialize the Database
```powershell
flask --app app init-db
```

### 3. Create the Initial Administrator Account
Administrator accounts cannot be registered via the public Sign Up page. Create the initial admin account using the CLI:
```powershell
flask --app app create-admin --email admin@placera.edu
```
*(You will be securely prompted for the administrator password.)*

### 4. Seed Demo Data (Optional for Local Testing)
Populate realistic students, departments, companies, recruiters, job postings, PDF resumes, applications, interview rounds, notifications, and placement records:
```powershell
flask --app app seed-demo
```
*(You will be prompted to set a demo password for the seeded student and recruiter accounts, or pass `PLACERA_DEMO_PASSWORD` via environment variable.)*

Seeded demo accounts include:
- **Students:** `aarav.sharma@placera.edu` (CSE), `diya.patel@placera.edu` (CSE, Placed), `rohan.verma@placera.edu` (IT), `meera.nair@placera.edu` (AIDS, Placed), `karthik.reddy@placera.edu` (ECE, 1 backlog), `ananya.iyer@placera.edu` (MECH)
- **Recruiters:** `priya.nair@vertexcloud.example.com` (Approved), `vikram.menon@finova.example.com` (Approved), `sanjay.kulkarni@apexcore.example.com` (Approved), `neha.kapoor@nebulaai.example.com` (Pending Approval)

### 5. Run the Application
```powershell
python app.py
```
Open `http://127.0.0.1:5000` in your browser.

---

## Running the Test Suite
```powershell
python -m pytest -v tests
```
