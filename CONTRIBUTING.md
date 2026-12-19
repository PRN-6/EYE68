# Contributing to EYE68

Thank you for contributing to **EYE68**! This guide keeps the codebase clean, safe, testable, and easy for every contributor to follow.

## Core Rule: Document What You Added, Updated, or Changed

Every pull request that modifies code, configuration, packaging, dependencies, or behavior **must** update:

1. **[CHANGELOG.md](./CHANGELOG.md)** — add concise bullet points under `[Unreleased]` (`Added`, `Changed`, `Fixed`, `Removed`).
2. **[docs/UPDATES.md](./docs/UPDATES.md)** — record which file(s) changed, *why*, and how you verified the change.
3. **[THIRD_PARTY_NOTICES.txt](./THIRD_PARTY_NOTICES.txt)** — if you add or replace any third-party library or model asset.
4. Relevant deep-dive docs under **[docs/](./docs/README.md)** if architecture, math, packaging, setup, decisions, or limitations changed.

## Phase 1 Safety Invariant

During Phase 1, EYE68 renders an **independent virtual cursor** only. Do **not** introduce calls to:

- `SetCursorPos`, `mouse_event`, `SendInput`, `ShowCursor(False)`
- `QCursor.setPos`
- `pyautogui` or `pynput`
- Clicking, finger gestures, magnetic snapping, screen understanding, or LLM/cloud integrations

The test suite automatically scans all source files for forbidden OS cursor APIs (`tests/test_overlay_and_safety.py`).

## Development Setup

```cmd
setup.bat
run-dev.bat
```

To include Nuitka/PyInstaller packaging tools, run `setup.bat --with-build`. PowerShell users can also run `.\setup_windows.ps1 -RunTests`. See [docs/DEVELOPMENT.md](./docs/DEVELOPMENT.md) for full details.

## Workflow

1. Fork the repository and create a feature branch from `main`:
   ```bash
   git checkout -b feat/short-description
   ```
   Use clear prefixes: `feat/`, `fix/`, `docs/`, `perf/`, `test/`, `refactor/`, `build/`.
2. Resolve bundled read-only assets and writable user data strictly through `config/paths.py` (never hard-code install or repo paths).
3. Keep tracking math and state machines decoupled and testable without Qt or a webcam.
4. Write or update unit tests in `tests/` for all behavior changes.
5. Run tests before opening a PR (currently `30 passed`):
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```
6. If your change affects tracking latency, FPS, CPU, or RAM, run `benchmark.py` and include measured before/after numbers. Do not report unmeasured targets.
7. If your change affects packaging or native desktop integration, run `build.bat` (or `main.py --self-test --self-test-out selftest.json`) and note the result.
8. Update `CHANGELOG.md` and `docs/UPDATES.md`, then open a PR using `.github/PULL_REQUEST_TEMPLATE.md`.

## Commit Style

Prefer concise [Conventional Commits](https://www.conventionalcommits.org/):

- `feat(tracking): add L2CS-Net ONNX gaze backend`
- `fix(calibration): guard retry counter on occluded target`
- `docs(updates): document desktop integration and installer`
- `test(desktop): verify multi-monitor negative-origin mapping`

## Serialization & Privacy Standards

- Never use `pickle` or execute untrusted data. Use versioned JSON schemas.
- Never add network calls, telemetry, cloud APIs, or frame uploads; EYE68 operates 100% offline.
