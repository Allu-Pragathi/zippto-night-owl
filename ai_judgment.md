# AI judgment

- **Where AI helped:** generated the first-pass cleaning and metric pipeline, including timezone normalization, deduplication, refund linking, and the assigned-user experiment table.
- **How I checked it:** compared status and duplicate counts before/after; verified every `-R` refund matched a clean delivered base order; checked raw UTC `Z` count against `legacy_pos`; reconciled store costs across the 56 launch-period nights; and rechecked experiment balance on city and pre-period order/GMV.
- **One place the first AI draft was wrong:** it reported 900 test orders as the raw test count. That was the unique test-order count after deduplication. I reconciled it against the raw `is_test` flag: there are 917 raw test rows, 17 of them duplicate rows, leaving 900 unique test IDs to exclude. The data-quality table now reports both stages.

