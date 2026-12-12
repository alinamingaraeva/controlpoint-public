ALTER TABLE assignments ADD COLUMN priority VARCHAR(10) NOT NULL DEFAULT 'normal'
    CHECK (priority IN ('low', 'normal', 'high'));

CREATE INDEX assignments_assignee_status_due_idx ON assignments (assignee_id, status, due_date);
