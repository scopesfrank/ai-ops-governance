from __future__ import annotations

from compliance.docs_gen.build_tech_doc import build


def test_annex_iv_doc_generated(tmp_path):
    target = build(out_path=tmp_path / "annex.md")
    assert target.exists()
    text = target.read_text(encoding="utf-8")
    assert "Anhang IV" in text
    assert "qwen2.5:3b" in text          # aus model_manifest.yaml
    assert "retrieval_similarity" in text  # aus thresholds.yaml


def test_annex_iv_prompt_hash_is_documented_as_manual(tmp_path):
    from core.config import load_model_manifest

    manifest = load_model_manifest()
    target = build(out_path=tmp_path / "annex.md")
    text = target.read_text(encoding="utf-8")
    if manifest.prompt_sha256:
        assert f"| Prompt-SHA256 | {manifest.prompt_sha256} |" in text
    else:
        assert "| Prompt-SHA256 | (nicht gesetzt; manuell in config/model_manifest.yaml zu pflegen) |" in text
    # Der Generator berechnet den Hash nicht - keine Laufzeit-Zusage in der Doku.
    assert "zur Laufzeit" not in text.lower()