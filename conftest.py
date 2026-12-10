"""Pytest-Konfiguration: stellt das Repo-Wurzelverzeichnis auf sys.path.

Dadurch sind die Top-Level-Pakete ``core``, ``monitoring`` und ``compliance``
sowie die Skripte importierbar, egal aus welchem Arbeitsverzeichnis pytest
gestartet wird.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
