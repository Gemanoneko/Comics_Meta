# Comic Metadata 0.7.0 release receipt

[GitHub release v0.7.0](https://github.com/Gemanoneko/Comics_Meta/releases/tag/v0.7.0) was published on 14 December 2026. Its tag identifies production source `a7e7861cc450630e2680df34c5e88ace2373cfde`. Commit `c741278` adds the packaged QA and code review reports.

| Verified asset | Bytes | SHA-256 |
| --- | ---: | --- |
| `Comic-Metadata-Setup-0.7.0.exe` | 190834598 | `9d734146d33c2ed15fe1b6996526ee7b7960316c458d9298b6ad7a9e6164b8d0` |
| `Comic-Metadata-Setup-0.7.0.exe.blockmap` | 199655 | `8aee15454bb10c69a98f30248754d253cbe6dfba23753718a104ef6dea66c45c` |
| `latest.yml` | 357 | `423af019a6d17432522dfc4be5165ed4410709a85d9eef053f61b1d7291a85df` |

The production rebuild used a fresh detached checkout from a local clone and pinned Node 26.12.1. The initial attempt lacked an ownership receipt due to a wrapper error and was discarded. The final source manifest covers 506 files with SHA-256 `bdb92ff560d33f8b7590ad39d48cda401a15c317a47779cb03c9c07b059c3ec7`. Python ran 1,456 tests with 117 skipped. The shell suite ran 129 with one skipped. Neither suite reported failures.

All five release gates passed without overrides. Senua cleared the source. Futaba verified the packaged version, isolated engine launch, Pause, Resume and native tray Quit on a private desktop. The successful run followed an observer failure on the same package. The installed update remains with the user.

The supervised `packaged-smoke-manual-update` promotion validated the build and QA evidence, pushed the named tag and uploaded the exact tested files without rebuilding. Promotion SHA-256 is `ba1cb4d15a2d1fade52be0e865ca7ec22e21b5061c606b78c1620b02155152a5`. The latest GitHub release reported the matching sizes and digests above. An independent download of the published installer returned the same SHA-256 and product version 0.7.0.

Retention kept v0.7.0, v0.6.10, v0.6.9 and v0.6.8. The publisher removed the v0.6.7 release and retained its tag. All 24 remote tag names matched the local set.

[Packaged QA](ComicsMetaOrganizer_TrayQA_v0.7.0_2026-12-14.md) · [Code review](ComicsMetaOrganizer_CodeReview_v0.7.0_2026-12-14.md) · [Publication records](ComicsMetaOrganizer_ReleaseEvidence_v0.7.0_2026-12-14.zip)

The evidence ZIP contains ten verified records and is 10,016 bytes. SHA-256 is `bbb6b7146a72ecd332491668df235fccbb10fee69aac00a836ffbb8625cc7b64`.
