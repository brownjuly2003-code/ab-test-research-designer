"""Versioned PostgreSQL schema migrations — the upgrade path the schema never had.

``CREATE TABLE IF NOT EXISTS`` (all ``_init_db`` ever ran) creates a *missing* table but is a
no-op on an existing one. So a column added to a table that already exists never reaches a
database provisioned before it. That is not hypothetical: ``occurred_at`` was added to
``exposures`` and ``conversions`` on 2026-06-26 (b15f7bb2); both tables were created on
2026-06-14 (5b9e60b5). Any PostgreSQL database provisioned in that window silently lacks the
column and fails on the first ingestion write — while ``/readyz`` reported green, because it
compared the code's ``schema_version`` constant against the very same constant read back off
the repository object.

Two things fix that, and both live here:

* the missing statements, as explicit numbered migrations;
* the applied version, recorded **in the database**, so readiness compares a fact against an
  expectation instead of a constant against itself.

Fresh databases still get their objects from ``_init_db`` (idempotent CREATE TABLE / CREATE
INDEX IF NOT EXISTS), and every migration below is written to be a no-op on them.

Adding a migration: append a ``Migration`` with the next version, keep every statement
idempotent (``IF NOT EXISTS`` / a ``WHERE`` that matches nothing on a current schema), and let
``EXPECTED_POSTGRES_SCHEMA_VERSION`` follow the last entry. Never edit a shipped migration —
databases that already applied it will not run it again.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

# Serialises migration runs across replicas: two instances booting at once must not race the
# same ALTER. The key is arbitrary, only its uniqueness to this app matters ("ABMG").
MIGRATION_ADVISORY_LOCK_KEY: Final[int] = 0x4142_4D47

SCHEMA_MIGRATIONS_DDL: Final[str] = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL
)
"""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    statements: tuple[str, ...]


POSTGRES_MIGRATIONS: Final[tuple[Migration, ...]] = (
    Migration(
        version=14,
        name="event_time_occurred_at",
        statements=(
            # A database created before 2026-06-26 has exposures/conversions without
            # occurred_at. Backfill it from created_at — for rows recorded before event time
            # existed, ingestion time is the only event time we have — and then restore the
            # NOT NULL that the current schema declares. On a fresh database the column is
            # already there, the UPDATE matches nothing, and SET NOT NULL is a no-op.
            "ALTER TABLE exposures ADD COLUMN IF NOT EXISTS occurred_at TEXT",
            "UPDATE exposures SET occurred_at = created_at WHERE occurred_at IS NULL",
            "ALTER TABLE exposures ALTER COLUMN occurred_at SET NOT NULL",
            "ALTER TABLE conversions ADD COLUMN IF NOT EXISTS occurred_at TEXT",
            "UPDATE conversions SET occurred_at = created_at WHERE occurred_at IS NULL",
            "ALTER TABLE conversions ALTER COLUMN occurred_at SET NOT NULL",
        ),
    ),
    Migration(
        version=15,
        name="webhook_outbox",
        statements=(
            # F-09: deliveries become a durable outbox. A worker claims due rows
            # under a lease, so retries survive restarts and replicas do not race
            # the same row. Rows mid-flight on an old build become due immediately
            # (epoch fallback sorts before any real ISO timestamp).
            "ALTER TABLE webhook_deliveries ADD COLUMN IF NOT EXISTS next_attempt_at TEXT",
            "ALTER TABLE webhook_deliveries ADD COLUMN IF NOT EXISTS lease_expires_at TEXT",
            (
                "UPDATE webhook_deliveries "
                "SET next_attempt_at = COALESCE(last_attempt_at, '1970-01-01T00:00:00+00:00') "
                "WHERE next_attempt_at IS NULL AND status IN ('pending', 'retrying')"
            ),
            (
                "CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_due "
                "ON webhook_deliveries (status, next_attempt_at)"
            ),
        ),
    ),
    Migration(
        version=16,
        name="api_key_scope_admin_to_write",
        statements=(
            # Issued API keys never granted operator privileges; scope=admin was a
            # misleading write label (audit F-09). Bootstrap/operator access is
            # AB_ADMIN_TOKEN only. Idempotent: no-op when no legacy rows remain.
            "UPDATE api_keys SET scope = 'write' WHERE scope = 'admin'",
        ),
    ),
    Migration(
        version=17,
        name="conversions_value_double_precision",
        statements=(
            # PostgreSQL REAL is float4; SQLite REAL is float64. Metric values near 1e9
            # with modest scatter were truncated on ingest, so stable centered moments
            # (centered_sxx/syy/sxy) collapsed to 0. Promote conversions.value only.
            # Idempotent: no-op when _init_db already created DOUBLE PRECISION.
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1
                    FROM information_schema.columns
                    WHERE table_schema = current_schema()
                      AND table_name = 'conversions'
                      AND column_name = 'value'
                      AND data_type = 'real'
                ) THEN
                    ALTER TABLE conversions
                        ALTER COLUMN value TYPE DOUBLE PRECISION;
                END IF;
            END $$
            """,
        ),
    ),
    Migration(
        version=18,
        name="api_key_role",
        statements=(
            # I-01: an issued key may carry the approval role its holder decides
            # under, so a recorded decision can say the role came from a
            # credential instead of the frozen policy's first role. Nullable:
            # keys issued before this column keep the policy default.
            "ALTER TABLE api_keys ADD COLUMN IF NOT EXISTS role TEXT",
        ),
    ),
    Migration(
        version=19,
        name="webhook_delivery_order",
        statements=(
            # A worker needs the earliest row across both statuses without sorting the backlog.
            "CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_ready "
            "ON webhook_deliveries (next_attempt_at, id) "
            "WHERE status IN ('pending', 'retrying') AND next_attempt_at IS NOT NULL",
        ),
    ),
    Migration(
        version=20,
        name="unschedule_manual_webhook_tests",
        statements=(
            # Migration 15 also queued interrupted synchronous tests. Clear
            # their leases so a stale worker cannot schedule another retry.
            "UPDATE webhook_deliveries AS d "
            "SET next_attempt_at = NULL, lease_expires_at = NULL "
            "FROM audit_log AS a "
            "WHERE d.next_attempt_at IS NOT NULL AND d.status IN ('pending', 'retrying') "
            "AND a.id = d.event_id AND a.action = 'webhook.test'",
        ),
    ),
)

# What the running code requires the database to be. Readiness compares the version actually
# recorded in the database against this; a mismatch means "do not serve traffic".
EXPECTED_POSTGRES_SCHEMA_VERSION: Final[int] = POSTGRES_MIGRATIONS[-1].version


def pending_migrations(applied_version: int) -> tuple[Migration, ...]:
    """Migrations newer than ``applied_version``, in ascending order."""
    return tuple(migration for migration in POSTGRES_MIGRATIONS if migration.version > applied_version)


def read_applied_schema_version(connection: Any) -> int:
    """Highest migration version recorded in the database; 0 when the table is empty.

    Assumes ``schema_migrations`` exists — call ``apply_pending_migrations`` (which creates it)
    at startup before anything reads this.
    """
    row = connection.execute("SELECT COALESCE(MAX(version), 0) AS version FROM schema_migrations").fetchone()
    if row is None:
        return 0
    return int(row["version"])


def apply_pending_migrations(connection: Any, *, applied_at: str) -> tuple[int, ...]:
    """Bring the database up to ``EXPECTED_POSTGRES_SCHEMA_VERSION``. Returns versions applied.

    Hold the lock until the caller commits the new version or rolls back.
    A failed statement aborts the transaction, so an explicit unlock could
    mask the original error and leave a pooled session holding the lock.
    """
    connection.execute("SELECT pg_advisory_xact_lock(?)", (MIGRATION_ADVISORY_LOCK_KEY,))
    connection.execute(SCHEMA_MIGRATIONS_DDL)
    applied: list[int] = []
    for migration in pending_migrations(read_applied_schema_version(connection)):
        for statement in migration.statements:
            connection.execute(statement)
        connection.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
            (migration.version, migration.name, applied_at),
        )
        applied.append(migration.version)
    return tuple(applied)
