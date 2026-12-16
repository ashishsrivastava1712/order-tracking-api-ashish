"""
Milestone: M1 - Package Initialization
Author: Ashish Srivastava
Date: 2026-12-12

Marks `tracking_api` as a regular Python package under `src/` so
tools like `setuptools`, `uvicorn`, and `mypy` resolve absolute imports
(`from tracking_api.main import app`) cleanly across environments.

This file is intentionally empty of code. Python treats a folder as a package when
it has an `__init__.py`, so this file exists only to say "this folder is a package".
Without it, imports such as `tracking_api.config` could fail in some tools.
"""
