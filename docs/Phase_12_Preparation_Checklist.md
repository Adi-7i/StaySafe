# Phase 12 preparation checklist

Phase 12 is on standby. The completed development cutover used the existing database account with a one-time backup and restore verification waiver. Separate restricted serving and migration roles, verified PostgreSQL TLS, and tested backup and recovery remain production release requirements.

- [x] Document room, banquet, finance and reporting workflows and the versioned integration contract.
- [x] Pass fresh, seeded-upgrade, rollback and repeat migration rehearsals in isolated PostgreSQL schemas.
- [x] Establish a migration sequence, evidence requirements, and rollback and recovery decision paths.
- [ ] Configure separate migration and runtime PostgreSQL identities. Verify effective grants and no data-definition or ledger mutation authority on the runtime login.
- [ ] Configure authenticated TLS for PostgreSQL, then verify both intended sessions on the approved endpoint.
- [ ] Supply the cutover backup ID, archive checksum, restore drill evidence, measured recovery time and operational recovery point.
- [ ] Name service and database owners, inventory writers, and agree the maintenance window and pause/resume procedure.
- [ ] Review remaining business policy decisions against the intended first release scope and set latency and capacity acceptance targets.
- [x] Record the maintainer's development-only authorization and waiver for revisions `0009` through `0015_admin_bootstrap` on `StaySafe.public`.
- [x] Verify the development target, empty application data and writer drain. Apply the authorized migration and verify the ordinary revision, structure, bootstrap eligibility and health checks.
- [ ] Verify restricted production permissions, preserved operating data and production smoke tests before opening production writers.
- [ ] Verify one-time administrator initialization or the preserved reconciled marker, plus protected account and session operations.
- [ ] Set and validate connection-pool and worker budgets with PostgreSQL capacity reserved for operators and readiness.
- [ ] Approve HTTPS ingress, supervision, graceful restart, secret storage and monitoring.
- [ ] Record the go/no-go decision before scheduling Phase 12.

[Engineering handover](V1.1.1_Engineering_Handover.md) · [Migration report](V1.1.1_Database_Migration_Report.md) · [Risk register](V1.1.1_Security_Risk_Register.md)
