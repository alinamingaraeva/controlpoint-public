def notify(db, connection, assignment_id, recipient_id, actor_id, event, recipient_role):
    db.execute(connection, """
        INSERT INTO assignment_notifications (assignment_id, recipient_id, actor_id, event)
        SELECT ?, id, ?, ? FROM users WHERE id = ? AND role = ? AND id <> ?
    """, (assignment_id, actor_id, event, recipient_id, recipient_role, actor_id))


def inbox(db, connection, user):
    rows = db.execute(connection, """
        SELECT n.id, n.assignment_id, n.event, n.created_at, n.read_at,
               a.title, actor.name AS actor_name
        FROM assignment_notifications n
        JOIN assignments a ON a.id = n.assignment_id
        JOIN users actor ON actor.id = n.actor_id
        WHERE n.recipient_id = ? AND (? = 'manager' OR a.assignee_id = ?)
        ORDER BY n.id DESC LIMIT 40
    """, (user["id"], user["role"], user["id"]))
    items = [dict(row) for row in rows]
    unread = db.execute(connection, """
        SELECT grouped.*, latest.event
        FROM (
            SELECT n.assignment_id, MAX(n.id) AS latest_id, COUNT(*) AS count
            FROM assignment_notifications n
            JOIN assignments a ON a.id = n.assignment_id
            WHERE n.recipient_id = ? AND n.read_at IS NULL
              AND (? = 'manager' OR a.assignee_id = ?)
            GROUP BY n.assignment_id
        ) grouped
        JOIN assignment_notifications latest ON latest.id = grouped.latest_id
        ORDER BY grouped.assignment_id
    """, (user["id"], user["role"], user["id"]))
    return {"items": items, "unread": [dict(row) for row in unread]}
