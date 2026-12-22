"""Paths and names used across this project."""

from __future__ import annotations

from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = PROJECT_DIR.parents[1]
ENV_FILES = (REPO_DIR / ".env", PROJECT_DIR / ".env")  # the project's own file wins

POLICIES_DIR = PROJECT_DIR / "policies"

STORE_NAME = "Harbor & Pine Interiors"
