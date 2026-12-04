-- Estrutura multi clínica, convites e isolamento por associação do usuário.
-- Os dados já existentes são preservados e agrupados em uma clínica legada.
BEGIN;

CREATE TABLE IF NOT EXISTS clinic.clinics (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL,
  owner_user_id uuid REFERENCES auth.users(id),
  is_legacy boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now()
);
REVOKE ALL ON SCHEMA clinic FROM PUBLIC, anon, authenticated;

ALTER TABLE clinic.patients ADD COLUMN IF NOT EXISTS clinic_id uuid;
ALTER TABLE clinic.services ADD COLUMN IF NOT EXISTS clinic_id uuid;
ALTER TABLE clinic.professionals ADD COLUMN IF NOT EXISTS clinic_id uuid;
ALTER TABLE clinic.anamneses ADD COLUMN IF NOT EXISTS clinic_id uuid;
ALTER TABLE clinic.treatment_plans ADD COLUMN IF NOT EXISTS clinic_id uuid;
ALTER TABLE clinic.evolutions ADD COLUMN IF NOT EXISTS clinic_id uuid;
ALTER TABLE clinic.appointments ADD COLUMN IF NOT EXISTS clinic_id uuid;
ALTER TABLE clinic.auth_sessions ADD COLUMN IF NOT EXISTS active_clinic_id uuid;

CREATE TABLE IF NOT EXISTS clinic.clinic_memberships (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id uuid NOT NULL REFERENCES clinic.clinics(id) ON DELETE CASCADE,
  user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  email text NOT NULL,
  role text NOT NULL CHECK (role IN ('owner','admin','professional','reception')),
  professional_id text,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (clinic_id, user_id)
);
CREATE INDEX IF NOT EXISTS clinic_memberships_user_idx ON clinic.clinic_memberships(user_id);

CREATE TABLE IF NOT EXISTS clinic.clinic_invitations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id uuid NOT NULL REFERENCES clinic.clinics(id) ON DELETE CASCADE,
  email text NOT NULL,
  role text NOT NULL CHECK (role IN ('admin','professional','reception')),
  professional_id text,
  token_hash text NOT NULL UNIQUE,
  invited_by uuid NOT NULL REFERENCES auth.users(id),
  expires_at bigint NOT NULL,
  accepted_by uuid REFERENCES auth.users(id),
  accepted_at bigint,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS clinic_invitations_clinic_idx ON clinic.clinic_invitations(clinic_id, expires_at);

CREATE TABLE IF NOT EXISTS clinic.clinic_subscriptions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id uuid NOT NULL UNIQUE REFERENCES clinic.clinics(id) ON DELETE CASCADE,
  status text NOT NULL DEFAULT 'trial' CHECK (status IN ('trial','active','past_due','canceled','paused')),
  plan_code text,
  trial_ends_at timestamptz,
  current_period_ends_at timestamptz,
  provider text,
  provider_customer_id text,
  provider_subscription_id text,
  updated_at timestamptz NOT NULL DEFAULT now()
);

DO $$
DECLARE
  legacy_id uuid;
  owner_id uuid;
  has_legacy_data boolean;
  has_unassigned_sessions boolean;
BEGIN
  SELECT EXISTS (
    SELECT 1 FROM clinic.patients WHERE clinic_id IS NULL
    UNION ALL SELECT 1 FROM clinic.services WHERE clinic_id IS NULL
    UNION ALL SELECT 1 FROM clinic.professionals WHERE clinic_id IS NULL
    UNION ALL SELECT 1 FROM clinic.anamneses WHERE clinic_id IS NULL
    UNION ALL SELECT 1 FROM clinic.treatment_plans WHERE clinic_id IS NULL
    UNION ALL SELECT 1 FROM clinic.evolutions WHERE clinic_id IS NULL
    UNION ALL SELECT 1 FROM clinic.appointments WHERE clinic_id IS NULL
  ) INTO has_legacy_data;
  SELECT EXISTS (SELECT 1 FROM clinic.auth_sessions WHERE active_clinic_id IS NULL) INTO has_unassigned_sessions;
  SELECT id INTO legacy_id FROM clinic.clinics WHERE is_legacy ORDER BY created_at LIMIT 1;

  IF legacy_id IS NULL AND (has_legacy_data OR has_unassigned_sessions) THEN
    SELECT u.id INTO owner_id
    FROM clinic.auth_sessions s
    JOIN auth.users u ON u.id::text=s.user_id
    WHERE s.user_id ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    ORDER BY s.expires_at DESC
    LIMIT 1;

    INSERT INTO clinic.clinics(name, owner_user_id, is_legacy)
    VALUES ('Clínica migrada', owner_id, true)
    RETURNING id INTO legacy_id;
  END IF;

  IF legacy_id IS NOT NULL THEN
    UPDATE clinic.patients SET clinic_id=legacy_id WHERE clinic_id IS NULL;
    UPDATE clinic.services SET clinic_id=legacy_id WHERE clinic_id IS NULL;
    UPDATE clinic.professionals SET clinic_id=legacy_id WHERE clinic_id IS NULL;
    UPDATE clinic.anamneses SET clinic_id=legacy_id WHERE clinic_id IS NULL;
    UPDATE clinic.treatment_plans SET clinic_id=legacy_id WHERE clinic_id IS NULL;
    UPDATE clinic.evolutions SET clinic_id=legacy_id WHERE clinic_id IS NULL;
    UPDATE clinic.appointments SET clinic_id=legacy_id WHERE clinic_id IS NULL;
    UPDATE clinic.auth_sessions SET active_clinic_id=legacy_id WHERE active_clinic_id IS NULL;

    INSERT INTO clinic.clinic_memberships(clinic_id,user_id,email,role)
    SELECT legacy_id, old_users.user_id::uuid, old_users.email,
      CASE WHEN old_users.user_id::uuid=owner_id THEN 'owner' ELSE 'admin' END
    FROM (
      SELECT s.user_id, max(s.email) AS email
      FROM clinic.auth_sessions s
      JOIN auth.users u ON u.id::text=s.user_id
      WHERE s.user_id ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
      GROUP BY s.user_id
    ) old_users
    JOIN auth.users u ON u.id::text=old_users.user_id
    ON CONFLICT (clinic_id,user_id) DO NOTHING;
  END IF;
END $$;

ALTER TABLE clinic.patients ALTER COLUMN clinic_id SET NOT NULL;
ALTER TABLE clinic.services ALTER COLUMN clinic_id SET NOT NULL;
ALTER TABLE clinic.professionals ALTER COLUMN clinic_id SET NOT NULL;
ALTER TABLE clinic.anamneses ALTER COLUMN clinic_id SET NOT NULL;
ALTER TABLE clinic.treatment_plans ALTER COLUMN clinic_id SET NOT NULL;
ALTER TABLE clinic.evolutions ALTER COLUMN clinic_id SET NOT NULL;
ALTER TABLE clinic.appointments ALTER COLUMN clinic_id SET NOT NULL;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='clinic.patients'::regclass AND conname='patients_clinic_fk') THEN
    ALTER TABLE clinic.patients ADD CONSTRAINT patients_clinic_fk FOREIGN KEY (clinic_id) REFERENCES clinic.clinics(id);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='clinic.services'::regclass AND conname='services_clinic_fk') THEN
    ALTER TABLE clinic.services ADD CONSTRAINT services_clinic_fk FOREIGN KEY (clinic_id) REFERENCES clinic.clinics(id);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='clinic.professionals'::regclass AND conname='professionals_clinic_fk') THEN
    ALTER TABLE clinic.professionals ADD CONSTRAINT professionals_clinic_fk FOREIGN KEY (clinic_id) REFERENCES clinic.clinics(id);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='clinic.anamneses'::regclass AND conname='anamneses_clinic_fk') THEN
    ALTER TABLE clinic.anamneses ADD CONSTRAINT anamneses_clinic_fk FOREIGN KEY (clinic_id) REFERENCES clinic.clinics(id);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='clinic.treatment_plans'::regclass AND conname='treatment_plans_clinic_fk') THEN
    ALTER TABLE clinic.treatment_plans ADD CONSTRAINT treatment_plans_clinic_fk FOREIGN KEY (clinic_id) REFERENCES clinic.clinics(id);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='clinic.evolutions'::regclass AND conname='evolutions_clinic_fk') THEN
    ALTER TABLE clinic.evolutions ADD CONSTRAINT evolutions_clinic_fk FOREIGN KEY (clinic_id) REFERENCES clinic.clinics(id);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='clinic.appointments'::regclass AND conname='appointments_clinic_fk') THEN
    ALTER TABLE clinic.appointments ADD CONSTRAINT appointments_clinic_fk FOREIGN KEY (clinic_id) REFERENCES clinic.clinics(id);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='clinic.auth_sessions'::regclass AND conname='auth_sessions_active_clinic_fk') THEN
    ALTER TABLE clinic.auth_sessions ADD CONSTRAINT auth_sessions_active_clinic_fk
      FOREIGN KEY (active_clinic_id) REFERENCES clinic.clinics(id);
  END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS patients_clinic_id_idx ON clinic.patients(clinic_id,id);
CREATE UNIQUE INDEX IF NOT EXISTS services_clinic_id_idx ON clinic.services(clinic_id,id);
CREATE UNIQUE INDEX IF NOT EXISTS professionals_clinic_id_idx ON clinic.professionals(clinic_id,id);
CREATE UNIQUE INDEX IF NOT EXISTS anamneses_clinic_id_idx ON clinic.anamneses(clinic_id,id);
CREATE UNIQUE INDEX IF NOT EXISTS treatment_plans_clinic_id_idx ON clinic.treatment_plans(clinic_id,id);
CREATE UNIQUE INDEX IF NOT EXISTS evolutions_clinic_id_idx ON clinic.evolutions(clinic_id,id);
CREATE UNIQUE INDEX IF NOT EXISTS appointments_clinic_id_idx ON clinic.appointments(clinic_id,id);

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='clinic.clinic_memberships'::regclass AND conname='clinic_memberships_professional_fk') THEN
    ALTER TABLE clinic.clinic_memberships ADD CONSTRAINT clinic_memberships_professional_fk
      FOREIGN KEY (clinic_id,professional_id) REFERENCES clinic.professionals(clinic_id,id);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='clinic.clinic_invitations'::regclass AND conname='clinic_invitations_professional_fk') THEN
    ALTER TABLE clinic.clinic_invitations ADD CONSTRAINT clinic_invitations_professional_fk
      FOREIGN KEY (clinic_id,professional_id) REFERENCES clinic.professionals(clinic_id,id);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='clinic.appointments'::regclass AND conname='appointments_patient_clinic_fk') THEN
    ALTER TABLE clinic.appointments ADD CONSTRAINT appointments_patient_clinic_fk
      FOREIGN KEY (clinic_id,patient_id) REFERENCES clinic.patients(clinic_id,id);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='clinic.appointments'::regclass AND conname='appointments_professional_clinic_fk') THEN
    ALTER TABLE clinic.appointments ADD CONSTRAINT appointments_professional_clinic_fk
      FOREIGN KEY (clinic_id,professional_id) REFERENCES clinic.professionals(clinic_id,id);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='clinic.appointments'::regclass AND conname='appointments_service_clinic_fk') THEN
    ALTER TABLE clinic.appointments ADD CONSTRAINT appointments_service_clinic_fk
      FOREIGN KEY (clinic_id,service_id) REFERENCES clinic.services(clinic_id,id);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='clinic.anamneses'::regclass AND conname='anamneses_patient_clinic_fk') THEN
    ALTER TABLE clinic.anamneses ADD CONSTRAINT anamneses_patient_clinic_fk
      FOREIGN KEY (clinic_id,patient_id) REFERENCES clinic.patients(clinic_id,id);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='clinic.treatment_plans'::regclass AND conname='treatment_plans_patient_clinic_fk') THEN
    ALTER TABLE clinic.treatment_plans ADD CONSTRAINT treatment_plans_patient_clinic_fk
      FOREIGN KEY (clinic_id,patient_id) REFERENCES clinic.patients(clinic_id,id);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='clinic.evolutions'::regclass AND conname='evolutions_patient_clinic_fk') THEN
    ALTER TABLE clinic.evolutions ADD CONSTRAINT evolutions_patient_clinic_fk
      FOREIGN KEY (clinic_id,patient_id) REFERENCES clinic.patients(clinic_id,id);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='clinic.evolutions'::regclass AND conname='evolutions_plan_clinic_fk') THEN
    ALTER TABLE clinic.evolutions ADD CONSTRAINT evolutions_plan_clinic_fk
      FOREIGN KEY (clinic_id,plan_id) REFERENCES clinic.treatment_plans(clinic_id,id);
  END IF;
END $$;

DROP INDEX IF EXISTS clinic.services_name_lower_idx;
DROP INDEX IF EXISTS clinic.professionals_name_lower_idx;
CREATE UNIQUE INDEX IF NOT EXISTS services_clinic_name_idx ON clinic.services(clinic_id,lower(name));
CREATE UNIQUE INDEX IF NOT EXISTS professionals_clinic_name_idx ON clinic.professionals(clinic_id,lower(name));

INSERT INTO clinic.clinic_subscriptions(clinic_id,status)
SELECT id,'trial' FROM clinic.clinics
ON CONFLICT (clinic_id) DO NOTHING;

CREATE OR REPLACE FUNCTION clinic.current_user_id()
RETURNS uuid LANGUAGE sql STABLE
AS $$ SELECT NULLIF(current_setting('app.user_id', true),'')::uuid $$;

CREATE OR REPLACE FUNCTION clinic.current_clinic_id()
RETURNS uuid LANGUAGE sql STABLE
AS $$ SELECT NULLIF(current_setting('app.clinic_id', true),'')::uuid $$;

CREATE OR REPLACE FUNCTION clinic.has_role(target_clinic uuid, target_user uuid, allowed_roles text[] DEFAULT NULL)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = ''
AS $$
  SELECT EXISTS (
    SELECT 1 FROM clinic.clinic_memberships m
    WHERE m.clinic_id=target_clinic AND m.user_id=target_user
      AND (allowed_roles IS NULL OR m.role=ANY(allowed_roles))
  )
$$;

CREATE OR REPLACE FUNCTION clinic.is_legacy_unclaimed(target_clinic uuid)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = ''
AS $$
  SELECT EXISTS (SELECT 1 FROM clinic.clinics c WHERE c.id=target_clinic AND c.is_legacy AND c.owner_user_id IS NULL)
$$;

REVOKE ALL ON FUNCTION clinic.has_role(uuid,uuid,text[]) FROM PUBLIC;
REVOKE ALL ON FUNCTION clinic.is_legacy_unclaimed(uuid) FROM PUBLIC;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='clinic_app') THEN
    CREATE ROLE clinic_app NOLOGIN;
  END IF;
END $$;

GRANT USAGE ON SCHEMA clinic TO clinic_app;
GRANT SELECT,INSERT,UPDATE,DELETE ON clinic.clinics,clinic.clinic_memberships,clinic.clinic_invitations,clinic.clinic_subscriptions TO clinic_app;
GRANT EXECUTE ON FUNCTION clinic.has_role(uuid,uuid,text[]) TO clinic_app;
GRANT EXECUTE ON FUNCTION clinic.is_legacy_unclaimed(uuid) TO clinic_app;

ALTER TABLE clinic.clinics ENABLE ROW LEVEL SECURITY;
ALTER TABLE clinic.clinic_memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE clinic.clinic_invitations ENABLE ROW LEVEL SECURITY;
ALTER TABLE clinic.clinic_subscriptions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS clinic_app_access ON clinic.clinics;
DROP POLICY IF EXISTS clinic_app_access ON clinic.clinic_memberships;
DROP POLICY IF EXISTS clinic_app_access ON clinic.clinic_invitations;
DROP POLICY IF EXISTS clinic_app_access ON clinic.clinic_subscriptions;
DROP POLICY IF EXISTS clinics_read ON clinic.clinics;
DROP POLICY IF EXISTS clinics_create ON clinic.clinics;
DROP POLICY IF EXISTS clinics_update ON clinic.clinics;
DROP POLICY IF EXISTS memberships_read ON clinic.clinic_memberships;
DROP POLICY IF EXISTS memberships_create ON clinic.clinic_memberships;
DROP POLICY IF EXISTS invitations_read ON clinic.clinic_invitations;
DROP POLICY IF EXISTS invitations_create ON clinic.clinic_invitations;
DROP POLICY IF EXISTS invitations_update ON clinic.clinic_invitations;
DROP POLICY IF EXISTS invitations_delete ON clinic.clinic_invitations;
DROP POLICY IF EXISTS subscriptions_read ON clinic.clinic_subscriptions;
DROP POLICY IF EXISTS subscriptions_create ON clinic.clinic_subscriptions;
DROP POLICY IF EXISTS subscriptions_update ON clinic.clinic_subscriptions;

CREATE POLICY clinics_read ON clinic.clinics FOR SELECT TO clinic_app
USING (
  clinic.has_role(id,clinic.current_user_id())
  OR owner_user_id=clinic.current_user_id()
  OR (is_legacy AND owner_user_id IS NULL AND clinic.current_user_id() IS NOT NULL)
);
CREATE POLICY clinics_create ON clinic.clinics FOR INSERT TO clinic_app
WITH CHECK (owner_user_id=clinic.current_user_id());
CREATE POLICY clinics_update ON clinic.clinics FOR UPDATE TO clinic_app
USING (
  (id=clinic.current_clinic_id() AND clinic.has_role(id,clinic.current_user_id(),ARRAY['owner','admin']))
  OR (is_legacy AND owner_user_id IS NULL AND clinic.current_user_id() IS NOT NULL)
)
WITH CHECK (
  (id=clinic.current_clinic_id() AND clinic.has_role(id,clinic.current_user_id(),ARRAY['owner','admin']))
  OR (is_legacy AND owner_user_id=clinic.current_user_id())
);

CREATE POLICY memberships_read ON clinic.clinic_memberships FOR SELECT TO clinic_app
USING (
  user_id=clinic.current_user_id()
  OR (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id(),ARRAY['owner','admin']))
);
CREATE POLICY memberships_create ON clinic.clinic_memberships FOR INSERT TO clinic_app
WITH CHECK (
  user_id=clinic.current_user_id()
  AND (
    (role='owner' AND EXISTS (SELECT 1 FROM clinic.clinics c WHERE c.id=clinic_id AND c.owner_user_id=clinic.current_user_id()))
    OR (role='owner' AND clinic.is_legacy_unclaimed(clinic_id))
    OR clinic.has_role(clinic_id,clinic.current_user_id(),ARRAY['owner','admin'])
    OR EXISTS (
      SELECT 1 FROM clinic.clinic_invitations i
      WHERE i.clinic_id=clinic_id
        AND lower(i.email)=lower(NULLIF(current_setting('app.email',true),''))
        AND i.token_hash=NULLIF(current_setting('app.invite_hash',true),'')
        AND i.accepted_at IS NULL AND i.expires_at>extract(epoch from now())::bigint
    )
  )
);

CREATE POLICY invitations_read ON clinic.clinic_invitations FOR SELECT TO clinic_app
USING (
  token_hash=NULLIF(current_setting('app.invite_hash',true),'')
  OR lower(email)=lower(NULLIF(current_setting('app.email',true),''))
  OR (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id(),ARRAY['owner','admin']))
);
CREATE POLICY invitations_create ON clinic.clinic_invitations FOR INSERT TO clinic_app
WITH CHECK (
  clinic_id=clinic.current_clinic_id()
  AND invited_by=clinic.current_user_id()
  AND clinic.has_role(clinic_id,clinic.current_user_id(),ARRAY['owner','admin'])
);
CREATE POLICY invitations_update ON clinic.clinic_invitations FOR UPDATE TO clinic_app
USING (
  (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id(),ARRAY['owner','admin']))
  OR (lower(email)=lower(NULLIF(current_setting('app.email',true),'')) AND token_hash=NULLIF(current_setting('app.invite_hash',true),''))
)
WITH CHECK (
  (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id(),ARRAY['owner','admin']))
  OR (accepted_by=clinic.current_user_id() AND lower(email)=lower(NULLIF(current_setting('app.email',true),'')))
);
CREATE POLICY invitations_delete ON clinic.clinic_invitations FOR DELETE TO clinic_app
USING (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id(),ARRAY['owner','admin']));

CREATE POLICY subscriptions_read ON clinic.clinic_subscriptions FOR SELECT TO clinic_app
USING (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id()));
CREATE POLICY subscriptions_create ON clinic.clinic_subscriptions FOR INSERT TO clinic_app
WITH CHECK (
  EXISTS (SELECT 1 FROM clinic.clinics c WHERE c.id=clinic_id AND c.owner_user_id=clinic.current_user_id())
  OR (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id(),ARRAY['owner','admin']))
);
CREATE POLICY subscriptions_update ON clinic.clinic_subscriptions FOR UPDATE TO clinic_app
USING (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id(),ARRAY['owner','admin']))
WITH CHECK (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id(),ARRAY['owner','admin']));

DO $$
DECLARE table_name text;
BEGIN
  FOREACH table_name IN ARRAY ARRAY['patients','services','professionals','anamneses','treatment_plans','evolutions','appointments'] LOOP
    EXECUTE format('DROP POLICY IF EXISTS clinic_app_access ON clinic.%I',table_name);
    EXECUTE format('DROP POLICY IF EXISTS clinic_tenant_access ON clinic.%I',table_name);
    EXECUTE format('DROP POLICY IF EXISTS clinic_tenant_read ON clinic.%I',table_name);
    EXECUTE format('DROP POLICY IF EXISTS clinic_tenant_admin_write ON clinic.%I',table_name);
    EXECUTE format('ALTER TABLE clinic.%I ENABLE ROW LEVEL SECURITY',table_name);
  END LOOP;
END $$;

DROP POLICY IF EXISTS patients_clinic_access ON clinic.patients;
DROP POLICY IF EXISTS appointments_clinic_access ON clinic.appointments;
DROP POLICY IF EXISTS services_clinic_read ON clinic.services;
DROP POLICY IF EXISTS services_clinic_admin_write ON clinic.services;
DROP POLICY IF EXISTS professionals_clinic_read ON clinic.professionals;
DROP POLICY IF EXISTS professionals_clinic_admin_write ON clinic.professionals;

CREATE POLICY patients_clinic_access ON clinic.patients FOR ALL TO clinic_app
USING (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id()))
WITH CHECK (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id()));
CREATE POLICY appointments_clinic_access ON clinic.appointments FOR ALL TO clinic_app
USING (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id()))
WITH CHECK (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id()));

CREATE POLICY services_clinic_read ON clinic.services FOR SELECT TO clinic_app
USING (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id()));
CREATE POLICY services_clinic_admin_write ON clinic.services FOR ALL TO clinic_app
USING (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id(),ARRAY['owner','admin']))
WITH CHECK (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id(),ARRAY['owner','admin']));
CREATE POLICY professionals_clinic_read ON clinic.professionals FOR SELECT TO clinic_app
USING (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id()));
CREATE POLICY professionals_clinic_admin_write ON clinic.professionals FOR ALL TO clinic_app
USING (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id(),ARRAY['owner','admin']))
WITH CHECK (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id(),ARRAY['owner','admin']));

DO $$
DECLARE table_name text;
BEGIN
  FOREACH table_name IN ARRAY ARRAY['anamneses','treatment_plans','evolutions'] LOOP
    EXECUTE format(
      'CREATE POLICY clinic_tenant_access ON clinic.%I FOR ALL TO clinic_app USING (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id(),ARRAY[''owner'',''admin'',''professional''])) WITH CHECK (clinic_id=clinic.current_clinic_id() AND clinic.has_role(clinic_id,clinic.current_user_id(),ARRAY[''owner'',''admin'',''professional'']))',
      table_name
    );
  END LOOP;
END $$;

GRANT SELECT,INSERT,UPDATE,DELETE ON clinic.patients,clinic.services,clinic.professionals,clinic.anamneses,clinic.treatment_plans,clinic.evolutions,clinic.appointments TO clinic_app;
GRANT EXECUTE ON FUNCTION clinic.has_role(uuid,uuid,text[]) TO clinic_app;

COMMIT;
