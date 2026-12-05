"""Locate the official course helper modules and make them importable.

Why this file exists
--------------------
The homework is meant to reuse the course's own helpers rather than
reimplement them. Those helpers live in the cloned course repo at:

    <workspace>/course-repo/01-consistent-media-generation-on-serverless-gpus/code/

They are a *flat* set of modules, not an installable package: `common.py`
does `from models import SANA`, and `image.py` does `import common`. Those
imports only resolve if that directory is itself on `sys.path`. So we add it
to `sys.path` instead of copying the files (which would drift from upstream)
or rewriting them (which would defeat the point of reusing them).

The course repo stays read-only. Nothing here modifies it.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

MODULE_DIR_NAME = "01-consistent-media-generation-on-serverless-gpus"


def course_code_dir() -> Path:
    """Return the course `code/` directory, or raise with a fixable message."""
    override = os.getenv("COURSE_REPO")
    if override:
        repo = Path(override).expanduser().resolve()
    else:
        # This file:   <workspace>/autumn-algonquin/src/autumn_algonquin/course.py
        # parents[0] = autumn_algonquin
        # parents[1] = src
        # parents[2] = autumn-algonquin
        # parents[3] = <workspace>            <- the clone sits beside us here
        repo = Path(__file__).resolve().parents[3] / "course-repo"

    code = repo / MODULE_DIR_NAME / "code"
    if not (code / "common.py").is_file():
        raise FileNotFoundError(
            f"Course helpers not found at {code}\n"
            "Clone the course repo beside this project:\n"
            "  git clone https://github.com/DataTalksClub/"
            "production-ai-agents-for-media-generation.git course-repo\n"
            "or set the COURSE_REPO environment variable to an existing clone."
        )
    return code


def ensure_on_path() -> Path:
    """Put the course `code/` directory on sys.path (idempotent)."""
    code = course_code_dir()
    entry = str(code)
    if entry not in sys.path:
        # Appended, not prepended: our own modules keep priority, so a course
        # file can never shadow something in this project.
        sys.path.append(entry)
    return code
