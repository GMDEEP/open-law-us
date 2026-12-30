# Florida changelog

Each update adds an entry here: the date, what was checked, and how many documents were added, changed, or removed.

## 2026-10-27

- **fl-statutes**: 24993 added, 0 changed, 0 removed, 0 unchanged (688 requests, 0 errors)
- **fl-opinions**: skipped (token missing (add COURTLISTENER_TOKEN secret))

## 2026-10-27

- **fl-statutes**: initial import, 24,993 sections (2026 edition).
- **fl-rules**: initial import, 812 rules across all 10 rule sets (editions dated Jan 2024 to Oct 15, 2026).

## 2026-11-24

- **fl-statutes**: 0 added, 0 changed, 0 removed, 24993 unchanged (688 requests, 0 errors)
- **fl-opinions**: 36 added, 0 changed, 0 removed, 6 unchanged (45 requests, 0 errors)

## 2026-12-13

- **fl-statutes**: 0 added, 0 changed, 0 removed, 24993 unchanged (688 requests, 0 errors)
- **fl-opinions**: 24 added, 0 changed, 0 removed, 10 unchanged (45 requests, 0 errors)

## 2026-12-14

- **fl-opinions**: 0 added, 0 changed, 12 removed (cleanup, no fetch): 9 opinions that are not family law (judges certification, public records, Florida Bar discipline, criminal) and 3 older versions replaced by a corrected opinion (SC2024-0072, SC2023-1321)

## 2026-12-14 (recovered)

- **fl-opinions**: 5 added from the unmerged 2026-11-30 run (PR #13) that main did not have. 5 others from that run were left out: 4 are not family law and 1 is an older version of an opinion already saved (SC2026-0690).

## 2026-12-14 (family check)

- **fl-opinions**: 0 added, 0 changed, 2 removed (cleanup, no fetch): a family-law statute citation no longer qualifies a case on its own, so two cases that are not family law were removed: Mintz Truppman v. Cozen O'Connor (attorney fees) and Floridians Against Increased Rates v. Clark (utility rates)

## 2026-12-21

- **fl-statutes**: 0 added, 0 changed, 0 removed, 24993 unchanged (688 requests, 0 errors)
- **fl-opinions**: 30 added, 0 changed, 0 removed, 8 unchanged (45 requests, 0 errors)

## 2026-12-28

- **fl-statutes**: 0 added, 0 changed, 0 removed, 24993 unchanged (690 requests, 0 errors)
- **fl-opinions**: 32 added, 0 changed, 0 removed, 6 unchanged (45 requests, 0 errors)
- **fl-opinions**: 8 of the 32 removed before merging (cleanup, no fetch): shorter law-reporter copies of decisions this update also saved in full (SC18-1908, SC19-1032, SC19-1897, SC20-216, SC2024-0779, SC2025-0582, SC2025-1180, SC2025-2064). The full copies now carry the published citation.

## 2026-12-29

- **fl-opinions**: 0 added, 2 changed, 7 removed (cleanup): each decision is now saved once, in its most complete version. 7 shorter law-reporter copies were removed and the full copies now carry the published citation (SC21-607, SC21-608, SC21-1171, SC21-1174, SC2025-0241, SC2025-1462, SC2025-1478). SC21-966 and SC2025-1730 held only the dissent; the court's opinion now comes first. Their appendices are only page images at the source, so the amended rule text is not included.
