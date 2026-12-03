-- Dados clínicos ficam fora do esquema public e da Data API.
CREATE SCHEMA IF NOT EXISTS clinic;
REVOKE ALL ON SCHEMA clinic FROM PUBLIC;

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'clinic_app') THEN
    CREATE ROLE clinic_app NOLOGIN;
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS clinic.app_meta (
  key text PRIMARY KEY, value text NOT NULL
);
CREATE TABLE IF NOT EXISTS clinic.patients (
  id text PRIMARY KEY,
  name text NOT NULL,
  phone text NOT NULL DEFAULT '',
  email text NOT NULL DEFAULT '',
  birth_date text,
  notes text NOT NULL DEFAULT '',
  registered_at text NOT NULL
);
CREATE TABLE IF NOT EXISTS clinic.services (
  id text PRIMARY KEY,
  name text NOT NULL,
  description text NOT NULL DEFAULT '',
  duration_minutes integer NOT NULL CHECK (duration_minutes BETWEEN 15 AND 240),
  price_cents integer CHECK (price_cents IS NULL OR price_cents >= 0),
  is_active integer NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX IF NOT EXISTS services_name_lower_idx ON clinic.services (lower(name));
CREATE TABLE IF NOT EXISTS clinic.professionals (
  id text PRIMARY KEY,
  name text NOT NULL,
  phone text NOT NULL DEFAULT '',
  email text NOT NULL DEFAULT '',
  is_active integer NOT NULL DEFAULT 1,
  availability_json text NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS professionals_name_lower_idx ON clinic.professionals (lower(name));
CREATE TABLE IF NOT EXISTS clinic.anamneses (
  id text PRIMARY KEY,
  patient_id text NOT NULL UNIQUE REFERENCES clinic.patients(id) ON DELETE CASCADE,
  evaluation_date text NOT NULL,
  main_complaint text NOT NULL,
  symptom_onset text NOT NULL DEFAULT '',
  health_history text NOT NULL DEFAULT '',
  restrictions text NOT NULL DEFAULT '',
  goals text NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS clinic.treatment_plans (
  id text PRIMARY KEY,
  patient_id text NOT NULL UNIQUE REFERENCES clinic.patients(id) ON DELETE CASCADE,
  start_date text NOT NULL,
  goals text NOT NULL,
  procedures text NOT NULL,
  frequency text NOT NULL,
  planned_sessions integer NOT NULL CHECK (planned_sessions BETWEEN 1 AND 100),
  review_date text,
  notes text NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS clinic.evolutions (
  id text PRIMARY KEY,
  plan_id text NOT NULL REFERENCES clinic.treatment_plans(id) ON DELETE CASCADE,
  patient_id text NOT NULL REFERENCES clinic.patients(id) ON DELETE CASCADE,
  session_date text NOT NULL,
  session_number integer NOT NULL CHECK (session_number BETWEEN 1 AND 1000),
  procedures_performed text NOT NULL,
  patient_response text NOT NULL DEFAULT '',
  notes text NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS evolutions_plan_idx ON clinic.evolutions(plan_id, session_number);
CREATE TABLE IF NOT EXISTS clinic.appointments (
  id text PRIMARY KEY,
  patient_id text NOT NULL REFERENCES clinic.patients(id) ON DELETE CASCADE,
  professional_id text NOT NULL REFERENCES clinic.professionals(id),
  service_id text NOT NULL REFERENCES clinic.services(id),
  procedure_snapshot text NOT NULL,
  price_cents_snapshot integer,
  starts_at text NOT NULL,
  duration_minutes integer NOT NULL CHECK (duration_minutes BETWEEN 15 AND 240),
  status text NOT NULL CHECK (status IN ('scheduled','confirmed','completed','cancelled')),
  notes text NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS appointments_start_idx ON clinic.appointments(starts_at);
CREATE INDEX IF NOT EXISTS appointments_professional_idx ON clinic.appointments(professional_id, starts_at);
CREATE TABLE IF NOT EXISTS clinic.auth_sessions (
  id text PRIMARY KEY,
  user_id text NOT NULL,
  email text NOT NULL,
  access_token text NOT NULL,
  refresh_token text NOT NULL,
  expires_at bigint NOT NULL
);
CREATE INDEX IF NOT EXISTS auth_sessions_expires_idx ON clinic.auth_sessions(expires_at);

GRANT USAGE ON SCHEMA clinic TO clinic_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA clinic TO clinic_app;

DO $$
DECLARE table_name text;
BEGIN
  FOREACH table_name IN ARRAY ARRAY[
    'app_meta','patients','services','professionals','anamneses',
    'treatment_plans','evolutions','appointments','auth_sessions'
  ] LOOP
    EXECUTE format('ALTER TABLE clinic.%I ENABLE ROW LEVEL SECURITY', table_name);
    IF NOT EXISTS (
      SELECT 1 FROM pg_policies
      WHERE schemaname='clinic' AND tablename=table_name AND policyname='clinic_app_access'
    ) THEN
      EXECUTE format(
        'CREATE POLICY clinic_app_access ON clinic.%I FOR ALL TO clinic_app USING (true) WITH CHECK (true)',
        table_name
      );
    END IF;
  END LOOP;
END $$;
