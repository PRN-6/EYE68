# Contributing to EYE68

Thank you for contributing to **EYE68**! This guide keeps the codebase clean, safe, testable, and easy for every contributor to follow.

## Core Rule: Document What You Added, Updated, or Changed

Every pull request that modifies code, configuration, dependencies, or behavior **must** update:

1. **[CHANGELOG.md](./CHANGELOG.md)** — add concise bullet points under `[Unreleased]` (`Added`, `Changed`, `Fixed`, `Removed`).
2. **[docs/UPDATES.md](./docs/UPDATES.md)** — record which file(s) changed, *why*, and how you verified the change.
3. Relevant deep-dive docs under **[docs/](./docs/README.md)** if architecture, math, setup, decisions, or limitations changed.

This ensures contributors can review what changed in seconds without reverse-engineering diffs.

## Phase 1 Safety Invariant

During Phase 1, EYE68 renders an **independent virtual cursor** only. Do **not** introduce calls to:

- `SetCursorPos`, `mouse_event`, `SendInput`, `ShowCursor(False)`
- `QCursor.setPos`
- `pyautogui` or `pynput`
- Clicking, finger gestures, magnetic snapping, screen understanding, or LLM/cloud integrations

The test suite automatically scans all source files for forbidden OS cursor APIs (`tests/test_overlay_and_safety.py`).

## Development Setup

```powershell
.\setup_windows.ps1 -RunTests
```

See [docs/DEVELOPMENT.md](./docs/DEVELOPMENT.md) for manual setup, test commands, and benchmarking instructions.

## Workflow

1. Fork the repository and create a feature branch from `main`:
   ```bash
   git checkout -b feat/short-description
   ```
   Use clear prefixes: `feat/`, `fix/`, `docs/`, `perf/`, `test/`, `refactor/`.
2. Keep changes focused and decoupled (keep tracking math and state machines testable without Qt or a webcam).
3. Write or update unit tests in `tests/` for all behavior changes.
4. Run tests before opening a PR:
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```
5. If your change affects tracking latency, FPS, CPU, or RAM, run `benchmark.py` and include measured before/after numbers in the PR description. Do not report unmeasured targets.
6. Update `CHANGELOG.md` and `docs/UPDATES.md`.
7. Open a pull request using `.github/PULL_REQUEST_TEMPLATE.md`.

## Commit Style

Prefer concise [Conventional Commits](https://www.conventionalcommits.org/):

- `feat(tracking): add L2CS-Net ONNX gaze backend`
- `fix(calibration): guard retry counter on occluded target`
- `docs(updates): document One Euro default retuning`
- `test(filters): verify blink reopen velocity reset`

## Serialization & Privacy Standards

- Never use `pickle` or execute untrusted data. Use versioned JSON schemas.
- Never add network calls, telemetry, cloud APIs, or frame uploads; EYE68 operates 100% offline.
