"""Notification creation and management service."""

from database import execute_db, query_all, query_one


def create_notification(
    user_id: int,
    title: str,
    message: str,
    category: str = "system",
    link_url: str = "",
) -> int | None:
    """Create a notification for a specific user."""
    if not user_id:
        return None
    valid_categories = {"bill", "payment", "complaint", "maintenance", "reading", "system"}
    cat = category if category in valid_categories else "system"
    return execute_db(
        """
        INSERT INTO notifications (user_id, title, message, category, link_url)
        VALUES (?, ?, ?, ?, ?)
        """,
        (user_id, title.strip(), message.strip(), cat, link_url.strip()),
    )


def notify_admins(title: str, message: str, category: str = "system", link_url: str = "") -> None:
    """Send a notification to all active administrators."""
    admins = query_all("SELECT id FROM users WHERE role = 'admin' AND is_active = 1")
    for admin in admins:
        create_notification(admin["id"], title, message, category, link_url)


def get_unread_count(user_id: int | None) -> int:
    if not user_id:
        return 0
    row = query_one(
        "SELECT COUNT(*) AS cnt FROM notifications WHERE user_id = ? AND is_read = 0",
        (user_id,),
    )
    return int(row["cnt"]) if row else 0


def get_user_notifications(user_id: int, limit: int = 50):
    return query_all(
        """
        SELECT * FROM notifications
        WHERE user_id = ?
        ORDER BY created_at DESC, id DESC
        LIMIT ?
        """,
        (user_id, limit),
    )


def mark_read(notification_id: int, user_id: int) -> None:
    execute_db(
        "UPDATE notifications SET is_read = 1 WHERE id = ? AND user_id = ?",
        (notification_id, user_id),
    )


def mark_all_read(user_id: int) -> None:
    execute_db(
        "UPDATE notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0",
        (user_id,),
    )
