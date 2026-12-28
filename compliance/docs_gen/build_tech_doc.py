#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Art. 11 & Anhang IV - Generator der technischen Dokumentation.

Befuellt ``annex_iv_template.md.j2`` aus:
- Git-Metadaten (Commit, Branch, Describe)
- ``config/model_manifest.yaml`` (Modell/Embedding/Prompt)
- ``config/thresholds.yaml`` (Schwellen)
- letzten Eval-Ergebnissen (``evals/baseline_scores.json`` oder ``--eval``)
- Incident-Statistik (``incidents/**/INC-*.json``)

Aufruf:
    python compliance/docs_gen/build_tech_doc.py
    python compliance/docs_gen/build_tech_doc.py --out runtime/reports/annex_iv.md
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jinja2 import Environment, FileSystemLoader  # noqa: E402

from core.config import load_model_manifest, load_thresholds  # noqa: E402

HERE = Path(__file__).resolve().parent
DEFAULT_OUT = ROOT / "runtime" / "reports" / "annex_iv_technical_documentation.md"


def _git_candidates() -> tuple[str | None, ...]:
    """Kandidaten je Aufruf bestimmen (PATH kann sich zur Laufzeit aendern).

    ``shutil.which("git")`` deckt Linux/macOS-CI ab, ``git.exe`` und die
    Windows-Pfade den lokalen Windows-Arbeitsplatz.
    """
    return (
        os.environ.get("GIT_EXE"),
        shutil.which("git"),
        shutil.which("git.exe"),
        r"C:\Program Files\Git\cmd\git.exe",
        r"C:\Program Files\Git\bin\git.exe",
    )


def _git_bin() -> str | None:
    """Erster *ausfuehrbarer* git-Kandidat (Shims, die CreateProcess
    verweigert, werden durch einen echten --version-Test aussortiert)."""
    for cand in _git_candidates():
        if not cand or not Path(cand).is_file():
            continue
        try:
            probe = subprocess.run([cand, "--version"], capture_output=True, text=True, timeout=10)
            if probe.returncode == 0 and "git version" in (probe.stdout or "").lower():
                return cand
        except Exception:  # noqa: BLE001
            continue
    return None


def _git(cwd: Path, *args: str) -> str:
    """Ruft git auf; nutzt eine native git.exe (MSYS-Shims sind von Pythons
    CreateProcess nicht startbar). Faellt sauber auf 'unknown' zurueck."""
    exe = _git_bin()
    if not exe:
        return "unknown"
    try:
        res = subprocess.run([exe, "-C", str(cwd), *args], capture_output=True, text=True, timeout=15)
        return res.stdout.strip() if res.returncode == 0 else "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


def git_metadata(repo: Path | None = None) -> dict[str, str]:
    repo = repo or ROOT
    return {
        "commit": _git(repo, "rev-parse", "HEAD"),
        "branch": _git(repo, "rev-parse", "--abbrev-ref", "HEAD"),
        "describe": _git(repo, "describe", "--tags", "--always"),
    }


def _eval_scores(path: Path | None = None) -> dict:
    p = path or (ROOT / "evals" / "baseline_scores.json")
    if not Path(p).exists():
        return {}
    data = json.loads(Path(p).read_text(encoding="utf-8"))
    keys = ("n_cases", "keyword_hit_rate", "source_hit_rate", "groundedness", "refusal_rate")
    return {k: data.get(k) for k in keys if k in data}


def _incident_stats(incidents_dir: Path | None = None) -> dict:
    from compliance.pmm_reporter import collect_incidents

    d = incidents_dir or (ROOT / "incidents")
    items = collect_incidents(d)
    return {"count": len(items), "items": items}


def build(out_path: str | Path | None = None, eval_path: str | Path | None = None) -> Path:
    env = Environment(loader=FileSystemLoader(str(HERE)), trim_blocks=True, lstrip_blocks=True)
    template = env.get_template("annex_iv_template.md.j2")
    context = {
        "system_name": "ai-ops-governance / local-rag-rbac",
        "system_version": load_model_manifest().version,
        "operator": load_model_manifest().approved_by or "operator",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git": git_metadata(),
        "model": load_model_manifest(),
        "thresholds": load_thresholds(),
        "eval_scores": _eval_scores(Path(eval_path) if eval_path else None),
        "incident_stats": _incident_stats(),
    }
    rendered = template.render(**context)
    target = Path(out_path or DEFAULT_OUT)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(rendered, encoding="utf-8")
    return target


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Anhang-IV-Dokumentation generieren (Art. 11)")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--eval", default=None, help="Pfad zu Eval-Scores (Default: baseline_scores.json)")
    args = ap.parse_args(argv)
    target = build(out_path=args.out, eval_path=args.eval)
    print(f"DOC={target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
