# Contributing to EYE68

Thank you for contributing to **EYE68**! This guide keeps the codebase clean, safe, testable, and easy for every contributor to follow.

## Core Rule: Document What You Added, Updated, or Changed

Every pull request that modifies code, models, configuration, packaging, dependencies, or behavior **must** update:

1. **[CHANGELOG.md](./CHANGELOG.md)** — add concise bullet points under `[Unreleased]` (`Added`, `Changed`, `Fixed`, `Removed`).
2. **[docs/UPDATES.md](./docs/UPDATES.md)** — record which file(s) changed, *why*, and how you verified the change.
3. **[THIRD_PARTY_NOTICES.txt](./THIRD_PARTY_NOTICES.txt)** — if you add or replace any third-party library or model asset.
4. Relevant subfolder docs under **[docs/](./docs/README.md)** (`architecture/`, `guides/`, or `reference/`) when architecture, math, gestures, grid mode, packaging, decisions, or limitations changed.

## OS Input Safety Isolation

- Gaze tracking, overlays, dashboard, calibration, and desktop modules **must never** call `SetCursorPos`, `mouse_event`, `SendInput`, `ShowCursor(False)`, `QCursor.setPos`, `pyautogui`, or `pynput`.
- Only `interaction/click_executor.py` may dispatch opt-in `SendInput` left clicks — strictly gated by `InteractionSettings.enable_click_actions` and explicit hold-debounced 1-finger (click) or 2-finger (double-click) gestures (never gaze alone).
- Enforced automatically by `tests/test_overlay_and_safety.py`.

## Development Setup

```cmd
setup.bat
run-dev.bat
```

To include Nuitka/PyInstaller packaging tools, run `setup.bat --with-build`. See [docs/guides/DEVELOPMENT.md](./docs/guides/DEVELOPMENT.md) and [docs/guides/PACKAGING_AND_RELEASE.md](./docs/guides/PACKAGING_AND_RELEASE.md) for full details.

## Workflow

1. Fork the repository and create a feature branch from `main` (`feat/`, `fix/`, `docs/`, `perf/`, `test/`, `refactor/`, `build/`).
2. Resolve bundled read-only assets and writable user data strictly through `config/paths.py`.
3. Keep tracking math, UIA discovery, gesture recognition, grid math, and session state machines headless and unit-testable.
4. Add or update unit tests in `tests/` and run:
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```
   (Latest verified baseline: **`75 passed`**.)
5. If your change affects tracking latency, FPS, CPU, or RAM, run `benchmark.py` and include measured results.
6. If your change affects packaging or native desktop integration, run `build.bat` (or `main.py --self-test --self-test-out selftest.json`).
7. Update `CHANGELOG.md` and `docs/UPDATES.md`, then open a PR using `.github/PULL_REQUEST_TEMPLATE.md`.

## Commit Style

Prefer concise [Conventional Commits](https://www.conventionalcommits.org/):

- `feat(grid): add switch-margin hysteresis across cell borders`
- `fix(interaction): extend post-pinch click guard on release`
- `docs(reference): document MobileOne-S0 hybrid features and drift fix`
- `test(filters): verify open-hand move gating and fist lock`

## Serialization & Privacy Standards

- Never use `pickle` or execute untrusted data. Use versioned JSON schemas.
- Never add runtime network calls, telemetry, cloud APIs, or frame uploads; EYE68 operates 100% offline.
