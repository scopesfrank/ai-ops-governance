from __future__ import annotations

from compliance.docs_gen.build_tech_doc import build


def test_annex_iv_doc_generated(tmp_path):
    target = build(out_path=tmp_path / "annex.md")
    assert target.exists()
    text = target.read_text(encoding="utf-8")
    assert "Anhang IV" in text
    assert "qwen2.5:3b" in text          # aus model_manifest.yaml
    assert "retrieval_similarity" in text  # aus thresholds.yaml