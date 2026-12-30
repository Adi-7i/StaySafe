# Phase 12 preparation checklist

Phase 12 is on standby. Release acceptance requires a fresh authorization decision after the database and recovery gates close.

- [x] Document room, banquet, finance and reporting workflows and the versioned integration contract.
- [x] Pass fresh, seeded-upgrade, rollback and repeat migration rehearsals in isolated PostgreSQL schemas.
- [x] Establish a migration sequence, evidence requirements, and rollback and recovery decision paths.
- [ ] Configure separate migration and runtime PostgreSQL identities. Verify effective grants and no data-definition or ledger mutation authority on the runtime login.
- [ ] Configure authenticated TLS for PostgreSQL, then verify both intended sessions on the approved endpoint.
- [ ] Supply the cutover backup ID, archive checksum, restore drill evidence, measured recovery time and operational recovery point.
- [ ] Name service and database owners, inventory writers, and agree the maintenance window and pause/resume procedure.
- [ ] Review remaining business policy decisions against the intended first release scope and set latency and capacity acceptance targets.
- [ ] Present a completed migration authorization packet and obtain explicit authorization for revisions `0009` through `0014`.
- [ ] Verify ordinary migration, preserved room and finance data, restricted permissions, and application smoke tests before resuming writers.
- [ ] Record the go/no-go decision before scheduling Phase 12.

[Engineering handover](V1.1_Engineering_Handover.md) · [Migration runbook](V1.1_Database_Migration_Runbook.md) · [Risk register](V1.1_Known_Issues_and_Risk_Register.md)
