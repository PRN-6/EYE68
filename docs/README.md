# EYE68 Documentation

Welcome to the documentation hub for **EYE68** — an offline Windows desktop application combining webcam eye-gaze tracking, fixation-lock stabilization, UI element discovery, and opt-in hand-gesture clicking.

> **Quick link for reviewers:** Check **[UPDATES.md](./UPDATES.md)** for the concise, module-by-module log of what was **Added / Updated / Changed**, and **[CHANGELOG.md](../CHANGELOG.md)** for versioned release notes.

## Folder Structure

```text
docs/
├── README.md                          # This navigation hub
├── UPDATES.md                         # Added / Updated / Changed log (commit + working tree)
├── architecture/
│   ├── OVERVIEW.md                    # System architecture, threads, DPI, paths, GazeBackend plugin
│   ├── DECISIONS.md                   # Architecture Decision Records (ADRs 001–014)
│   └── ROADMAP.md                     # Current limitations & Phase 2/3 roadmap
├── guides/
│   ├── USER_GUIDE.md                  # Everyday usage: calibration, fixation-lock, gestures, tray & hotkey
│   ├── DEVELOPMENT.md                 # Dev setup, CLI flags, tests (35 passed), benchmarks, conventions
│   └── PACKAGING_AND_RELEASE.md       # Nuitka/PyInstaller builds, self-test findings, Inno Setup, release CI
└── reference/
    ├── CALIBRATION_AND_MATH.md        # Landmarks, pose signs, regression, One Euro & Fixation-Lock math
    └── INTERACTION_AND_GESTURES.md    # UIA discovery ring, hand gesture state machine, ClickExecutor safety
```

## Find What You Need

| If you want to… | Start here |
| --- | --- |
| See what changed recently without reading diffs | [UPDATES.md](./UPDATES.md) · [CHANGELOG.md](../CHANGELOG.md) |
| Calibrate, use gestures, tray icon, or hotkey | [guides/USER_GUIDE.md](./guides/USER_GUIDE.md) |
| Understand threads, modules, DPI, or add `L2CS-Net` | [architecture/OVERVIEW.md](./architecture/OVERVIEW.md) |
| Inspect eye/pose/regression/One Euro/fixation-lock math | [reference/CALIBRATION_AND_MATH.md](./reference/CALIBRATION_AND_MATH.md) |
| Understand the discovery ring, pinch cycle, or click isolation | [reference/INTERACTION_AND_GESTURES.md](./reference/INTERACTION_AND_GESTURES.md) |
| Set up a dev environment, run tests, or benchmark | [guides/DEVELOPMENT.md](./guides/DEVELOPMENT.md) |
| Build `EYE68.exe` / `EYE68-Setup-x64.exe` or debug packaging | [guides/PACKAGING_AND_RELEASE.md](./guides/PACKAGING_AND_RELEASE.md) |
| Learn *why* a technical decision was made | [architecture/DECISIONS.md](./architecture/DECISIONS.md) |
| Check known limits or planned work | [architecture/ROADMAP.md](./architecture/ROADMAP.md) |

## Root Repository Documents

- [README.md](../README.md) — Project landing page & quick start
- [CHANGELOG.md](../CHANGELOG.md) — Keep a Changelog release history
- [CONTRIBUTING.md](../CONTRIBUTING.md) — PR workflow, commit conventions, and doc-update policy
- [SECURITY.md](../SECURITY.md) — Offline privacy, click-isolation guarantees, and vulnerability reporting
- [CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md) — Community standards
- [LICENSE](../LICENSE) · [THIRD_PARTY_NOTICES.txt](../THIRD_PARTY_NOTICES.txt) — Licensing & attributions

## Documentation Maintenance Checklist

Whenever a PR **adds**, **updates**, or **changes** code, models, dependencies, or packaging:

1. Add a concise entry under **`[Unreleased]`** in [CHANGELOG.md](../CHANGELOG.md).
2. Update [UPDATES.md](./UPDATES.md) with affected paths, *why* they changed, and verification results.
3. Update the matching subfolder doc (`architecture/`, `guides/`, or `reference/`) when behavior, defaults, or build steps change.
4. Update [THIRD_PARTY_NOTICES.txt](../THIRD_PARTY_NOTICES.txt) when adding or replacing bundled third-party libraries or models.
