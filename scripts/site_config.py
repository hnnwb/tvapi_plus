"""Single source of truth for the published Pages base URL.

Change this value (or set TVAPI_PAGES_BASE in the environment) when the site is
moved; every builder and preserver reads it from here.
"""
from __future__ import annotations

import os

PAGES_BASE = os.environ.get(
    "TVAPI_PAGES_BASE", "https://hnnwb.github.io/tvapi_plus/"
)
