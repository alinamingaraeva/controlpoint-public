CREATE INDEX assignments_assignee_due_idx ON assignments (assignee_id, due_date, id);
DROP INDEX assignments_assignee_status_due_idx;
