"""Database schema and connection helper."""
import psycopg
from psycopg.rows import dict_row

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS users (
      id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      email TEXT NOT NULL UNIQUE,
      password_hash TEXT NOT NULL,
      is_staff BOOLEAN NOT NULL DEFAULT false,
      must_change_password BOOLEAN NOT NULL DEFAULT true,
      disabled BOOLEAN NOT NULL DEFAULT false,
      created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      last_login_at TIMESTAMPTZ)""",
    """CREATE TABLE IF NOT EXISTS tenants (
      id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      name TEXT NOT NULL,
      created_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    """CREATE TABLE IF NOT EXISTS tenant_members (
      tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
      user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      PRIMARY KEY (tenant_id, user_id))""",
    # Where a client's sales data comes from. Phase 1: a Shopify store.
    """CREATE TABLE IF NOT EXISTS tenant_sources (
      tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
      kind TEXT NOT NULL CHECK (kind IN ('shopify')),
      ref TEXT NOT NULL,
      PRIMARY KEY (tenant_id, kind))""",
    # The countries staff have chosen for a client, and which are reported region by region.
    """CREATE TABLE IF NOT EXISTS tenant_countries (
      tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
      country CHAR(2) NOT NULL,
      split_by_region BOOLEAN NOT NULL DEFAULT false,
      PRIMARY KEY (tenant_id, country))""",
    # Only a hash of the session token is stored, so a database leak cannot be replayed.
    """CREATE TABLE IF NOT EXISTS sessions (
      token_hash TEXT PRIMARY KEY,
      user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      expires_at TIMESTAMPTZ NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS login_attempts (
      id BIGSERIAL PRIMARY KEY,
      email_key TEXT NOT NULL,
      ip TEXT,
      at TIMESTAMPTZ NOT NULL DEFAULT now(),
      ok BOOLEAN NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS login_attempts_email_at ON login_attempts (email_key, at)",
    "CREATE INDEX IF NOT EXISTS login_attempts_ip_at ON login_attempts (ip, at)",
    """CREATE TABLE IF NOT EXISTS audit_log (
      id BIGSERIAL PRIMARY KEY,
      at TIMESTAMPTZ NOT NULL DEFAULT now(),
      actor_user_id UUID,
      action TEXT NOT NULL,
      detail JSONB NOT NULL DEFAULT '{}'::jsonb)""",
    # One row per staff password reset applied from the environment, so each is applied once.
    """CREATE TABLE IF NOT EXISTS staff_resets (
      fingerprint TEXT PRIMARY KEY,
      applied_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    # Emailed "forgot password" links. Only a hash of the link's token is stored.
    """CREATE TABLE IF NOT EXISTS password_resets (
      token_hash TEXT PRIMARY KEY,
      user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      expires_at TIMESTAMPTZ NOT NULL,
      used_at TIMESTAMPTZ)""",
    # Every "forgot password" request, to limit how often links can be asked for.
    """CREATE TABLE IF NOT EXISTS reset_requests (
      id BIGSERIAL PRIMARY KEY,
      email_key TEXT NOT NULL,
      ip TEXT,
      at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    "CREATE INDEX IF NOT EXISTS reset_requests_at ON reset_requests (at)",
    # Filed returns staff upload for a client to download. country is a two-letter code, or EU for IOSS / OSS.
    """CREATE TABLE IF NOT EXISTS tenant_returns (
      id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
      country TEXT NOT NULL,
      period_from DATE NOT NULL,
      period_to DATE NOT NULL,
      label TEXT NOT NULL,
      filename TEXT NOT NULL,
      content_type TEXT NOT NULL,
      size INTEGER NOT NULL,
      data BYTEA NOT NULL,
      uploaded_by UUID,
      uploaded_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    "CREATE INDEX IF NOT EXISTS tenant_returns_tenant ON tenant_returns (tenant_id, period_to)",
]


# Columns added after the tables first shipped.
ADDED_COLUMNS = [
    # The client's account in the CRM, and what the CRM last said about their services.
    "ALTER TABLE tenants ADD COLUMN IF NOT EXISTS crm_account_id TEXT",
    "CREATE UNIQUE INDEX IF NOT EXISTS tenants_crm_account ON tenants (crm_account_id)",
    """CREATE TABLE IF NOT EXISTS crm_services (
      account_id TEXT NOT NULL,
      jurisdiction TEXT NOT NULL,
      frequency TEXT NOT NULL,
      registration_date DATE,
      seen_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    # The currency the country's return is filed in. NULL means the store's own currency.
    "ALTER TABLE tenant_countries ADD COLUMN IF NOT EXISTS filing_currency CHAR(3)",
    # Percent VAT included in prices when Shopify charges none (e.g. 21.00); NULL = use what Shopify charged.
    "ALTER TABLE tenant_countries ADD COLUMN IF NOT EXISTS vat_included_rate NUMERIC(5,2)",
    # How often the country's return is filed: monthly, two_monthly, quarterly, six_monthly, annual. NULL = not set.
    "ALTER TABLE tenant_countries ADD COLUMN IF NOT EXISTS filing_frequency TEXT",
    # Which EU scheme the client files under: ioss (monthly), oss (quarterly) or both. NULL = not set.
    "ALTER TABLE tenants ADD COLUMN IF NOT EXISTS eu_scheme TEXT",
    # States or regions the client is registered in (e.g. US states), shown one by one in the report.
    "ALTER TABLE tenant_countries ADD COLUMN IF NOT EXISTS registered_regions TEXT[]",
    # The date the client's registration takes effect: the first return period starts here.
    "ALTER TABLE tenant_countries ADD COLUMN IF NOT EXISTS registered_from DATE",
    # Steps of each filing that someone has marked done (filings themselves are worked out).
    """CREATE TABLE IF NOT EXISTS filing_steps (
      tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
      code TEXT NOT NULL,
      period_from DATE NOT NULL,
      step TEXT NOT NULL,
      done_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      done_by UUID,
      PRIMARY KEY (tenant_id, code, period_from, step))""",
    # What the client said about each calculation. Only ever added to, and tied to the exact file.
    """CREATE TABLE IF NOT EXISTS filing_decisions (
      id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
      code TEXT NOT NULL,
      period_from DATE NOT NULL,
      file_id UUID NOT NULL,
      filename TEXT NOT NULL,
      file_sha256 TEXT NOT NULL,
      decision TEXT NOT NULL CHECK (decision IN ('approved', 'issue')),
      comment TEXT,
      by_user UUID,
      by_email TEXT NOT NULL,
      by_staff BOOLEAN NOT NULL,
      at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    "CREATE INDEX IF NOT EXISTS filing_decisions_filing ON filing_decisions (tenant_id, code, period_from, id)",
    # Files kept per client: filed returns and anything else staff upload, shared with the client or internal.
    "ALTER TABLE tenant_returns ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'return'",
    "ALTER TABLE tenant_returns ADD COLUMN IF NOT EXISTS visible_to_client BOOLEAN NOT NULL DEFAULT true",
    "ALTER TABLE tenant_returns ALTER COLUMN country DROP NOT NULL",
    "ALTER TABLE tenant_returns ALTER COLUMN period_from DROP NOT NULL",
    "ALTER TABLE tenant_returns ALTER COLUMN period_to DROP NOT NULL",
]


def connect(database_url):
    return psycopg.connect(database_url, row_factory=dict_row)


def migrate(database_url):
    with connect(database_url) as conn:
        for statement in SCHEMA + ADDED_COLUMNS:
            conn.execute(statement)
