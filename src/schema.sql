CREATE TABLE IF NOT EXISTS patient (
    patient_id BIGSERIAL PRIMARY KEY,
    birth_date DATE,
    gender TEXT,
    source_system TEXT NOT NULL,
    source_record_id TEXT NOT NULL,
    UNIQUE (source_system, source_record_id)
);

CREATE TABLE IF NOT EXISTS clinical_observation (
    observation_id BIGSERIAL PRIMARY KEY,
    patient_id BIGINT REFERENCES patient(patient_id),
    observation_date DATE,
    code TEXT,
    value TEXT,
    unit TEXT, 
    source_system TEXT NOT NULL
);