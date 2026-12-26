# StaySafe migration, role and TLS cutover

## Ordinary schema migration to revision 0009

Revision `0009_phase11_ledger_audit_guard` depends on `0008_phase10_reporting`. It creates one PL/pgSQL trigger function and three statement-level triggers on `payments`, `financial_adjustments` and `audit_logs`. The migration changes metadata, with no historical row rewrite or backfill. PostgreSQL takes a table lock for `CREATE TRIGGER` that conflicts with writes. Apply during a brief write pause with a short session lock timeout. A lock timeout should abort the transaction and leave revision 0008 intact. [PostgreSQL table lock modes](https://www.postgresql.org/docs/current/explicit-locking.html).

1. Confirm the approved development target on the operator connection using `SELECT current_database(), current_user, current_schema();`. Verify `StaySafe`, the planned migration principal and schema `public`. Read `public.alembic_version`. At revision 0008, check that all three protected tables exist, the trigger name and function signature are free, and the migration principal owns or has the required schema/table privileges. At revision 0009, verify objects and status before considering any change.
2. Quiesce application writers and record exact row counts for the protected tables. Confirm a current approved backup with a tested recovery path. If needed, take a custom archive from the VPS over its authorized local connection with PostgreSQL 19-compatible tools, `umask 077` and a private directory. Use the established encrypted backup storage. Check exit status, checksum, and the `pg_restore --list` inventory, including the application tables and revision table. Keep backups and credentials out of the repository. [pg_dump documentation](https://www.postgresql.org/docs/current/app-pgdump.html).
3. Render and review the delta with `uv run alembic upgrade 0008_phase10_reporting:0009_phase11_ledger_audit_guard --sql`. For a bounded operator application, prepend a psql session preamble to that generated script. Use `psql -X -v ON_ERROR_STOP=1 -f <reviewed-script>` on the approved migration connection. The preamble should set `search_path = public`, `lock_timeout = '3s'`, and `statement_timeout = '30s'`. Within the script's generated transaction, check `current_database()`, `current_schema()` and the expected revision again, then acquire `SHARE ROW EXCLUSIVE` locks on the three named public tables in a fixed order before the first DDL. The reviewed script needs to abort if any check fails.
4. Verify revision 0009 in `public.alembic_version`, three enabled triggers bound to the intended public function, unchanged protected table counts during the write pause, and readiness from the running application. Exercise positive financial operations and denied modifications in fixture schemas as both roles. Validate the ordinary tables and permissions through the catalog. Resume writers after the metadata checks.
5. If DDL fails, roll back the transaction and recheck the ordinary revision, triggers and counts before retrying. If a committed change must be undone, review the 0009-to-0008 downgrade with approval. It removes the trigger guards and function and returns the revision marker. Restore or point-in-time recovery is reserved for confirmed data loss or corruption under the existing recovery runbook.

This session has no PostgreSQL 19 backup tools detected locally and no verified archive for the ordinary schema. The ordinary migration has conditional authorization. Its verified backup and write-pause conditions remain open.

An operator with approved access can use the following sequence. The service names stand for operator-configured entries in a private libpq service file. Confirm that the recovery service points to an authorized, empty recovery location with the required extension available. Preserve the archive and verification output in the established private backup store.

```bash
set -e
umask 077
pg_dump --dbname='service=stayeasy-backup' --format=custom --file=staysafe-pre-0009.dump
sha256sum staysafe-pre-0009.dump
pg_restore --list staysafe-pre-0009.dump
pg_restore --dbname='service=stayeasy-isolated-recovery' --single-transaction \
  --exit-on-error --no-owner --no-privileges staysafe-pre-0009.dump
```

Record the backup timestamp, checksum and restore result. Compare the restored revision and protected-table counts against the recorded source snapshot. Stop the deployed application writers and any scheduled workers for the approved window. Confirm their paused state through the service operator before beginning DDL.

## Database roles

Reuse the existing StayEasy table owner as the migration role if the administrator verifies it is project-scoped and suitable. Keep its URL in `STAYEASY_DATABASE_MIGRATION_URL`. The runtime needs a separate login. The role probes in the preceding audit showed `appuser` as the runtime and owner of protected tables with `CREATEDB`. Inventory current membership, ownership and effective privileges after reconnecting. In particular, verify that the new login does not inherit rights from an owner role or from a broad `PUBLIC` grant.

The following is the proposed role setup for the authorized database administrator, assuming a suitable restricted login is absent. Run it only on the reviewed `StaySafe` deployment. `\password` is a psql prompt for setting a password without placing its value in the SQL script or shell history.

```sql
CREATE ROLE stayeasy_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
  NOINHERIT NOREPLICATION NOBYPASSRLS;
\password stayeasy_runtime
GRANT CONNECT ON DATABASE "StaySafe" TO stayeasy_runtime;
GRANT USAGE ON SCHEMA public TO stayeasy_runtime;

GRANT SELECT ON public.audit_logs, public.booking_occupants, public.bookings,
  public.financial_adjustments, public.floors, public.guest_identification_references,
  public.guests, public.hotels, public.idempotency_records, public.login_attempts,
  public.payments, public.permissions, public.role_permissions, public.roles,
  public.room_allocations, public.room_operational_condition_history, public.room_types,
  public.rooms, public.staff_permission_overrides, public.staff_roles,
  public.staff_sessions, public.staff_users, public.stay_room_assignments
TO stayeasy_runtime;

GRANT INSERT ON public.audit_logs, public.booking_occupants, public.bookings,
  public.financial_adjustments, public.floors, public.guest_identification_references,
  public.guests, public.hotels, public.idempotency_records, public.login_attempts,
  public.payments, public.role_permissions, public.room_allocations,
  public.room_operational_condition_history, public.room_types, public.rooms,
  public.staff_permission_overrides, public.staff_roles, public.staff_sessions,
  public.staff_users, public.stay_room_assignments
TO stayeasy_runtime;

GRANT UPDATE ON public.booking_occupants, public.bookings, public.floors,
  public.guest_identification_references, public.guests, public.hotels, public.login_attempts,
  public.role_permissions, public.room_allocations, public.room_types, public.rooms,
  public.staff_permission_overrides, public.staff_roles, public.staff_sessions,
  public.staff_users, public.stay_room_assignments
TO stayeasy_runtime;

GRANT UPDATE (updated_at) ON public.roles TO stayeasy_runtime;
GRANT DELETE ON public.booking_occupants, public.login_attempts,
  public.role_permissions, public.staff_roles, public.staff_sessions
TO stayeasy_runtime;
```

The column grant on `roles` allows PostgreSQL's administrator row lock. Refunds and reversals use the booking row lock and require only SELECT and INSERT on the append-only payment ledger. The role that provisions isolated fixtures needs CREATE on `StaySafe`. The runtime uses the same database and receives grants only on that run's schema during setup. Use the authenticated runtime URL for the application and application-side integration calls. The fixture suite tests denied schema DDL and ledger or audit mutations through that login. [PostgreSQL role creation](https://www.postgresql.org/docs/current/sql-createrole.html) and [PostgreSQL locking SELECT privilege rules](https://www.postgresql.org/docs/current/sql-select.html).

## Authenticated PostgreSQL TLS

1. Inspect `SHOW ssl`, the server certificate settings, and the connecting session's `pg_stat_ssl` row. Both application URLs currently use an IP address. Install a server certificate with the configured IP address in an IP SAN, or use an approved private DNS name matching a DNS SAN. Provide the issuing CA trust bundle to the application. [libpq TLS verification](https://www.postgresql.org/docs/19/libpq-ssl.html).
2. If the server needs configuration, obtain authorized VPS operator access. Install the server certificate and its chain and the private key with PostgreSQL-readable ownership and restricted permissions. Configure `ssl = on`, `ssl_cert_file` and `ssl_key_file`. Use a narrowly scoped `hostssl` rule for `StaySafe`, the approved application client network and the project logins. Keep password authentication at the approved SCRAM setting. Ensure an earlier broad `host` rule does not allow the same logins to bypass the encrypted rule. [PostgreSQL server TLS](https://www.postgresql.org/docs/19/ssl-tcp.html).
3. Inspect `pg_settings.context` and `pending_restart` on the VPS for the changed settings. Reload for `sighup` settings and HBA changes. Schedule a restart if the running build reports a postmaster-context setting or requires one. Verify PostgreSQL accepted the files and inspect `pg_hba_file_rules` for errors with authorized diagnostic access. [PostgreSQL connection configuration](https://www.postgresql.org/docs/19/runtime-config-connection.html).
4. Set `sslmode=verify-full` and a trusted `sslrootcert` on both application connections. Verify the negotiated TLS version and cipher with the live session's `pg_stat_ssl` entry. In a controlled client probe, validate that an incorrect CA or mismatched hostname is rejected. Restart the application pool so sessions negotiate the new settings, then run readiness and the scoped PostgreSQL regressions.

The preceding audit observed unencrypted sessions. The final read-only catalog query confirmed the current session was unencrypted and the server reports the ssl setting as reloadable. Certificate identity and trust still need operator verification. The VPS and HBA changes require separate operator authorization.
