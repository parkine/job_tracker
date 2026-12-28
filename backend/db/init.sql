CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS applications (
    id SERIAL PRIMARY KEY,
    company VARCHAR(255) NOT NULL,
    role VARCHAR(255) NOT NULL,
    job_id VARCHAR(100),
    status VARCHAR(50) NOT NULL CHECK (status IN ('Applied', 'Assessment', 'Interview', 'Rejected', 'Declined', 'Offer', 'Needs Review')),
    salary_min INTEGER, -- Annualized base salary; NULL if none
    salary_max INTEGER, -- Same as salary_min if single number
    salary_source VARCHAR(50) NOT NULL DEFAULT 'None' CHECK (salary_source IN ('Company', 'User Expected', 'None')),
    applied_date TIMESTAMP,
    assessment_deadline TIMESTAMP,
    jd_filename VARCHAR(255),
    portal_url VARCHAR(500),
    location VARCHAR(255),
    memo TEXT,
    last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_applications_company_role_no_job_id
    ON applications (company, role) WHERE job_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_applications_company_role_with_job_id
    ON applications (company, role, job_id) WHERE job_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS emails (
    id SERIAL PRIMARY KEY,
    application_id INTEGER REFERENCES applications(id) ON DELETE CASCADE,
    gmail_id VARCHAR(255) UNIQUE NOT NULL,
    subject TEXT NOT NULL,
    sender VARCHAR(255),
    received_at TIMESTAMP NOT NULL,
    category VARCHAR(50) NOT NULL CHECK (category IN ('Applied', 'Assessment', 'Interview', 'Rejected', 'Other')),
    raw_body TEXT NOT NULL,
    confidence_score FLOAT NOT NULL,
    needs_review BOOLEAN DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS document_chunks (
    id SERIAL PRIMARY KEY,
    application_id INTEGER REFERENCES applications(id) ON DELETE CASCADE, -- NULL if unassigned
    source_type VARCHAR(50) NOT NULL CHECK (source_type IN ('jd_pdf', 'email')),
    filename VARCHAR(255),
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    embedding vector(768)
);

CREATE INDEX IF NOT EXISTS idx_applications_status ON applications(status);
CREATE INDEX IF NOT EXISTS idx_applications_job_id ON applications(job_id);
CREATE INDEX IF NOT EXISTS idx_emails_application_id ON emails(application_id);
CREATE INDEX IF NOT EXISTS idx_emails_needs_review ON emails(needs_review);
CREATE INDEX IF NOT EXISTS idx_document_chunks_application_id ON document_chunks(application_id);
CREATE INDEX IF NOT EXISTS idx_document_chunks_filename ON document_chunks(filename);
