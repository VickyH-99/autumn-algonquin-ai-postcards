"""Autumn in Algonquin — DataTalksClub Module 1 homework.

Importing this package puts the official course helper modules on sys.path,
so `import common`, `from models import SANA` and `import image` work in both
scripts and notebooks.
"""
from __future__ import annotations

from . import course

# Side effect on import, deliberately: every module and notebook in this
# project depends on the course helpers being importable, so do it once here
# rather than repeating the boilerplate in each file.
COURSE_CODE_DIR = course.ensure_on_path()

__all__ = ["COURSE_CODE_DIR", "course"]
