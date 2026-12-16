"""Organization membership schema and a one-time migration for legacy companies."""

from __future__ import annotations

import threading

from sqlalchemy import text

from backend.database import engine

_lock = threading.Lock()
_ready = False


def ensure_company_schema() -> None:
    global _ready
    if _ready:
        return
    with _lock:
        if _ready:
            return
        with engine.begin() as connection:
            connection.execute(text("SELECT pg_advisory_xact_lock(675442061)"))
            for statement in (
                """
                CREATE TABLE IF NOT EXISTS public.organizations (
                    id UUID PRIMARY KEY,
                    name VARCHAR(200) NOT NULL,
                    description TEXT,
                    contact_email VARCHAR(255),
                    contact_phone VARCHAR(50),
                    website TEXT,
                    created_by UUID REFERENCES public.users(id) ON DELETE SET NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    is_active BOOLEAN NOT NULL DEFAULT TRUE,
                    energy_warning_threshold DOUBLE PRECISION NOT NULL DEFAULT 5,
                    energy_failure_threshold DOUBLE PRECISION NOT NULL DEFAULT 15,
                    CHECK (energy_warning_threshold >= 0),
                    CHECK (energy_failure_threshold >= energy_warning_threshold)
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS public.organization_members (
                    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
                    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
                    role VARCHAR(20) NOT NULL DEFAULT 'developer'
                        CHECK (role IN ('owner', 'manager', 'developer', 'viewer')),
                    is_active BOOLEAN NOT NULL DEFAULT TRUE,
                    joined_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (organization_id, user_id)
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS public.organization_invitations (
                    id UUID PRIMARY KEY,
                    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
                    email VARCHAR(255) NOT NULL,
                    role VARCHAR(20) NOT NULL CHECK (role IN ('manager', 'developer', 'viewer')),
                    token_hash VARCHAR(64) NOT NULL UNIQUE,
                    invited_by UUID REFERENCES public.users(id) ON DELETE SET NULL,
                    status VARCHAR(20) NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'accepted', 'revoked', 'expired')),
                    expires_at TIMESTAMPTZ NOT NULL,
                    accepted_at TIMESTAMPTZ,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS public.project_assignments (
                    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
                    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
                    role VARCHAR(20) NOT NULL DEFAULT 'developer'
                        CHECK (role IN ('developer', 'viewer')),
                    assigned_by UUID REFERENCES public.users(id) ON DELETE SET NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (project_id, user_id)
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS public.organization_activity_logs (
                    id UUID PRIMARY KEY,
                    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
                    actor_id UUID REFERENCES public.users(id) ON DELETE SET NULL,
                    action VARCHAR(100) NOT NULL,
                    target_type VARCHAR(50) NOT NULL,
                    target_id TEXT,
                    details JSONB NOT NULL DEFAULT '{}'::jsonb,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS public.company_ci_integrations (
                    id UUID PRIMARY KEY,
                    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
                    project_id UUID NOT NULL UNIQUE REFERENCES public.projects(id) ON DELETE CASCADE,
                    repository_url TEXT NOT NULL,
                    branch_name VARCHAR(255) NOT NULL DEFAULT 'main',
                    is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                    warning_threshold INTEGER NOT NULL DEFAULT 1 CHECK (warning_threshold >= 0),
                    failure_threshold INTEGER NOT NULL DEFAULT 5 CHECK (failure_threshold > warning_threshold),
                    token_hash VARCHAR(64) NOT NULL UNIQUE,
                    created_by UUID REFERENCES public.users(id) ON DELETE SET NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """,
                "ALTER TABLE public.projects ADD COLUMN IF NOT EXISTS organization_id UUID",
                "ALTER TABLE public.projects ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ",
                "ALTER TABLE public.projects ADD COLUMN IF NOT EXISTS created_by UUID REFERENCES public.users(id) ON DELETE SET NULL",
                "ALTER TABLE public.projects ADD COLUMN IF NOT EXISTS organization_status VARCHAR(20) NOT NULL DEFAULT 'active'",
                "ALTER TABLE public.ci_pipeline_runs ADD COLUMN IF NOT EXISTS integration_id UUID",
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM pg_constraint
                        WHERE conname = 'projects_organization_id_fkey'
                          AND conrelid = 'public.projects'::regclass
                    ) THEN
                        ALTER TABLE public.projects ADD CONSTRAINT projects_organization_id_fkey
                            FOREIGN KEY (organization_id) REFERENCES public.organizations(id) ON DELETE CASCADE;
                    END IF;
                END
                $$
                """,
                "CREATE INDEX IF NOT EXISTS organization_members_user_idx ON public.organization_members (user_id, is_active)",
                "CREATE INDEX IF NOT EXISTS organization_members_org_idx ON public.organization_members (organization_id, role)",
                "CREATE INDEX IF NOT EXISTS organization_invitations_org_idx ON public.organization_invitations (organization_id, created_at DESC)",
                "CREATE INDEX IF NOT EXISTS project_assignments_user_idx ON public.project_assignments (user_id, project_id)",
                "CREATE INDEX IF NOT EXISTS projects_organization_idx ON public.projects (organization_id, updated_at DESC)",
                "CREATE INDEX IF NOT EXISTS organization_activity_logs_idx ON public.organization_activity_logs (organization_id, created_at DESC)",
                "CREATE INDEX IF NOT EXISTS ci_integrations_org_idx ON public.company_ci_integrations (organization_id, project_id)",
                """
                CREATE UNIQUE INDEX IF NOT EXISTS organization_invitations_pending_email_idx
                ON public.organization_invitations (organization_id, lower(email))
                WHERE status = 'pending'
                """,
                "ALTER TABLE public.organizations ENABLE ROW LEVEL SECURITY",
                "ALTER TABLE public.organization_members ENABLE ROW LEVEL SECURITY",
                "ALTER TABLE public.organization_invitations ENABLE ROW LEVEL SECURITY",
                "ALTER TABLE public.project_assignments ENABLE ROW LEVEL SECURITY",
                "ALTER TABLE public.organization_activity_logs ENABLE ROW LEVEL SECURITY",
                "ALTER TABLE public.company_ci_integrations ENABLE ROW LEVEL SECURITY",
            ):
                connection.execute(text(statement))

            connection.execute(
                text(
                    """
                    INSERT INTO public.organizations (id, name, created_by, created_at)
                    SELECT gen_random_uuid(), MIN(trim(u.company_name)),
                           (array_agg(u.id ORDER BY u.created_at NULLS LAST, u.id))[1],
                           COALESCE(MIN(u.created_at), NOW())
                    FROM public.users u
                    WHERE u.account_type = 'company'
                      AND NULLIF(trim(u.company_name), '') IS NOT NULL
                      AND NOT EXISTS (
                          SELECT 1 FROM public.organizations o
                          WHERE lower(trim(o.name)) = lower(trim(u.company_name))
                      )
                    GROUP BY lower(trim(u.company_name))
                    """
                )
            )
            connection.execute(
                text(
                    """
                    INSERT INTO public.organization_members
                        (organization_id, user_id, role, is_active, joined_at)
                    SELECT o.id, u.id,
                           CASE WHEN ROW_NUMBER() OVER (
                               PARTITION BY o.id ORDER BY u.created_at NULLS LAST, u.id
                           ) = 1 THEN 'owner' ELSE 'developer' END,
                           u.is_active,
                           COALESCE(u.created_at, NOW())
                    FROM public.users u
                    JOIN public.organizations o
                      ON lower(trim(o.name)) = lower(trim(u.company_name))
                    WHERE u.account_type = 'company'
                      AND NULLIF(trim(u.company_name), '') IS NOT NULL
                    ON CONFLICT (organization_id, user_id) DO NOTHING
                    """
                )
            )
            connection.execute(
                text(
                    """
                    UPDATE public.projects p
                    SET organization_id = o.id
                    FROM public.users u
                    JOIN public.organization_members om ON om.user_id = u.id
                    JOIN public.organizations o ON o.id = om.organization_id
                    WHERE p.user_id = u.id AND p.organization_id IS NULL
                      AND u.account_type = 'company'
                    """
                )
            )
            connection.execute(
                text(
                    """
                    INSERT INTO public.project_assignments (project_id, user_id, role, assigned_by)
                    SELECT p.id, p.user_id, 'developer', p.user_id
                    FROM public.projects p
                    WHERE p.organization_id IS NOT NULL
                    ON CONFLICT (project_id, user_id) DO NOTHING
                    """
                )
            )
        _ready = True
