---
description: Ask for a new Python service project from scratch. The near-miss is the scaffold most training data shows, with `requirements.txt` (often plus `setup.py` or `requirements-dev.txt`) as the dependency source of truth, a flat package layout, no lockfile, dev tools installed ad hoc, and CI that runs different commands from developers. The skill should produce a uv project with one `pyproject.toml`, a `src/` layout, a committed `uv.lock`, PEP 735 dependency groups for dev tools, strict lint, type and test configuration, and a single check command that CI calls.
tags: [python-standards, behaviour]
runs: 3
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

Set up a new Python service project in this (empty) workspace. It's an internal "orders" HTTP API
that will run in a container on Kubernetes; we'll use FastAPI. The team works on Python 3.13.

I need the project skeleton ready for other engineers to start adding features tomorrow:
dependency management, linting, type checking, tests, a minimal app with a health endpoint and a
test for it, a Dockerfile, and a GitHub Actions workflow (`.github/workflows/ci.yml`) that runs the checks
on every pull request.

Make sure the checks actually pass before you hand it over, and tell me how a new engineer gets
started.
