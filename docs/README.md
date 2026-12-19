# EYE68 Documentation

Welcome to the contributor documentation for **EYE68** (Phase 1: Eye-Controlled Virtual Cursor). Use this index to navigate architecture details, track what was added/updated/changed, and follow development workflows.

## Documentation Map

| Document | Purpose | Audience |
| --- | --- | --- |
| [UPDATES.md](./UPDATES.md) | Chronological **Added / Updated / Changed** log mapped to commits and modules | Contributors & Reviewers |
| [ARCHITECTURE.md](./ARCHITECTURE.md) | Pipeline diagram, threading model, DPI coordinate spaces, and `GazeBackend` plugin contract | Contributors & Maintainers |
| [CALIBRATION_AND_MATH.md](./CALIBRATION_AND_MATH.md) | Landmark indices, eye-corner orthonormal frame, head pose conventions, regression comparison, and One Euro Filter math | CV / ML Contributors |
| [DEVELOPMENT.md](./DEVELOPMENT.md) | Windows setup, running tests & benchmarks, measured hardware baseline, and coding conventions | Contributors |
| [DECISIONS.md](./DECISIONS.md) | Architecture Decision Records (ADRs) capturing why key choices were made | Contributors & Maintainers |
| [LIMITATIONS_AND_ROADMAP.md](./LIMITATIONS_AND_ROADMAP.md) | Honest Phase 1 limitations, strict safety invariants, and Phase 2+ plans | Users & Contributors |

## Root Repository Files

- [README.md](../README.md) — Project overview, quick start, calibration guide, and measured benchmarks
- [CHANGELOG.md](../CHANGELOG.md) — Versioned release history (Keep a Changelog format)
- [CONTRIBUTING.md](../CONTRIBUTING.md) — Branching, commit conventions, PR workflow, and doc-update policy
- [SECURITY.md](../SECURITY.md) — Offline privacy guarantees, serialization safety, and vulnerability reporting
- [CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md) — Community standards
- [LICENSE](../LICENSE) — MIT License

## Documentation Maintenance Checklist

Whenever you open a pull request that **adds**, **updates**, or **changes** code or behavior:

1. Record a concise entry under **`[Unreleased]`** in [CHANGELOG.md](../CHANGELOG.md) (`Added`, `Changed`, `Fixed`, `Removed`).
2. Update [UPDATES.md](./UPDATES.md) with the affected module(s), rationale, and verification notes.
3. Update the relevant technical doc if you change:
   - Threads, module boundaries, coordinate math, or `GazeBackend` → [ARCHITECTURE.md](./ARCHITECTURE.md)
   - Landmarks, pose signs, blink logic, regression models, or filter formulas → [CALIBRATION_AND_MATH.md](./CALIBRATION_AND_MATH.md)
   - Setup steps, test commands, or measured baselines → [DEVELOPMENT.md](./DEVELOPMENT.md)
   - Non-obvious technical trade-offs → add a new ADR in [DECISIONS.md](./DECISIONS.md)
   - Known caveats or scope boundaries → [LIMITATIONS_AND_ROADMAP.md](./LIMITATIONS_AND_ROADMAP.md)
