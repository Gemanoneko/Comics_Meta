# Code Review — Comics Meta Organizer v0.7.0

## Header

```text
Reviewer: Senua (Code Reviewer)
Date: 2026-12-14
Tool: Comics Meta Organizer (Comic Metadata)
Release: v0.7.0
Commit range: 7eacdff5962b216a765d837e968cb97208ec3d70..a7e7861cc450630e2680df34c5e88ace2373cfde
Files changed: 37 files, +3730 / -63
Stand-down dimensions: None
```

## Summary

The range begins at the last reviewed 0.6.10 source. It includes four documentation commits and the discovery release. I traced the additional searches from scheduling to candidate selection, provider detail and cover checks, evidence reuse and the write plan. I checked the optional printed-page and local evidence routes, the two diagnostic tools, the regression cases and the native dependency pins. The Dark Horse Presents #1 pilot found an edition mismatch despite matching artwork. The release code returns no metadata from this comparison even when the switch is on. The source review includes a clean `git diff --check` over the range. Packaged behavior and installer identity belong to the separate QA report.

## Rubric

### 1. Security

Pass. The diff adds no renderer privileges, shell interpolation of comic names or secrets in logs. Metron authentication stays on its existing API transport. The extra public lookups constrain URLs and redirects.

### 2. Correctness & Logic

Concerns.

- [Minor] `discovery_candidates.py:59` counts descendants in the 1,000-row limit before excluding nested folders at line 67. Large subtrees can suppress a valid direct-sibling match. Apply the limit to direct siblings using an indexed parent lookup and add a nested-folder regression case. This currently withholds a result safely.

### 3. Crash / Stability Safety

Pass. The optional image comparison rejects unavailable decoders and native dependency failures. Its failure path supplies no cover proof.

### 4. Performance

Concerns.

- [Major] `coverage_priority.py:48` recomputes the full neighbor hint whenever folder history differs from the recorded miss. If the URL is unchanged or no hint exists, it returns false without acknowledging the new history. Only a completed Metron miss updates that marker at `automatic.py:477`. Repeated probes can reopen both databases and parse up to 1,000 rows per parked issue until another lookup occurs. Cache a negative probe against the target signature, folder history, catalog and index generation, and active rules. Keep provider backoff intact. This is a static cost finding. Wall-clock impact has not been measured.

### 5. State & Data Safety

Pass. The ORB branch exits before field construction and stored ORB evidence fails the reuse check. Preview modes suppress write results. Duplicate confirmation checks physical library containment and hashes ordered image content. No archive replacement or deletion primitives changed.

### 6. Input Handling

Pass. The new routes check bounded page data, validated identifiers, conflicting clues, edition and date evidence, and incomplete search responses. The diagnostic tools require fresh project scratch output and open the live catalog read-only.

### 7. Maintainability

Pass. Separate modules isolate hint generation, provider queries, printed evidence and the optional image comparison. The regression cases cover the boundaries between suggestion, verification and reuse.

### 8. Doc/Code Drift

Concerns.

- [Minor] `discovery_sources.py:34` sends a 0.6 user agent in 0.7.0. Derive the version from the packaged VERSION file to keep provider identification current.

### 9. Build & Release Hygiene

Pass. VERSION, package and lockfile versions agree. The Windows wheel pins include SHA-256 checks and the preparation smoke exercises descriptors. Root engine modules enter the existing builder mapping. The diagnostic CLIs remain source tools.

## Verdict

- Total Critical: 0
- Total Major: 1
- Total Minor: 2

**Verdict:** RELEASE CLEAR
