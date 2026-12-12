CREATE TABLE assignment_notifications (
    id {primary_key},
    assignment_id INTEGER NOT NULL REFERENCES assignments(id),
    recipient_id INTEGER NOT NULL REFERENCES users(id),
    actor_id INTEGER NOT NULL REFERENCES users(id),
    event VARCHAR(16) NOT NULL
        CHECK (event IN ('create', 'edit', 'reassign', 'start', 'submit', 'return', 'approve', 'archive')),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    read_at TIMESTAMP
);

CREATE INDEX notifications_recipient_recent_idx ON assignment_notifications (recipient_id, id DESC);
CREATE INDEX notifications_unread_idx ON assignment_notifications (recipient_id, assignment_id, id)
    WHERE read_at IS NULL;
