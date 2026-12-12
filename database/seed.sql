-- PLACERA Reference & Initial Seed Data
-- Inserts academic departments, standardized skill taxonomy, and placement policy settings.

PRAGMA foreign_keys = ON;

INSERT OR IGNORE INTO Departments (code, name) VALUES
    ('CSE', 'Computer Science and Engineering'),
    ('IT', 'Information Technology'),
    ('ECE', 'Electronics and Communication Engineering'),
    ('EEE', 'Electrical and Electronics Engineering'),
    ('MECH', 'Mechanical Engineering'),
    ('CIVIL', 'Civil Engineering'),
    ('AIDS', 'Artificial Intelligence and Data Science');

INSERT OR IGNORE INTO Skills (name, category) VALUES
    ('Python', 'Programming'),
    ('Java', 'Programming'),
    ('C++', 'Programming'),
    ('JavaScript', 'Web'),
    ('TypeScript', 'Web'),
    ('SQL', 'Database'),
    ('PostgreSQL', 'Database'),
    ('SQLite', 'Database'),
    ('Flask', 'Backend'),
    ('Django', 'Backend'),
    ('Spring Boot', 'Backend'),
    ('HTML/CSS', 'Web'),
    ('Bootstrap', 'Web'),
    ('Data Structures & Algorithms', 'Core CS'),
    ('System Design', 'Core CS'),
    ('Operating Systems', 'Core CS'),
    ('Computer Networks', 'Core CS'),
    ('Machine Learning', 'AI/ML'),
    ('Data Analysis', 'AI/ML'),
    ('Docker', 'DevOps'),
    ('Git', 'Tools'),
    ('Linux', 'Systems'),
    ('Embedded C', 'Hardware'),
    ('VLSI Design', 'Hardware'),
    ('AutoCAD', 'Engineering');

INSERT OR IGNORE INTO System_Settings (setting_key, setting_value, description) VALUES
    ('college_name', 'Campus Placement Portal', 'Official college or institution name shown on portals and reports'),
    ('academic_cycle', '2026-2027', 'Active campus placement season'),
    ('max_offers_per_student', '2', 'Maximum number of active accepted/offered placements allowed per student'),
    ('allow_placed_upgrade', '1', 'Whether already placed students can apply for higher package full-time roles (1=Yes, 0=No)'),
    ('upgrade_min_multiplier', '1.3', 'Minimum package multiplier required for a placed student to apply for an upgrade offer'),
    ('require_admin_job_approval', '1', 'Require placement cell approval before jobs become visible to students');
