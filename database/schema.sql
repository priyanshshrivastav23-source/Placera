-- PLACERA Database Schema (SQLite)
-- Strictly normalized (3NF) with constraints, views, triggers, and non-redundant indexes.

PRAGMA foreign_keys = ON;

-- 1. Users
CREATE TABLE IF NOT EXISTS Users (
    user_id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('student', 'recruiter', 'admin')),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    last_login TEXT
);

-- 2. Departments
CREATE TABLE IF NOT EXISTS Departments (
    department_id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 3. Students
CREATE TABLE IF NOT EXISTS Students (
    student_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    enrollment_number TEXT NOT NULL UNIQUE,
    phone TEXT NOT NULL,
    department_id INTEGER NOT NULL,
    enrollment_year INTEGER NOT NULL CHECK (enrollment_year >= 2000 AND enrollment_year <= 2100),
    graduation_year INTEGER NOT NULL CHECK (graduation_year >= enrollment_year),
    gender TEXT CHECK (gender IN ('Male', 'Female', 'Non-Binary', 'Prefer Not to Say') OR gender IS NULL),
    date_of_birth TEXT,
    address TEXT,
    linkedin_url TEXT,
    github_url TEXT,
    portfolio_url TEXT,
    bio TEXT,
    placement_status TEXT NOT NULL DEFAULT 'Unplaced' CHECK (placement_status IN ('Unplaced', 'Placed', 'Opted Out')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES Users(user_id) ON DELETE CASCADE,
    FOREIGN KEY (department_id) REFERENCES Departments(department_id) ON DELETE RESTRICT
);

-- 4. Academic_Records
CREATE TABLE IF NOT EXISTS Academic_Records (
    record_id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    semester INTEGER NOT NULL CHECK (semester >= 1 AND semester <= 10),
    sgpa REAL NOT NULL CHECK (sgpa >= 0.0 AND sgpa <= 10.0),
    cgpa REAL NOT NULL CHECK (cgpa >= 0.0 AND cgpa <= 10.0),
    active_backlogs INTEGER NOT NULL DEFAULT 0 CHECK (active_backlogs >= 0),
    verified_by_admin INTEGER NOT NULL DEFAULT 0 CHECK (verified_by_admin IN (0, 1)),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (student_id, semester),
    FOREIGN KEY (student_id) REFERENCES Students(student_id) ON DELETE CASCADE
);

-- 5. Skills
CREATE TABLE IF NOT EXISTS Skills (
    skill_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL DEFAULT 'Technical'
);

-- 6. Student_Skills (Many-to-Many)
CREATE TABLE IF NOT EXISTS Student_Skills (
    student_id INTEGER NOT NULL,
    skill_id INTEGER NOT NULL,
    proficiency TEXT NOT NULL DEFAULT 'Intermediate' CHECK (proficiency IN ('Beginner', 'Intermediate', 'Advanced', 'Expert')),
    PRIMARY KEY (student_id, skill_id),
    FOREIGN KEY (student_id) REFERENCES Students(student_id) ON DELETE CASCADE,
    FOREIGN KEY (skill_id) REFERENCES Skills(skill_id) ON DELETE CASCADE
);

-- 7. Resumes
CREATE TABLE IF NOT EXISTS Resumes (
    resume_id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    file_name TEXT NOT NULL,
    stored_filename TEXT NOT NULL UNIQUE,
    file_path TEXT NOT NULL,
    file_size_bytes INTEGER NOT NULL CHECK (file_size_bytes > 0 AND file_size_bytes <= 5242880),
    is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
    uploaded_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (student_id) REFERENCES Students(student_id) ON DELETE CASCADE
);

-- 8. Projects
CREATE TABLE IF NOT EXISTS Projects (
    project_id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    tech_stack TEXT NOT NULL,
    project_url TEXT,
    start_date TEXT,
    end_date TEXT,
    FOREIGN KEY (student_id) REFERENCES Students(student_id) ON DELETE CASCADE
);

-- 9. Certifications
CREATE TABLE IF NOT EXISTS Certifications (
    certification_id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    issuing_organization TEXT NOT NULL,
    issue_date TEXT NOT NULL,
    expiry_date TEXT,
    credential_id TEXT,
    credential_url TEXT,
    FOREIGN KEY (student_id) REFERENCES Students(student_id) ON DELETE CASCADE
);

-- 10. Companies
CREATE TABLE IF NOT EXISTS Companies (
    company_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    website TEXT,
    industry TEXT NOT NULL,
    location TEXT NOT NULL,
    description TEXT,
    approval_status TEXT NOT NULL DEFAULT 'Pending' CHECK (approval_status IN ('Pending', 'Approved', 'Rejected')),
    approved_by INTEGER,
    approved_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (approved_by) REFERENCES Users(user_id) ON DELETE SET NULL
);

-- 11. Recruiters
CREATE TABLE IF NOT EXISTS Recruiters (
    recruiter_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL UNIQUE,
    company_id INTEGER NOT NULL,
    full_name TEXT NOT NULL,
    phone TEXT NOT NULL,
    designation TEXT NOT NULL,
    approval_status TEXT NOT NULL DEFAULT 'Pending' CHECK (approval_status IN ('Pending', 'Approved', 'Rejected')),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES Users(user_id) ON DELETE CASCADE,
    FOREIGN KEY (company_id) REFERENCES Companies(company_id) ON DELETE CASCADE
);

-- 12. Job_Postings
CREATE TABLE IF NOT EXISTS Job_Postings (
    job_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL,
    recruiter_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    job_type TEXT NOT NULL CHECK (job_type IN ('Full-time', 'Internship', 'Part-time')),
    compensation_amount REAL NOT NULL CHECK (compensation_amount >= 0),
    compensation_currency TEXT NOT NULL DEFAULT 'INR' CHECK (compensation_currency IN ('INR', 'USD', 'EUR', 'GBP')),
    compensation_period TEXT NOT NULL CHECK (compensation_period IN ('Per Annum', 'Per Month', 'Total Stipend')),
    min_cgpa REAL NOT NULL DEFAULT 0.0 CHECK (min_cgpa >= 0.0 AND min_cgpa <= 10.0),
    max_backlogs INTEGER NOT NULL DEFAULT 0 CHECK (max_backlogs >= 0),
    location TEXT NOT NULL,
    openings INTEGER NOT NULL DEFAULT 1 CHECK (openings >= 1),
    application_deadline TEXT NOT NULL,
    approval_status TEXT NOT NULL DEFAULT 'Pending' CHECK (approval_status IN ('Pending', 'Approved', 'Rejected')),
    posting_status TEXT NOT NULL DEFAULT 'Open' CHECK (posting_status IN ('Open', 'Closed', 'Draft')),
    approved_by INTEGER,
    approved_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (company_id) REFERENCES Companies(company_id) ON DELETE CASCADE,
    FOREIGN KEY (recruiter_id) REFERENCES Recruiters(recruiter_id) ON DELETE CASCADE,
    FOREIGN KEY (approved_by) REFERENCES Users(user_id) ON DELETE SET NULL
);

-- 13. Job_Eligible_Branches (Many-to-Many: explicit eligible departments)
CREATE TABLE IF NOT EXISTS Job_Eligible_Branches (
    job_id INTEGER NOT NULL,
    department_id INTEGER NOT NULL,
    PRIMARY KEY (job_id, department_id),
    FOREIGN KEY (job_id) REFERENCES Job_Postings(job_id) ON DELETE CASCADE,
    FOREIGN KEY (department_id) REFERENCES Departments(department_id) ON DELETE CASCADE
);

-- 14. Job_Required_Skills (Many-to-Many)
CREATE TABLE IF NOT EXISTS Job_Required_Skills (
    job_id INTEGER NOT NULL,
    skill_id INTEGER NOT NULL,
    is_mandatory INTEGER NOT NULL DEFAULT 1 CHECK (is_mandatory IN (0, 1)),
    PRIMARY KEY (job_id, skill_id),
    FOREIGN KEY (job_id) REFERENCES Job_Postings(job_id) ON DELETE CASCADE,
    FOREIGN KEY (skill_id) REFERENCES Skills(skill_id) ON DELETE CASCADE
);

-- 15. Applications
CREATE TABLE IF NOT EXISTS Applications (
    application_id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL,
    student_id INTEGER NOT NULL,
    resume_id INTEGER NOT NULL,
    cover_note TEXT,
    status TEXT NOT NULL DEFAULT 'Applied' CHECK (
        status IN (
            'Applied',
            'Under Review',
            'Shortlisted',
            'Assessment',
            'Interview',
            'Selected',
            'Rejected',
            'Withdrawn',
            'On Hold'
        )
    ),
    applied_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (job_id, student_id),
    FOREIGN KEY (job_id) REFERENCES Job_Postings(job_id) ON DELETE CASCADE,
    FOREIGN KEY (student_id) REFERENCES Students(student_id) ON DELETE CASCADE,
    FOREIGN KEY (resume_id) REFERENCES Resumes(resume_id) ON DELETE RESTRICT
);

-- 16. Interview_Rounds
CREATE TABLE IF NOT EXISTS Interview_Rounds (
    round_id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL,
    round_number INTEGER NOT NULL CHECK (round_number >= 1),
    round_name TEXT NOT NULL,
    scheduled_at TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'Online' CHECK (mode IN ('Online', 'In-Person', 'Phone')),
    meeting_link_or_venue TEXT,
    interviewer_name TEXT,
    feedback TEXT,
    result TEXT NOT NULL DEFAULT 'Pending' CHECK (result IN ('Pending', 'Cleared', 'Failed', 'No Show')),
    created_by INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (application_id, round_number),
    FOREIGN KEY (application_id) REFERENCES Applications(application_id) ON DELETE CASCADE,
    FOREIGN KEY (created_by) REFERENCES Users(user_id) ON DELETE SET NULL
);

-- 17. Application_Status_History
CREATE TABLE IF NOT EXISTS Application_Status_History (
    history_id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL,
    old_status TEXT,
    new_status TEXT NOT NULL,
    changed_by INTEGER,
    remarks TEXT,
    changed_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (application_id) REFERENCES Applications(application_id) ON DELETE CASCADE,
    FOREIGN KEY (changed_by) REFERENCES Users(user_id) ON DELETE SET NULL
);

-- 18. Notifications
CREATE TABLE IF NOT EXISTS Notifications (
    notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'general',
    link_url TEXT,
    is_read INTEGER NOT NULL DEFAULT 0 CHECK (is_read IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES Users(user_id) ON DELETE CASCADE
);

-- 19. Placement_Records
CREATE TABLE IF NOT EXISTS Placement_Records (
    placement_id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL UNIQUE,
    student_id INTEGER NOT NULL,
    company_id INTEGER NOT NULL,
    job_id INTEGER NOT NULL,
    package_amount REAL NOT NULL CHECK (package_amount >= 0),
    package_currency TEXT NOT NULL DEFAULT 'INR' CHECK (package_currency IN ('INR', 'USD', 'EUR', 'GBP')),
    package_period TEXT NOT NULL CHECK (package_period IN ('Per Annum', 'Per Month', 'Total Stipend')),
    placement_date TEXT NOT NULL DEFAULT (date('now')),
    offer_status TEXT NOT NULL DEFAULT 'Offered' CHECK (offer_status IN ('Offered', 'Accepted', 'Declined')),
    recorded_by INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (application_id) REFERENCES Applications(application_id) ON DELETE CASCADE,
    FOREIGN KEY (student_id) REFERENCES Students(student_id) ON DELETE CASCADE,
    FOREIGN KEY (company_id) REFERENCES Companies(company_id) ON DELETE CASCADE,
    FOREIGN KEY (job_id) REFERENCES Job_Postings(job_id) ON DELETE CASCADE,
    FOREIGN KEY (recorded_by) REFERENCES Users(user_id) ON DELETE SET NULL
);

-- 20. System_Settings (College placement policy & configuration)
CREATE TABLE IF NOT EXISTS System_Settings (
    setting_key TEXT PRIMARY KEY,
    setting_value TEXT NOT NULL,
    description TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ============================================================================
-- INDEXES (Only on non-unique columns frequently used in JOINs / WHERE / ORDER)
-- ============================================================================
CREATE INDEX IF NOT EXISTS idx_users_role_active ON Users(role, is_active);
CREATE INDEX IF NOT EXISTS idx_students_dept ON Students(department_id);
CREATE INDEX IF NOT EXISTS idx_students_status ON Students(placement_status);
CREATE INDEX IF NOT EXISTS idx_resumes_student_default ON Resumes(student_id, is_default);
CREATE INDEX IF NOT EXISTS idx_recruiters_company ON Recruiters(company_id);
CREATE INDEX IF NOT EXISTS idx_jobs_company ON Job_Postings(company_id);
CREATE INDEX IF NOT EXISTS idx_jobs_recruiter ON Job_Postings(recruiter_id);
CREATE INDEX IF NOT EXISTS idx_jobs_status_deadline ON Job_Postings(approval_status, posting_status, application_deadline);
CREATE INDEX IF NOT EXISTS idx_applications_student ON Applications(student_id);
CREATE INDEX IF NOT EXISTS idx_applications_status ON Applications(status);
CREATE INDEX IF NOT EXISTS idx_interviews_scheduled ON Interview_Rounds(scheduled_at);
CREATE INDEX IF NOT EXISTS idx_history_app ON Application_Status_History(application_id, changed_at);
CREATE INDEX IF NOT EXISTS idx_notifications_user_read ON Notifications(user_id, is_read, created_at);
CREATE INDEX IF NOT EXISTS idx_placements_student ON Placement_Records(student_id);
CREATE INDEX IF NOT EXISTS idx_placements_company ON Placement_Records(company_id);

-- ============================================================================
-- TRIGGERS
-- ============================================================================

-- Ensure application resume belongs to the applying student (INSERT)
CREATE TRIGGER IF NOT EXISTS trg_validate_application_resume_insert
BEFORE INSERT ON Applications
FOR EACH ROW
BEGIN
    SELECT CASE
        WHEN NOT EXISTS (
            SELECT 1 FROM Resumes r
            WHERE r.resume_id = NEW.resume_id AND r.student_id = NEW.student_id
        )
        THEN RAISE(ABORT, 'Selected resume does not belong to the applying student')
    END;
END;

-- Ensure application resume belongs to the applying student (UPDATE)
CREATE TRIGGER IF NOT EXISTS trg_validate_application_resume_update
BEFORE UPDATE OF resume_id, student_id ON Applications
FOR EACH ROW
BEGIN
    SELECT CASE
        WHEN NOT EXISTS (
            SELECT 1 FROM Resumes r
            WHERE r.resume_id = NEW.resume_id AND r.student_id = NEW.student_id
        )
        THEN RAISE(ABORT, 'Selected resume does not belong to the applying student')
    END;
END;

-- Log initial status in Application_Status_History on insert
CREATE TRIGGER IF NOT EXISTS trg_application_insert_history
AFTER INSERT ON Applications
FOR EACH ROW
BEGIN
    INSERT INTO Application_Status_History (application_id, old_status, new_status, remarks, changed_at)
    VALUES (NEW.application_id, NULL, NEW.status, 'Application submitted', NEW.applied_at);
END;

-- Log status transitions automatically when status changes via UPDATE
CREATE TRIGGER IF NOT EXISTS trg_application_status_history
AFTER UPDATE OF status ON Applications
FOR EACH ROW
WHEN OLD.status != NEW.status
BEGIN
    UPDATE Applications
    SET updated_at = datetime('now')
    WHERE application_id = NEW.application_id;

    INSERT INTO Application_Status_History (application_id, old_status, new_status, remarks, changed_at)
    VALUES (NEW.application_id, OLD.status, NEW.status, 'Status updated', datetime('now'));
END;

-- Validate Placement_Record corresponds to a Selected application of same student/job/company
CREATE TRIGGER IF NOT EXISTS trg_placement_validate_selected
BEFORE INSERT ON Placement_Records
FOR EACH ROW
BEGIN
    SELECT CASE
        WHEN NOT EXISTS (
            SELECT 1
            FROM Applications a
            JOIN Job_Postings j ON j.job_id = a.job_id
            WHERE a.application_id = NEW.application_id
              AND a.student_id = NEW.student_id
              AND a.job_id = NEW.job_id
              AND j.company_id = NEW.company_id
              AND a.status = 'Selected'
        )
        THEN RAISE(ABORT, 'Placement record requires a Selected application matching student, job, and company')
    END;
END;

-- Automatically update student's placement_status to Placed on new Placement_Record
CREATE TRIGGER IF NOT EXISTS trg_placement_mark_student_placed
AFTER INSERT ON Placement_Records
FOR EACH ROW
WHEN NEW.offer_status != 'Declined'
BEGIN
    UPDATE Students
    SET placement_status = 'Placed',
        updated_at = datetime('now')
    WHERE student_id = NEW.student_id;
END;

-- Maintain at most one default resume per student when setting is_default=1
CREATE TRIGGER IF NOT EXISTS trg_resume_single_default_insert
AFTER INSERT ON Resumes
FOR EACH ROW
WHEN NEW.is_default = 1
BEGIN
    UPDATE Resumes
    SET is_default = 0
    WHERE student_id = NEW.student_id AND resume_id != NEW.resume_id AND is_default = 1;
END;

CREATE TRIGGER IF NOT EXISTS trg_resume_single_default_update
AFTER UPDATE OF is_default ON Resumes
FOR EACH ROW
WHEN NEW.is_default = 1
BEGIN
    UPDATE Resumes
    SET is_default = 0
    WHERE student_id = NEW.student_id AND resume_id != NEW.resume_id AND is_default = 1;
END;

-- ============================================================================
-- SQL VIEWS
-- ============================================================================

-- Latest academic record per student using correlated subquery
CREATE VIEW IF NOT EXISTS vw_student_latest_academics AS
SELECT
    ar.student_id,
    ar.semester AS latest_semester,
    ar.sgpa AS latest_sgpa,
    ar.cgpa AS latest_cgpa,
    ar.active_backlogs AS latest_backlogs,
    ar.verified_by_admin,
    ar.updated_at AS academic_updated_at
FROM Academic_Records ar
WHERE ar.semester = (
    SELECT MAX(ar2.semester)
    FROM Academic_Records ar2
    WHERE ar2.student_id = ar.student_id
);

-- Comprehensive Student Application Details view
CREATE VIEW IF NOT EXISTS vw_student_application_details AS
SELECT
    a.application_id,
    a.job_id,
    a.student_id,
    a.resume_id,
    a.cover_note,
    a.status,
    a.applied_at,
    a.updated_at,
    s.full_name AS student_name,
    s.enrollment_number,
    u.email AS student_email,
    s.phone AS student_phone,
    s.graduation_year,
    s.placement_status,
    d.department_id,
    d.code AS department_code,
    d.name AS department_name,
    COALESCE(la.latest_cgpa, 0.0) AS current_cgpa,
    COALESCE(la.latest_backlogs, 0) AS active_backlogs,
    j.title AS job_title,
    j.job_type,
    j.compensation_amount,
    j.compensation_currency,
    j.compensation_period,
    j.location AS job_location,
    j.application_deadline,
    j.recruiter_id,
    c.company_id,
    c.name AS company_name,
    c.industry AS company_industry,
    r.title AS resume_title,
    r.file_name AS resume_file_name
FROM Applications a
INNER JOIN Students s ON s.student_id = a.student_id
INNER JOIN Users u ON u.user_id = s.user_id
INNER JOIN Departments d ON d.department_id = s.department_id
LEFT JOIN vw_student_latest_academics la ON la.student_id = s.student_id
INNER JOIN Job_Postings j ON j.job_id = a.job_id
INNER JOIN Companies c ON c.company_id = j.company_id
INNER JOIN Resumes r ON r.resume_id = a.resume_id;

-- Open and Approved Opportunities view
CREATE VIEW IF NOT EXISTS vw_eligible_opportunities AS
SELECT
    j.job_id,
    j.company_id,
    j.recruiter_id,
    j.title,
    j.description,
    j.job_type,
    j.compensation_amount,
    j.compensation_currency,
    j.compensation_period,
    j.min_cgpa,
    j.max_backlogs,
    j.location,
    j.openings,
    j.application_deadline,
    j.approval_status,
    j.posting_status,
    j.created_at,
    c.name AS company_name,
    c.industry AS company_industry,
    c.location AS company_location,
    c.website AS company_website,
    (SELECT COUNT(*) FROM Applications a WHERE a.job_id = j.job_id) AS applicant_count
FROM Job_Postings j
INNER JOIN Companies c ON c.company_id = j.company_id
WHERE j.approval_status = 'Approved'
  AND j.posting_status = 'Open'
  AND c.approval_status = 'Approved';

-- Department-wise Placement Statistics view
CREATE VIEW IF NOT EXISTS vw_department_placement_stats AS
SELECT
    d.department_id,
    d.code AS department_code,
    d.name AS department_name,
    COUNT(DISTINCT s.student_id) AS total_students,
    COUNT(DISTINCT CASE WHEN s.placement_status = 'Placed' THEN s.student_id END) AS placed_students,
    ROUND(
        CASE
            WHEN COUNT(DISTINCT s.student_id) = 0 THEN 0.0
            ELSE (COUNT(DISTINCT CASE WHEN s.placement_status = 'Placed' THEN s.student_id END) * 100.0) / COUNT(DISTINCT s.student_id)
        END,
        2
    ) AS placement_percentage,
    ROUND(
        COALESCE(
            AVG(CASE WHEN pr.package_period = 'Per Annum' AND pr.offer_status != 'Declined' THEN pr.package_amount END),
            0.0
        ),
        2
    ) AS avg_annual_package,
    ROUND(
        COALESCE(
            MAX(CASE WHEN pr.package_period = 'Per Annum' AND pr.offer_status != 'Declined' THEN pr.package_amount END),
            0.0
        ),
        2
    ) AS highest_annual_package
FROM Departments d
LEFT JOIN Students s ON s.department_id = d.department_id
LEFT JOIN Placement_Records pr ON pr.student_id = s.student_id
GROUP BY d.department_id, d.code, d.name;

-- Company-wise Recruitment Statistics view
CREATE VIEW IF NOT EXISTS vw_company_recruitment_stats AS
SELECT
    c.company_id,
    c.name AS company_name,
    c.industry,
    c.location,
    c.approval_status,
    COUNT(DISTINCT j.job_id) AS total_jobs,
    COUNT(DISTINCT CASE WHEN j.approval_status = 'Approved' AND j.posting_status = 'Open' THEN j.job_id END) AS open_jobs,
    COUNT(DISTINCT a.application_id) AS total_applications,
    COUNT(DISTINCT CASE WHEN a.status IN ('Shortlisted', 'Assessment', 'Interview', 'Selected') THEN a.application_id END) AS shortlisted_count,
    COUNT(DISTINCT CASE WHEN pr.offer_status != 'Declined' THEN pr.placement_id END) AS total_hires,
    ROUND(
        COALESCE(
            AVG(CASE WHEN pr.package_period = 'Per Annum' AND pr.offer_status != 'Declined' THEN pr.package_amount END),
            0.0
        ),
        2
    ) AS avg_annual_package
FROM Companies c
LEFT JOIN Job_Postings j ON j.company_id = c.company_id
LEFT JOIN Applications a ON a.job_id = j.job_id
LEFT JOIN Placement_Records pr ON pr.company_id = c.company_id
GROUP BY c.company_id, c.name, c.industry, c.location, c.approval_status;
