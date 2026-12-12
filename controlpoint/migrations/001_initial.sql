CREATE TABLE users (
    id {primary_key},
    email VARCHAR(254) NOT NULL UNIQUE CHECK (email = lower(email)),
    name VARCHAR(100) NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 100),
    role VARCHAR(16) NOT NULL CHECK (role IN ('manager', 'employee', 'admin')),
    password_hash TEXT NOT NULL
);

CREATE TABLE assignments (
    id {primary_key},
    title VARCHAR(160) NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 160),
    description TEXT NOT NULL CHECK (length(trim(description)) BETWEEN 1 AND 4000),
    assignee_id INTEGER NOT NULL REFERENCES users(id),
    creator_id INTEGER NOT NULL REFERENCES users(id),
    due_date DATE NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'new'
        CHECK (status IN ('new', 'in_progress', 'review', 'revision', 'done', 'archived')),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE assignment_history (
    id {primary_key},
    assignment_id INTEGER NOT NULL REFERENCES assignments(id),
    actor_id INTEGER NOT NULL REFERENCES users(id),
    action VARCHAR(16) NOT NULL CHECK (action IN ('create', 'edit', 'start', 'submit', 'return', 'approve', 'archive')),
    from_status VARCHAR(16),
    to_status VARCHAR(16) NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE assignment_results (
    id {primary_key},
    assignment_id INTEGER NOT NULL REFERENCES assignments(id),
    author_id INTEGER NOT NULL REFERENCES users(id),
    body TEXT NOT NULL CHECK (length(trim(body)) BETWEEN 1 AND 4000),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX one_approval_per_assignment ON assignment_history (assignment_id) WHERE action = 'approve';
CREATE INDEX history_assignment_idx ON assignment_history (assignment_id, id);
CREATE INDEX results_assignment_idx ON assignment_results (assignment_id, id);
