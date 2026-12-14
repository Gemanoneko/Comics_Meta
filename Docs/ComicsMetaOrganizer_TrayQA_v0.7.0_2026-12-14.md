# Comic Metadata v0.7.0 packaged QA · 14 December 2026

**Verdict:** GO

**Tray-smoke verdict: GO**

Source commit a7e7861cc450630e2680df34c5e88ace2373cfde. The packaged app passed setup, engine startup, Pause, Resume and native tray Quit in a private profile on a separate Windows desktop. Installation and the live upgrade are left to Sergei. The release test used an empty fixture library and synthetic keys.

## Candidate identity

| File | SHA-256 |
| --- | --- |
| Comic-Metadata-Setup-0.7.0.exe (190834598 bytes) | 9d734146d33c2ed15fe1b6996526ee7b7960316c458d9298b6ad7a9e6164b8d0 |
| Comic-Metadata-Setup-0.7.0.exe.blockmap | 8aee15454bb10c69a98f30248754d253cbe6dfba23753718a104ef6dea66c45c |
| latest.yml | 423af019a6d17432522dfc4be5165ed4410709a85d9eef053f61b1d7291a85df |
| ComicMetadata.exe | 4735ff8c2c36cd75fb572c996b0d25e5a7b55079613d85c68e84aeeb70e51e15 |
| resources/app.asar | 0e6daddb8a25de08150f8af799669498c47761b3f13c763d161323e9fe42c6dc |
| source-release-manifest.json | bdb92ff560d33f8b7590ad39d48cda401a15c317a47779cb03c9c07b059c3ec7 |
| build.json | b84cd5367004b5d666e30062c615407ebf21e395abc5173b53affcc12090a7f1 |

The source manifest matched all 506 files. Verified Ender's owned check records against the handoff. Python ran 1456 tests with 117 skips and no failures. The desktop shell ran 129 tests with one skip and no failures. The build and both checks exited cleanly with empty Jobs. The test inventory and production archive use the same source files.

The pinned archiver extracted the executable and app.asar separately and again in the full 1622-file payload. Both copies matched each other and the handoff. The archiver reported the installer bytes following its embedded archive and exited successfully. The source hashes matched 34 desktop files, including eight tray assets, and 81 engine files. The generated runtime manifest has no source counterpart.

## Verification

- The packaged Python loaded OpenCV 5.0.0 and NumPy 2.5.0. The native cover comparator accepted identical synthetic images and rejected a different image. Late discovery, learned series and restricted ORB were all disabled in the fresh profile. This checks packaging and defaults. It makes no claim about edition accuracy.
- The first observer lost a debugger promise during startup. I confirmed the private PID and used its actual tray Quit. That attempt ended normally and left the tray records unchanged. I retained promises explicitly and read synchronous state without awaiting it in the observer. The second run used the same unmodified installer payload and a fresh private profile.
- The packaged app reported version 0.7.0. Setup reached the dashboard, the owned engine answered HTTP 200 and the window stayed hidden, unfocused and offscreen. The separate desktop had no Explorer tray. The observer reported no unexpected engine spawns, window shows or renderer losses.
- Real tray callbacks changed processing to paused and back to processing. I checked full-resolution image captures at both tray sizes. The pause badge appeared and cleared. All three pairs of native bitmaps matched the shipped references.
- Clicking the enabled native Quit item closed the engine and app with exit code zero. The supervisor recorded 324 complete samples, no force or timeout and zero remaining processes. The desktop handle closed with zero windows left. The input desktop and Explorer tray record names and values stayed unchanged.

## Evidence retained for promotion

| File | SHA-256 |
| --- | --- |
| tray-evidence.json | 1be959e078480692e279bdf6da31fbad5750f695b92b3eba023942002d02ea93 |
| tray-owned.json | d304c4c9359756d26bee1b8fd41147eb81bf34dcbc069caa507fa209233ed69d |
| asar-evidence.txt | aecdcf2f3d225b7fc31dc398afa42f6d25fd508512e8ee97500c883880b795dd |
| package-binding.json | 109737ac6b35bb86dad492ca98f5d5757fc75fcfeb38691502bd7982d12cfef3 |
| extract-owned.json | aa0b431f270674ee0e51beaca3d278826d3ae2f1a51327e2fd67548901b9c393 |
| native.json | 48aeba4e4b7e4b64b49646ea514e553db1bee28fd8ee572e6a041650450bce96 |

No QA process remains and there are no owned disposable files on C:. The release coordinator holds the QA evidence and private test output on I: through publication and will run the shared cleanup.
