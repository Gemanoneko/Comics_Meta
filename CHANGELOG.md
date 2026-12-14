# Changelog

## [v0.7.0] - 2026-12-14

### Added

- Unidentified comics can now be matched using alternate series spellings, collection labels, filename patterns, neighboring issues and unique matches when the year is missing. Metron still requires a verified cover.
- Two read-only tools show why comics remain unidentified and preview evidence from printed pages and additional catalogs.
- Optional discovery passes can use printed identifiers and previously verified series. They start disabled. Their preview modes leave comic files unchanged.
- An optional cover comparison can suggest issues for review when a scan has different margins. It starts disabled and can never approve a metadata write because different editions can reuse artwork.

### Changed

- Discovery respects existing source and matching preferences and revisits unresolved files as relevant evidence changes.

## [v0.6.10] - 2026-11-22

### Fixed

- A file name with a character the Windows code page lacks (for example "²") no longer stops a background batch with a `charmap` error. The worker no longer prints per-comic lines to its discarded output.
- The engine and its workers run in UTF-8 mode, so `engine.log` takes any file name. A failed write-ledger backfill is now reported there.

### Changed

- Testing only; normal use is unchanged. A private QA profile no longer creates a tray icon, so a test run puts no second icon beside the real app's and leaves no tray record in Windows.
- Testing only. The release smoke can ask for the tray with `"tray": true` in its QA policy. That run must be started through `scripts/qa/private-desktop.py`, on a separate desktop that has no shell tray.

## [v0.6.9] - 2026-11-20

### Fixed

- A comic or backup held open by another program is waited for, instead of failing at once (app: up to 10 s; merge tool: 30 s, then the comic is reported and the run carries on).
- CBR/CB7-to-CBZ conversion keeps the original until the new CBZ is safely on disk.
- A comic changed by another program during the wait is never overwritten.
- An unreadable, unheld claim lock no longer blocks startup.
- Merge tool: clear `written_unverified` outcome; torn CSV rows recovered correctly.

## [v0.6.8] - 2026-11-19

### Fixed

- Saves and backups are on disk before a backup is deleted (Approve, worker and merge tool).
- A save cut off by Quit is finished or undone at the next start.
- A late exit of an old engine no longer stops the new one.
- An unreadable lock file no longer blocks startup.
- Nested-only ComicInfo follows the merge's rules (no store dates, no PageCount).
- Values filled from nested ComicInfo can now be corrected by enrichment.
- Quit wording states the real wait.

### Added

- `--resume` / `--recover` for the merge tool, with recovery steps.
- Removed nested copies and dropped values are recorded in `data/removed-nested-copies.jsonl`.

## [v0.6.7] - 2026-11-18

### Fixed

- Quit always closes the app. If part of the engine is still finishing a disk operation, the next start waits for it ("The previous session is still closing").
- Engine stopped from outside: the broker's own failure is told apart from an outside stop, a Quit during Retry cancels Retry, and claims are judged by their lock.
- Worker messages, including restore lines, now reach `engine.log`.
- ComicInfo stored in a subfolder is read as the comic's metadata, and it is merged into the top-level copy on the next write.
- Sign-out and shutdown always close the app.

### Added

- New tool, `tools/nested_comicinfo_merge.py`, for a one-time merge of nested ComicInfo (not run).

## [v0.6.6] - 2026-11-18

### Fixed

- The restore race is fixed: saves and restores of the same file take turns.
- After the engine is ended from outside, Retry and Quit work again.
- Comics VerseDB already credited are no longer re-asked of ComicVine.

## [v0.6.5] - 2026-11-18

### Added

- ComicVine name search, a fallback after a Metron and GCD offline miss. It uses the same acceptance rules as Metron: a single candidate, detail checks and cover agreement. Off by default (`sources.enabled`).
- VerseDB source (needs `VERSEDB_TOKEN`), a fallback after ComicVine name search. It prefers French under `!BD` and English elsewhere, and credits VerseDB in Notes. Off by default.

### Changed

- A saved result is no longer written once its source is switched off or the rule that accepted it no longer applies.
- Metron's unnumbered rule (C) is stricter: a part label such as "(2 of 3)" or "(Book 14)" now blocks it.

### Fixed

- ComicVine values are trimmed, so Series no longer has trailing spaces.

## [v0.6.4] - 2026-11-18

### Changed

- Comics that keep missing are re-asked at spread-out times, and after six misses in a row they wait 30 days (on by default; each part can be switched off).

### Fixed

- State files are saved durably, so an unclean shutdown no longer leaves them zero-filled.
- An unreadable progress, folders or browser-search state file is restored from its previous good copy.

## [v0.6.3] - 2026-11-14

### Fixed

- Use the new Comic Metadata artwork in the Windows notification area while keeping the existing status colors.

## [v0.6.2] - 2026-11-14

### Changed

- Use a new Comic Metadata app icon.

### Fixed

- Recover from stale startup state and show a recovery screen when the local engine cannot start.
- Recheck which archives still exist when opening Needs conversion, and remove confirmed missing entries from the live count.

## [v0.6.1] - 2026-11-10

### Fixed

- Recognize padded underscore issue numbers and the supported trailing scan-credit suffix without changing ambiguous title text.
- Match explicit collection Vol/Book labels with publication-year, subtitle, type, edition and unique-candidate safeguards.
- Refresh legacy filename-derived identities while preserving embedded metadata and deliberate catalog overrides.
- Invalidate stale matcher evidence and bind GCD results to the index used for the lookup.

## [v0.6.0] - 2026-10-28

### Added

- Offline Grand Comics Database matching with a local index, file preview, build progress and cancellation, source attribution, and a 14-day dump reminder.
- Pinned, reproducible installer inputs prepared independently of the former recovery toolchain.

### Changed

- GCD matching skips all explicitly labelled Star Wars Legends files and preserves the approved filename-count and shared-GTIN safeguards.
- Language tags in square and round brackets apply consistently across sources.

### Fixed

- Manual ComicVine choices replace the old issue URL so the next identity check does not recreate the conflict.
- Read-only extracted pages no longer prevent verified conversion staging cleanup after the original archive is removed.
- GIF and BMP covers are accepted consistently; Pillow's EPS and Ghostscript decoding entry points are disabled at startup.

## [v0.5.0] - 2026-10-27

### Added

- A folder's year and file-name dates are used for matching.
- An unnumbered book with a year is matched as issue #1.

### Changed

- Written comics get regular refinement turns.
- Comics no source can search are not re-asked every week.
- The cover comparison handles framing differences and wraparounds.
- GCD, Dark Horse, Google Books, Open Library and Google Lens are off by default, with no more Lens verification prompts. Switched-off sources and the Google Books key are hidden.

## [v0.4.1] - 2026-10-26

### Added

- "This month" period in update statistics.

### Changed

- The update banner no longer offers Install again while it pauses and installs. It shows a waiting message, and Pause & release GPU is locked during the wait.

### Fixed

- Update statistics never miss a write that happens while counting, and long periods load faster.

## [v0.4.0] - 2026-10-26

### Added

- Update statistics panel above the Live library.
- Relabeled "Updated by this app" to "Currently tagged by this app", and the row label "Updated by this tool" to "Tagged by this app".

## [v0.3.0] - 2026-10-18

### Changed

- Prioritize comics with fresh evidence or sources ready to retry, avoiding repeated checks while providers are waiting.
- Research comics with bounded parallel lookahead while retaining provider pacing, daily limits, pause handling and serialized metadata writes.
- Preserve metadata verification, archive-change guards and recovery-backup safety checks.

### Validation

- Independent focused correctness checks: 94 passed, with no errors or skips; source review RELEASE CLEAR.
- Source-only candidate checkpoint. Full discovery remains limited by native-launch refusals; packaged installation/update and formal handoff certification are pending. No installer release or live deployment.

## [v0.2.1] - 2026-10-14

### Fixed

- Source checkpoint fixes F40 setup/library ownership handling and strengthens update helper capsules, module paths and staged manifest validation.

### Validation

- F40 independently rechecked: 77 checks passed. Capsule18 passed 18 Python and 19 Node checks plus all source parsing; complete 234-input identities remained unchanged, with native/root/descendant exit zero.
- Actual offline lock regeneration changed only the two version fields; all 290 dependency records stayed unchanged.
- This is a source-only patch checkpoint. Native shell/rendered UI, actual packaged install/update transition, final QA and release review remain pending. No installer release, tag, live deployment or migration.

## [v0.2.0] - 2026-10-14

### Added

- Source checkpoint for the standalone Windows shell, embedded Python/7-Zip runtime, in-app library/API-key setup, and manual verified update installation and restart.
- Per-comic identity and dead-link recovery actions with preview, explicit confirmation, guarded writes and retained recovery evidence.

### Changed

- Isolated application state and library ownership, cooperative quit and updater launch outcomes preserve user pause and distinguish uncertain installation results.

### Validation

- Development offline09 passed 736 Python and 23 Node checks plus source parsing; 52 native/DOM checks are explicitly deferred. Two subsequent raw-regex literal changes are qualified as equivalent. Isolated embedded-runtime and RAR fixture checks passed.
- This is an unfinished source/version milestone, not a tagged release or installer readiness verdict. Native shell and rendered UI, packaged installer, actual prior-to-new update transition, independent QA and final code review remain pending. No live deployment or state migration occurred.

## [v0.1.4] - 2026-10-13

### Added

- Publisher writes require agreement between cover and credits readings; Imprint uses an explicit parent map with date-aware WildStorm and Archaia ownership.
- Filename issue numbers may fill unread cover numbers when the cover title agrees.
- A per-field write ledger permits verified external values to replace the tool's own in-book values while preserving human edits, letter case and punctuation-only Series differences.
- Failure filters show counts, reasons, Details and a one-attempt Try again action, with a missing-key message.

### Changed

- Google Lens resumes five minutes after a solved check and backs off 10/20/40/60 minutes after repeated challenges.
- Failure counts use a revision-aware cache; credits readings have length and time limits.
- Narrow action buttons stack; Details has clear error spacing; retry copy reports cumulative attempts without a misleading limit.

### Fixed

- Series spelling preserves meaningful trailing punctuation and requires corroborated accent changes.
- Fractional filename numbers retain their leading zero; a one-time idempotent catalog refresh repairs affected rows.
- Publisher aliases retain canonical names, and imprint writes respect existing publisher and date evidence.
- The credits pilot compares imprint parents; the worker accepts library_root without a root key.

### Removed

- Public pilot JSONL files containing library paths from the current branch; earlier public history remains unchanged.

### Validation

- Futaba GO and Senua RELEASE CLEAR on 319202243fe7296f985c318a7b08cb5a0f05d140. Independent sender and receiver each passed 682 tests; the 47 DOM checks skipped there passed in the separate 67-check QA run, with repeated manual retries also checked. The release commit changes documentation only. Live deployment remains pending approval; the running service is still v0.1.3.

## [v0.1.3] - 2026-10-13

### Added

- Comics are identified from their own covers: Series and Number when the cover reading agrees with the filename, and whole books by Series. This applies to empty fields only, with provenance recorded. The publisher-from-cover switch is off by default.
- Multi-comic write plans per pass, with a per-comic edit guard and failure isolation.
- Metron name variants and variant covers.
- Yield ordering of lookups.
- A credits-page reader is built but off.

### Changed

- Folder selection is much faster.
- Yandex is removed; zero-yield sources are switched off by default (reversible in config).
- Held comics back off without repeating work.
- A failed write removes only its own backup, and write retries are capped (1/2/4/7 days, stop after 5 until the file changes).
- The progress payload is capped; the library walk runs every 6 h.

### Validation

- Futaba GO and Senua RELEASE CLEAR on d3e9723. This entry records the release only; it does not claim the running service has been restarted or updated.

## [v0.1.2] - 2026-10-13

### Fixed

- Blocked Google Lens searches keep their place in the queue instead of losing it.
- Any publisher, and unnumbered books, can now be confirmed, under stricter title, creator and cover checks.
- Results are read after a solved Google check.
- The Google verification URL is no longer exposed.
- Lens verification timeouts are fixed, and there is no permanent "no result" state.
- Identity conflicts keep searching but block field writes, including during ComicVine outages.
- Dead ComicVine ids no longer pause lookups.
- The dashboard status filter works correctly.

### Added

- A one-time relabel script for mislabelled cover tasks. It is not run by this release.

### Validation

- Futaba GO and Senua RELEASE CLEAR on a73f43e. This entry records the release only; it does not claim the running service has been restarted or updated.

## [v0.1.1] - 2026-10-12

### Changed

- Serialize dashboard polling and serve bounded progress snapshots while preserving full stored history and its revision, so slow progress requests do not overlap.
- Acknowledge Google Lens verification requests promptly and retain explicit queued, opening, open, closing, failed and verified outcomes. Verification controls name Google Lens and explain blocked retries.
- Give Google Lens browser ownership an exclusive profile lease and a private Windows Job, with guarded release while owned descendants remain alive.

### Validation

- Frozen-candidate offline validation: 180 Python checks, 33 rendered DOM/UI checks and a real Windows Job ownership proof passed, with no owned processes remaining after each run.
- Real headed Google Lens opening remains unverified. The original native verification-window failure remains unattributed; this entry does not claim native launch success or a service deployment.

## [v0.1.0] - 2026-10-12

### Added

- Ordinary Yandex browser search as a fallback after DuckDuckGo and Bing, with a dedicated profile, cache and provider hold.
- User-requested Yandex human verification with duplicate-request protection, truthful waiting states and safe cancellation on pause or restart. Existing holds, the shared rolling request cap and minimum navigation spacing remain effective.
- A visible application version captured from `VERSION` once when the local server starts, so the display identifies the running build.

### Validation

- Offline validation: 119 Python checks and 17 rendered DOM/UI fixture checks passed with no skips. Normal live Yandex result markup, real challenge persistence and new verified comic writes remain unconfirmed.
- Deployment is pending; this entry records the implementation milestone and does not claim the running service has been updated. No release tag has been created.
