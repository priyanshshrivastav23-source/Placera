import sqlite3


def create_notification(
    conn: sqlite3.Connection,
    user_id: int,
    title: str,
    message: str,
    category: str = "general",
    link_url: str | None = None,
) -> int:
    """Insert a persistent notification for a user."""
    cur = conn.execute(
        """
        INSERT INTO Notifications (user_id, title, message, category, link_url, is_read)
        VALUES (?, ?, ?, ?, ?, 0)
        """,
        (user_id, title.strip(), message.strip(), category, link_url),
    )
    return cur.lastrowid


def notify_eligible_students_for_job(conn: sqlite3.Connection, job_id: int) -> int:
    """Notify active eligible students when a new job posting is approved and open."""
    job = conn.execute(
        """
        SELECT j.job_id, j.title, j.min_cgpa, j.max_backlogs, j.approval_status, j.posting_status,
               c.name AS company_name
        FROM Job_Postings j
        JOIN Companies c ON c.company_id = j.company_id
        WHERE j.job_id = ?
        """,
        (job_id,),
    ).fetchone()
    if not job or job["approval_status"] != "Approved" or job["posting_status"] != "Open":
        return 0

    eligible_students = conn.execute(
        """
        SELECT DISTINCT s.user_id
        FROM Students s
        JOIN Users u ON u.user_id = s.user_id
        JOIN Job_Eligible_Branches jeb ON jeb.department_id = s.department_id AND jeb.job_id = ?
        LEFT JOIN vw_student_latest_academics la ON la.student_id = s.student_id
        WHERE u.is_active = 1
          AND s.placement_status != 'Opted Out'
          AND COALESCE(la.latest_cgpa, 0.0) >= ?
          AND COALESCE(la.latest_backlogs, 0) <= ?
        """,
        (job_id, job["min_cgpa"], job["max_backlogs"]),
    ).fetchall()

    count = 0
    for row in eligible_students:
        create_notification(
            conn,
            row["user_id"],
            f"New Opportunity: {job['company_name']}",
            f"{job['title']} is now open for applications. Check your eligibility and apply before the deadline.",
            category="opportunity",
            link_url=f"/student/opportunities/{job_id}",
        )
        count += 1
    return count


def get_user_notifications(
    conn: sqlite3.Connection,
    user_id: int,
    unread_only: bool = False,
    limit: int = 50,
) -> list[sqlite3.Row]:
    query = """
        SELECT notification_id, user_id, title, message, category, link_url, is_read, created_at
        FROM Notifications
        WHERE user_id = ?
    """
    params: list = [user_id]
    if unread_only:
        query += " AND is_read = 0"
    query += " ORDER BY created_at DESC, notification_id DESC LIMIT ?"
    params.append(limit)
    return conn.execute(query, params).fetchall()


def get_unread_count(conn: sqlite3.Connection, user_id: int) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM Notifications WHERE user_id = ? AND is_read = 0",
        (user_id,),
    ).fetchone()
    return row["cnt"] if row else 0


def mark_as_read(conn: sqlite3.Connection, notification_id: int, user_id: int) -> bool:
    cur = conn.execute(
        "UPDATE Notifications SET is_read = 1 WHERE notification_id = ? AND user_id = ?",
        (notification_id, user_id),
    )
    return cur.rowcount > 0


def mark_all_as_read(conn: sqlite3.Connection, user_id: int) -> int:
    cur = conn.execute(
        "UPDATE Notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0",
        (user_id,),
    )
    return cur.rowcount
