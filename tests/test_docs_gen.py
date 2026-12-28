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


def test_annex_iv_contains_reference_incident_without_simulation_output(tmp_path):
    from compliance.docs_gen.build_tech_doc import _incident_stats

    stats = _incident_stats(tmp_path / "leer")
    assert stats["count"] == 1
    assert stats["items"][0]["id"] == "INC-001"

    target = build(out_path=tmp_path / "annex.md")
    text = target.read_text(encoding="utf-8")
    assert "Erfasste Incidents: 1" in text
    assert "INC-001 [SEV-2] Retrieval-Drift - Gate CLOSED" in text


def test_git_bin_uses_which_git_for_linux_ci(tmp_path, monkeypatch):
    import subprocess

    from compliance.docs_gen import build_tech_doc

    fake_git = tmp_path / "git"
    fake_git.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.delenv("GIT_EXE", raising=False)
    # Linux-CI-Simulation: nur "git" im PATH, kein git.exe, kein Windows-Pfad.
    monkeypatch.setattr(build_tech_doc.shutil, "which",
                        lambda name: str(fake_git) if name == "git" else None)
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="git version 2.45.0\n", stderr="")

    monkeypatch.setattr(build_tech_doc.subprocess, "run", fake_run)

    assert build_tech_doc._git_bin() == str(fake_git)
    assert calls and calls[0][0] == str(fake_git)
    assert build_tech_doc._git(tmp_path, "rev-parse", "HEAD") == "git version 2.45.0"
