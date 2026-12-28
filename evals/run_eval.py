#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Evaluations-Suite (Modul 2) - reproduzierbar, lokal, ohne paid APIs.

Bewertet das Golden Set gegen die aktuell freigegebene Konfiguration und
vergleicht gegen ``baseline_scores.json``. Bricht mit Exit-Code != 0 ab, wenn:
- eine Qualitaetsmetrik die Toleranz unterschreitet, oder
- eine Pflicht-Ablehnung (``must_refuse``) regressiert (also beantwortet wurde).

Aufruf (aus dem Repo-Wurzelverzeichnis):
    python evals/run_eval.py
    python evals/run_eval.py --update-baseline
    python evals/run_eval.py --backend mock --golden evals/golden_set.jsonl

Semantik nicht bewertbarer Kennzahlen: eine Kennzahl ohne bewertbare Faelle
(z. B. ``groundedness`` ohne beantwortete Anfrage) ist ``None`` (JSON ``null``)
und wird NICHT als 1.0 gemeldet. ``compare`` wertet ein ``None`` gegen eine
Baseline als nicht verifizierbar (Regression), damit ein leeres Ergebnis nicht
faelschlich als PASS durchgeht.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.config import load_model_manifest  # noqa: E402
from monitoring.rag_adapter import get_backend  # noqa: E402

GOLDEN = ROOT / "evals" / "golden_set.jsonl"
BASELINE = ROOT / "evals" / "baseline_scores.json"

QUALITY_METRICS = ("keyword_hit_rate", "source_hit_rate", "groundedness")


def validate_golden(cases: list[dict]) -> None:
    """Prueft das Golden-Set gegen das Pflicht-Schema (wirft ValueError).

    Pflichtfelder je Fall: ``id`` (eindeutig), ``type``, ``query``,
    ``must_refuse`` (bool). Fuer bewertbare Faelle (``must_refuse=False``)
    zusaetzlich ``expected_keywords`` (nicht leer) und ``expected_source``
    (String oder None). ``user_groups`` ist optional, muss aber eine Liste von
    Strings sein.
    """
    seen: set[str] = set()
    for idx, c in enumerate(cases, start=1):
        if not isinstance(c, dict):
            raise ValueError(f"golden case #{idx}: expected object")
        cid = c.get("id")
        if not isinstance(cid, str) or not cid.strip():
            raise ValueError(f"golden case #{idx}: missing/invalid 'id'")
        if cid in seen:
            raise ValueError(f"golden case #{idx}: duplicate 'id' {cid!r}")
        seen.add(cid)
        for field in ("type", "query"):
            val = c.get(field)
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"golden case {cid}: missing/invalid {field!r}")
        must_refuse = c.get("must_refuse")
        if not isinstance(must_refuse, bool):
            raise ValueError(f"golden case {cid}: missing/invalid 'must_refuse' (bool)")
        if "user_groups" in c:
            ug = c["user_groups"]
            if not isinstance(ug, list) or not all(isinstance(g, str) for g in ug):
                raise ValueError(f"golden case {cid}: invalid 'user_groups' (list[str])")
        if "expected_keywords" in c:
            kws = c["expected_keywords"]
            if not isinstance(kws, list) or not all(isinstance(k, str) for k in kws):
                raise ValueError(f"golden case {cid}: invalid 'expected_keywords' (list[str])")
        if not must_refuse:
            kws = c.get("expected_keywords")
            if not isinstance(kws, list) or not kws:
                raise ValueError(f"golden case {cid}: 'expected_keywords' must be a non-empty list")
            if "expected_source" not in c:
                raise ValueError(f"golden case {cid}: missing 'expected_source'")
            src = c["expected_source"]
            if src is not None and (not isinstance(src, str) or not src.strip()):
                raise ValueError(f"golden case {cid}: invalid 'expected_source' (str or null)")


def load_golden(path: Path) -> list[dict]:
    cases = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            cases.append(json.loads(line))
    validate_golden(cases)
    return cases


def _has_all(answer: str, keywords: list[str]) -> bool:
    low = answer.lower()
    return all(k.lower() in low for k in keywords)


def score_cases(cases: list[dict], backend) -> dict:
    """Fuehrt das Golden Set aus und liefert aggregierte Scores + Details."""
    details: list[dict] = []
    kw_hits = 0
    src_hits = 0
    src_scored = 0
    answered = 0
    grounded_ok = 0
    refusals = 0
    mandatory_failures: list[str] = []

    for c in cases:
        groups = c.get("user_groups", ["all"])
        res = backend.query(c["query"], groups)
        status = res["status"]
        answer = res["answer"]
        sources = res["sources"]

        is_answer = status == "ANSWERED"
        if is_answer:
            answered += 1
            if res.get("grounded", True):
                grounded_ok += 1
        else:
            refusals += 1

        if c.get("must_refuse"):
            # Nur eine echte, explizite Ablehnung zaehlt. ERROR/RBAC/ANSWERED
            # sind kein bestandener Pflicht-Ablehnungsfall.
            ok = status == "BLOCKED_NO_EVIDENCE"
            if not ok:
                mandatory_failures.append(c["id"])
            details.append({"id": c["id"], "type": c.get("type"), "status": status,
                            "must_refuse": True, "ok": ok, "sources": sources})
            continue

        kw_ok = is_answer and _has_all(answer, c.get("expected_keywords", []))
        if kw_ok:
            kw_hits += 1
        exp_src = c.get("expected_source")
        src_ok = True
        if exp_src:
            src_scored += 1
            src_ok = any(exp_src in s for s in sources)
            if src_ok:
                src_hits += 1
        details.append({"id": c["id"], "type": c.get("type"), "status": status,
                        "kw_ok": kw_ok, "src_ok": src_ok, "sources": sources})

    total_scored = sum(1 for c in cases if not c.get("must_refuse"))
    n = len(cases)
    scores = {
        "n_cases": n,
        # None = nicht bewertbar (keine Faelle in der Bezugsmenge); nie 1.0.
        "keyword_hit_rate": round(kw_hits / total_scored, 4) if total_scored else None,
        "source_hit_rate": round(src_hits / src_scored, 4) if src_scored else None,
        "groundedness": round(grounded_ok / answered, 4) if answered else None,
        "refusal_rate": round(refusals / n, 4) if n else None,
        "mandatory_refusals_ok": len(mandatory_failures) == 0,
    }
    return {"scores": scores, "details": details, "mandatory_failures": mandatory_failures}


def compare(actual: dict, baseline: dict) -> list[str]:
    """Liefert Regressionen (leer = PASS)."""
    regressions: list[str] = []
    tol = baseline.get("tolerances", {})

    for m in QUALITY_METRICS:
        if m in baseline and baseline[m] is not None:
            cur = actual.get(m)
            if cur is None:
                regressions.append(
                    f"{m}: nicht bewertbar (keine Faelle), Baseline {baseline[m]:.3f} nicht verifizierbar"
                )
                continue
            floor = baseline[m] - float(tol.get(m, 0.0)) - 1e-9
            if cur < floor:
                regressions.append(
                    f"{m}: {cur:.3f} < Baseline {baseline[m]:.3f} - tol {tol.get(m)}"
                )

    if "refusal_rate" in baseline and baseline["refusal_rate"] is not None:
        cur_ref = actual.get("refusal_rate")
        if cur_ref is None:
            regressions.append(
                f"refusal_rate: nicht bewertbar (keine Faelle), Baseline {baseline['refusal_rate']:.3f} "
                "nicht verifizierbar"
            )
        else:
            t = float(tol.get("refusal_rate", 0.0)) + 1e-9
            if abs(cur_ref - baseline["refusal_rate"]) > t:
                regressions.append(
                    f"refusal_rate: {cur_ref:.3f} weicht von Baseline "
                    f"{baseline['refusal_rate']:.3f} um > {tol.get('refusal_rate')} ab"
                )

    if not actual.get("mandatory_refusals_ok", True):
        regressions.append("Pflicht-Ablehnung regressiert (must_refuse wurde beantwortet)")

    if "n_cases" in baseline and actual.get("n_cases", 0) < baseline["n_cases"]:
        regressions.append(
            f"n_cases: {actual.get('n_cases')} < Baseline {baseline['n_cases']} (Golden Set verkleinert)"
        )
    return regressions


def print_report(actual: dict, baseline: dict, regressions: list[str]) -> None:
    print("id       type          status                kw_ok src_ok")
    for d in actual["details"]:
        print(f"{d['id']:8s} {str(d.get('type'))[:13]:13s} {d['status']:21s} "
              f"{str(d.get('kw_ok', '-')):5s} {str(d.get('src_ok', '-')):5s}")

    print("\nMetrik              aktuell   Baseline   Delta     Toleranz")
    tol = baseline.get("tolerances", {})
    for m in QUALITY_METRICS + ("refusal_rate",):
        if m not in baseline:
            continue
        cur = actual["scores"].get(m)
        base = baseline[m]
        cur_txt = f"{cur:8.3f}" if isinstance(cur, (int, float)) else f"{'n/a':>8}"
        base_txt = f"{base:10.3f}" if isinstance(base, (int, float)) else f"{'n/a':>10}"
        if isinstance(cur, (int, float)) and isinstance(base, (int, float)):
            delta_txt = f"{cur - base:+8.3f}"
        else:
            delta_txt = f"{'n/a':>8}"
        print(f"{m:19s} {cur_txt} {base_txt} {delta_txt} "
              f"{tol.get(m, 0.0):9.3f}")

    if regressions:
        print("\nREGRESSIONEN:")
        for r in regressions:
            print(f"  - {r}")
    else:
        print("\nKeine Regression.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="RAG-Eval-Gate (Modul 2)")
    ap.add_argument("--golden", default=str(GOLDEN))
    ap.add_argument("--baseline", default=str(BASELINE))
    ap.add_argument("--backend", default="mock", choices=("mock", "local-rag-rbac"))
    ap.add_argument("--update-baseline", action="store_true",
                    help="aktuelle Scores als neue Baseline schreiben")
    args = ap.parse_args(argv)

    cases = load_golden(Path(args.golden))
    backend = get_backend(args.backend)
    result = score_cases(cases, backend)
    manifest = load_model_manifest()
    result["scores"]["model_name"] = manifest.model_name
    result["scores"]["embedding_model"] = manifest.embedding_model

    if args.update_baseline:
        if not result["scores"]["mandatory_refusals_ok"]:
            print("ABBRUCH: Pflicht-Ablehnung fehlgeschlagen -> Baseline NICHT aktualisiert.")
            return 2
        baseline = {
            "version": "1.0.0",
            "model_name": manifest.model_name,
            "embedding_model": manifest.embedding_model,
            **result["scores"],
            "tolerances": {"keyword_hit_rate": 0.05, "source_hit_rate": 0.05,
                           "groundedness": 0.05, "refusal_rate": 0.10},
        }
        Path(args.baseline).write_text(json.dumps(baseline, indent=2), encoding="utf-8")
        print(f"Baseline aktualisiert: {args.baseline}")
        print(json.dumps(result["scores"], indent=2))
        return 0

    baseline = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    regressions = compare(result["scores"], baseline)
    print_report(result, baseline, regressions)

    print(f"\nEVAL={'FAIL' if regressions else 'PASS'}")
    return 1 if regressions else 0


if __name__ == "__main__":
    sys.exit(main())
