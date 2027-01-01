#!/usr/bin/env bash
# Run on the authorized PostgreSQL VPS as its local postgres OS user.
set -Eeuo pipefail
umask 077

die() { printf '%s\n' "$*" >&2; exit 1; }

[[ $(id -un) == postgres ]] || die "Run this on the VPS as the local postgres OS user."
unset PGHOST PGHOSTADDR PGPORT PGDATABASE PGUSER PGSERVICE PGSERVICEFILE PGOPTIONS PGPASSWORD
bin=${STAYEASY_PG_BIN_DIR:-/usr/lib/postgresql/19/bin}
source_socket=${STAYEASY_PG_SOCKET_DIR:-/var/run/postgresql}
source_port=${STAYEASY_PG_PORT:-5432}
backup_root=${STAYEASY_BACKUP_DIR:-"$HOME/stayeasy-backups"}
scratch_root=${STAYEASY_RECOVERY_TMPDIR:-/dev/shm}
revision=0008_phase10_reporting

for tool in psql pg_dump pg_restore initdb pg_ctl; do
    [[ -x "$bin/$tool" ]] || die "Missing $bin/$tool. Use the VPS's installed PostgreSQL 19 binaries."
done
command -v gpg >/dev/null || die "GnuPG is required to encrypt the retained archive."
[[ "$source_socket" == /* && "$source_port" =~ ^[0-9]+$ ]] ||
    die "Select the source PostgreSQL Unix socket directory and numeric port."
if [[ "$scratch_root" == /dev/shm && $(wc -l </proc/swaps) -gt 1 ]]; then
    die "Use an approved encrypted scratch directory set via STAYEASY_RECOVERY_TMPDIR when swap is enabled."
fi
[[ -d "$scratch_root" && -w "$scratch_root" ]] ||
    die "The approved scratch directory is unavailable to postgres."
[[ "$scratch_root" =~ ^/[a-zA-Z0-9_./-]+$ && ${#scratch_root} -le 65 ]] ||
    die "Use a short absolute scratch path with letters, digits, slashes, dots, underscores or hyphens."

source=("$bin/psql" -X -w -v ON_ERROR_STOP=1 -h "$source_socket" -p "$source_port" -U postgres -d StaySafe)
export PGAPPNAME=stayeasy-cutover-backup
source_sql() { PGOPTIONS='-c default_transaction_read_only=on' "${source[@]}" "$@"; }

verify_source_and_drain() {
    local identity other_clients lock_holders
    identity=$(source_sql -At -F '|' -c "
        SELECT current_database(), current_schemas(false)::text,
               current_setting('server_version_num')::int / 10000,
               (SELECT string_agg(version_num, ',' ORDER BY version_num) FROM public.alembic_version),
               (SELECT e.extversion FROM pg_catalog.pg_extension e
                JOIN pg_catalog.pg_namespace n ON n.oid=e.extnamespace
                WHERE e.extname='btree_gist' AND n.nspname='public')")
    [[ "$identity" == "StaySafe|{public}|19|$revision|1.9" ]] ||
        die "Source identity, revision or extension differs from the verified preflight."
    other_clients=$(source_sql -Atc "
        SELECT count(*) FROM pg_catalog.pg_stat_activity
        WHERE datname = current_database() AND pid <> pg_backend_pid()
          AND backend_type = 'client backend'
          AND NOT (application_name = 'stayeasy-cutover-monitor'
                   AND usename = current_user AND client_addr IS NULL)")
    lock_holders=$(source_sql -Atc "
        SELECT count(DISTINCT l.pid) FROM pg_catalog.pg_locks l
        JOIN pg_catalog.pg_class c ON c.oid=l.relation
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE l.database=(SELECT oid FROM pg_catalog.pg_database WHERE datname=current_database())
          AND n.nspname='public' AND l.pid<>pg_backend_pid() AND l.granted
          AND l.mode IN ('RowExclusiveLock','ShareUpdateExclusiveLock','ShareRowExclusiveLock',
                         'ExclusiveLock','AccessExclusiveLock')")
    [[ "$other_clients" == 0 && "$lock_holders" == 0 ]] ||
        die "Source is active. Identify the connections or locks and hold the backup."
}

verify_source_and_drain
source_size=$(source_sql -Atc 'SELECT pg_catalog.pg_database_size(current_database())')
scratch_free=$(df -PB1 "$scratch_root" | awk 'NR==2 {print $4}')
[[ "$scratch_free" =~ ^[0-9]+$ ]] && ((scratch_free >= source_size * 3 + 134217728)) ||
    die "Scratch space is too small. Select an approved encrypted scratch directory."
read -rp "Confirm the StayEasy API, jobs, and other writers are paused (type PAUSED): " paused
[[ "$paused" == PAUSED ]] || die "Writer pause was not confirmed."
read -rsp "Enter a unique backup passphrase from your approved secret store: " archive_passphrase
printf '\n'
read -rsp "Confirm the backup passphrase: " archive_confirmation
printf '\n'
[[ -n "$archive_passphrase" && "$archive_passphrase" == "$archive_confirmation" ]] ||
    die "The backup passphrases did not match."
unset archive_confirmation

install -d -m 700 -- "$backup_root"
backup_id="staysafe-pre-0015-$(date -u +%Y%m%dT%H%M%SZ)"
backup_dir="$backup_root/$backup_id"
mkdir -m 700 -- "$backup_dir"
scratch=$(mktemp -d "$scratch_root/se.XXXXXXXX")
restore_port=55432
socket_dir="$scratch/s"
cleanup() {
    if [[ -f "$scratch/data/postmaster.pid" ]]; then
        if ! "$bin/pg_ctl" -D "$scratch/data" -m fast -w stop >>"$backup_dir/drill.log" 2>&1; then
            printf 'Temporary cluster shutdown failed. Its private recovery directory is %s\n' "$scratch" >&2
            return 1
        fi
    fi
    if [[ -f "$scratch/postgres.log" ]]; then
        cp -- "$scratch/postgres.log" "$backup_dir/recovery-postgres.log"
    fi
    if [[ -d "$scratch/gpg" ]] && command -v gpgconf >/dev/null; then
        gpgconf --homedir "$scratch/gpg" --kill gpg-agent >>"$backup_dir/drill.log" 2>&1 || true
    fi
    rm -rf -- "${scratch:?}"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
install -d -m 700 -- "$socket_dir" "$scratch/gpg"
gpg_local=(gpg --no-options --homedir "$scratch/gpg" --batch --pinentry-mode loopback --no-symkey-cache)
archive="$backup_dir/$backup_id.dump.gpg"
: >"$backup_dir/drill.log"
printf 'Backup and private logs: %s\n' "$backup_dir"
start=$(date -u +%Y-%m-%dT%H:%M:%SZ)
verify_source_and_drain
PGOPTIONS='-c default_transaction_read_only=on' "$bin/pg_dump" \
    -w -h "$source_socket" -p "$source_port" -U postgres -d StaySafe \
    --format=custom --lock-wait-timeout=5s --file="$scratch/source.dump" \
    >>"$backup_dir/drill.log" 2>&1
"${gpg_local[@]}" --passphrase-fd 3 --symmetric --cipher-algo AES256 \
    --output "$archive" "$scratch/source.dump" 3<<<"$archive_passphrase" \
    >>"$backup_dir/drill.log" 2>&1
(cd "$backup_dir" && sha256sum -- "$backup_id.dump.gpg" > SHA256SUMS && sha256sum --check SHA256SUMS)
"${gpg_local[@]}" --passphrase-fd 3 --decrypt --output "$scratch/verify.dump" \
    "$archive" 3<<<"$archive_passphrase" >>"$backup_dir/drill.log" 2>&1
unset archive_passphrase
cmp -- "$scratch/source.dump" "$scratch/verify.dump"
"$bin/pg_restore" --list "$scratch/verify.dump" >"$backup_dir/archive.inventory"
verify_source_and_drain

# Use the installed distribution, with a private socket and no TCP listener.
"$bin/initdb" -D "$scratch/data" --username=postgres --auth-local=peer --auth-host=scram-sha-256 \
    >>"$backup_dir/drill.log" 2>&1
"$bin/pg_ctl" -D "$scratch/data" -l "$scratch/postgres.log" -w \
    -o "-c listen_addresses='' -c unix_socket_directories='$socket_dir' -c unix_socket_permissions=0700 -p $restore_port" \
    start >>"$backup_dir/drill.log" 2>&1
restore_psql=("$bin/psql" -X -w -v ON_ERROR_STOP=1 -h "$socket_dir" -p "$restore_port" -U postgres)
restore_identity=$("${restore_psql[@]}" -d postgres -At -F '|' -c "SELECT current_setting('data_directory'), current_setting('listen_addresses'), inet_server_addr() IS NULL")
[[ "$restore_identity" == "$scratch/data||t" ]] || die "Temporary recovery destination did not verify."
restore_start=$(date -u +%Y-%m-%dT%H:%M:%SZ)
"$bin/pg_restore" --no-password --exit-on-error --create --no-tablespaces --no-owner --no-privileges \
    --host="$socket_dir" --port="$restore_port" --username=postgres --dbname=postgres \
    "$scratch/verify.dump" >>"$backup_dir/drill.log" 2>&1
restore_end=$(date -u +%Y-%m-%dT%H:%M:%SZ)

# Compare ordinary table contents using stable fingerprints. No record is written to evidence.
fingerprint_public() {
    PGOPTIONS='-c default_transaction_read_only=on -c timezone=UTC -c datestyle=ISO,YMD -c intervalstyle=iso_8601' \
        "$@" -At <<'SQL'
SELECT 'revision|' || version_num FROM public.alembic_version ORDER BY version_num;
SELECT 'extension|' || e.extname || '|' || e.extversion FROM pg_catalog.pg_extension e
JOIN pg_catalog.pg_namespace n ON n.oid=e.extnamespace WHERE n.nspname='public' ORDER BY e.extname;
SELECT 'index|' || indexname || '|' || indexdef FROM pg_catalog.pg_indexes
WHERE schemaname='public' ORDER BY indexname;
SELECT 'constraint|' || r.relname || '|' || c.conname || '|' || c.convalidated || '|' || pg_catalog.pg_get_constraintdef(c.oid)
FROM pg_catalog.pg_constraint c JOIN pg_catalog.pg_class r ON r.oid=c.conrelid
WHERE c.connamespace='public'::regnamespace ORDER BY r.relname,c.conname;
SELECT format(
    'SELECT %L || ''|'' || count(*) || ''|'' || encode(sha256(convert_to(coalesce(string_agg(to_jsonb(t)::text, E''\n'' ORDER BY to_jsonb(t)::text COLLATE "C"), ''''), ''UTF8'')), ''hex'') FROM %I.%I t',
    'table:' || c.relname, n.nspname,c.relname)
FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND c.relkind IN ('r','p') ORDER BY c.relname
\gexec
SQL
}
verify_source_and_drain
fingerprint_public "${source[@]}" >"$scratch/source.manifest"
fingerprint_public "${restore_psql[@]}" -d StaySafe >"$scratch/restore.manifest"
cmp -- "$scratch/source.manifest" "$scratch/restore.manifest" ||
    die "The restored ordinary data or catalog differs from the source manifest."
verify_source_and_drain
manifest_hash=$(sha256sum -- "$scratch/source.manifest" | awk '{print $1}')
archive_hash=$(awk '{print $1}' "$backup_dir/SHA256SUMS")
finish=$(date -u +%Y-%m-%dT%H:%M:%SZ)
cleanup || die "The temporary recovery cluster could not be cleaned up."
trap - EXIT
{
    printf 'Backup ID: %s\nSource: StaySafe.public\nSource and restored revision: %s\n' "$backup_id" "$revision"
    printf 'Backup started UTC: %s\nRestore started UTC: %s\nRestore finished UTC: %s\nChecks finished UTC: %s\n' \
        "$start" "$restore_start" "$restore_end" "$finish"
    printf 'Encrypted archive SHA-256: %s\nOrdinary reconciliation SHA-256: %s\n' "$archive_hash" "$manifest_hash"
    printf 'Archive checksum, decryption and full restore: PASS\n'
    printf 'Ordinary data, index and constraint reconciliation: PASS\n'
    printf 'Owner, ACL and tablespace replay: excluded from the drill\n'
    printf 'Writer snapshots and temporary cluster shutdown: PASS\n'
} | tee "$backup_dir/evidence.txt"
