# EYE68 Documentation

Welcome to the documentation hub for **EYE68** (`v0.1.0`, pre-release, 2026-12-19) — an offline Windows desktop application combining **hybrid neural + landmark eye-gaze tracking** (MobileOne-S0 Gaze360 ONNX + MediaPipe), **Jump-and-Park fixation stabilization**, **invisible-by-default `4×4` Grid Snap**, a **batched UIA discovery ring**, and **opt-in hand-gesture clicking**.

> **Quick link for reviewers:** Check **[UPDATES.md](./UPDATES.md)** for the concise, module-by-module log of what was **Added / Updated / Changed** per commit, and **[CHANGELOG.md](../CHANGELOG.md)** for versioned release notes.

## Folder Structure

```text
docs/
├── README.md                          # This navigation hub
├── UPDATES.md                         # Added / Updated / Changed log (per commit)
├── architecture/
│   ├── OVERVIEW.md                    # Pipeline diagram, threads, DPI, paths, GazeBackend, safety isolation
│   ├── DECISIONS.md                   # Architecture Decision Records (ADRs 001–021)
│   └── ROADMAP.md                     # Current status, known limitations & next phases
├── guides/
│   ├── USER_GUIDE.md                  # Everyday use: calibration, drift fix, grid mode, gestures, tray & hotkey
│   ├── DEVELOPMENT.md                 # Dev setup, CLI flags, 63 tests, benchmarks, coding conventions
│   └── PACKAGING_AND_RELEASE.md       # Nuitka/PyInstaller builds, self-test, Inno Setup, release CI
└── reference/
    ├── CALIBRATION_AND_MATH.md        # Landmarks, sub-pixel pupil, MobileOne-S0 hybrid, regression, drift & Jump-and-Park
    ├── INTERACTION_AND_GESTURES.md    # Batched UIA detector, open-hand move, pinch cycle, click isolation
    └── GRID_MODE.md                   # Calibration-anchored R×C grid overlay, overlap & smooth glide
```

## Find What You Need

| If you want to… | Start here |
| --- | --- |
| See what changed recently without reading diffs | [UPDATES.md](./UPDATES.md) · [CHANGELOG.md](../CHANGELOG.md) |
| Calibrate, run quick drift fix, use Grid Mode, gestures, or hotkey | [guides/USER_GUIDE.md](./guides/USER_GUIDE.md) |
| Understand threads, modules, DPI, paths, or custom gaze backends | [architecture/OVERVIEW.md](./architecture/OVERVIEW.md) |
| Inspect eye/pose, MobileOne-S0 hybrid, regression, drift & smoothing math | [reference/CALIBRATION_AND_MATH.md](./reference/CALIBRATION_AND_MATH.md) |
| Understand UIA `FindAllBuildCache`, open-hand move, pinch cycle, or click isolation | [reference/INTERACTION_AND_GESTURES.md](./reference/INTERACTION_AND_GESTURES.md) |
| Understand R×C Grid Mode cell overlap & full-cell scanning | [reference/GRID_MODE.md](./reference/GRID_MODE.md) |
| Set up a dev environment, run tests (`63 passed`), or benchmark | [guides/DEVELOPMENT.md](./guides/DEVELOPMENT.md) |
| Build `EYE68.exe` / `EYE68-Setup-x64.exe` or review packaging findings | [guides/PACKAGING_AND_RELEASE.md](./guides/PACKAGING_AND_RELEASE.md) |
| Learn *why* a technical decision was made | [architecture/DECISIONS.md](./architecture/DECISIONS.md) |
| Check known limitations or roadmap phases | [architecture/ROADMAP.md](./architecture/ROADMAP.md) |

## Root Repository Documents

- [README.md](../README.md) — Project landing page & quick start
- [CHANGELOG.md](../CHANGELOG.md) — Keep a Changelog release history
- [CONTRIBUTING.md](../CONTRIBUTING.md) — PR workflow, commit conventions, and doc-update policy
- [SECURITY.md](../SECURITY.md) — Offline privacy, click-isolation guarantees, and vulnerability reporting
- [CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md) — Community standards
- [LICENSE](../LICENSE) · [THIRD_PARTY_NOTICES.txt](../THIRD_PARTY_NOTICES.txt) — Licensing & third-party attributions

## Documentation Maintenance Checklist

Whenever a PR **adds**, **updates**, or **changes** code, models, dependencies, or packaging:

1. Add a concise entry under **`[Unreleased]`** in [CHANGELOG.md](../CHANGELOG.md).
2. Update [UPDATES.md](./UPDATES.md) with affected paths, *why* they changed, and verification results.
3. Update the matching subfolder doc (`architecture/`, `guides/`, or `reference/`) when behavior, defaults, or build steps change.
4. Update [THIRD_PARTY_NOTICES.txt](../THIRD_PARTY_NOTICES.txt) when adding or replacing bundled third-party libraries or models.
