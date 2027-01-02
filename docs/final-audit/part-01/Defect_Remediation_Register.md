# Defect remediation register

| ID | Severity | Area | Reproduction and cause | Correction |
| --- | --- | --- | --- | --- |
| P01-01 | Medium | Room inventory | Reactivate a synthetic room after deactivating its floor or room type. The original activation service set the room active without checking the parent. | Reject both invalid activations and coordinate room activation, creation and reassignment with parent status changes. Both local cases failed before the change and passed afterward. The dedicated PostgreSQL test passed races for both parent types. |
| P01-02 | Medium | Local Postman v3 | Match the exported request files to the earlier request definitions. The filename-derived names of 195 requests differ from their original profile keys. | Resolve the filename aliases in both shared scripts. Static matching covered all 404 request files through original folder order, method and path. Native Runner remains pending. |
| P01-03 | Low | Postman instructions | Follow the setup links to the removed v2.1 JSON exports. | Reference the current v3 workspace resources and YAML environments. |
| P01-04 | Low | Bootstrap test diagnostics | The baseline test indexed a missing roles field in an error response. | Check the profile status before inspecting its roles and surface the structured error code. |
| P01-05 | Medium | Current staff profile | A fresh fixture request returned 503. Code review confirmed a second account and grant load after session validation had already loaded those records. | Serialize the authenticated snapshot directly through the shared session resolver. Keep revocation, expiry and account checks. The network instability remains a separate issue. |
| P01-06 | Low | Integration test diagnostics | Pytest rendered a shared fixture in a failed assertion. Its representation included synthetic bearer tokens and connection metadata. | Suppress token and connection fields in the fixture representation. |

See the [engineering report](Part_01_Final_Engineering_Report.md) for executed verification and unresolved release requirements.
