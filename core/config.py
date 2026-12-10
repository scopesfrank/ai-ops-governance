"""Laden und Validieren der YAML-Konfigurationen aus ``config/``.

Getrennt nach Zweck:
- thresholds.yaml    -> Schwellwerte & Hysterese des Drift-Monitorings
- model_manifest.yaml-> freigegebenes Modell/Embedding/Prompt (Vendor-Risiko)
- ai_act_rules.yaml  -> Melderegeln Art. 73 (Fristen je Schweregrad)
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from core.models import MetricThreshold

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
RUNTIME_DIR = ROOT / "runtime"


def load_yaml(path: str | Path) -> Any:
    p = Path(path)
    return yaml.safe_load(p.read_text(encoding="utf-8"))


class WindowConfig(BaseModel):
    size: int = 50


class RelevanceConfig(BaseModel):
    cutoff: float = 0.45


class HysteresisConfig(BaseModel):
    recovery_margin: float = 0.05


class Thresholds(BaseModel):
    window: WindowConfig = Field(default_factory=WindowConfig)
    relevance: RelevanceConfig = Field(default_factory=RelevanceConfig)
    metrics: dict[str, MetricThreshold]
    hysteresis: HysteresisConfig = Field(default_factory=HysteresisConfig)


class ModelManifest(BaseModel):
    model_name: str
    provider: str
    version: str
    embedding_model: str
    embedding_dim: int
    prompt_sha256: str = ""
    approved: bool = False
    approved_by: str | None = None
    approved_at: str | None = None
    eval_baseline: str = "evals/baseline_scores.json"


class AiActRule(BaseModel):
    id: str
    title: str
    severity: str
    reportable: bool
    deadline_days: int
    triggers: list[str] = Field(default_factory=list)


class AiActRules(BaseModel):
    rules: list[AiActRule]


def load_thresholds(path: str | Path | None = None) -> Thresholds:
    return Thresholds.model_validate(load_yaml(path or CONFIG_DIR / "thresholds.yaml"))


def load_model_manifest(path: str | Path | None = None) -> ModelManifest:
    return ModelManifest.model_validate(load_yaml(path or CONFIG_DIR / "model_manifest.yaml"))


def load_ai_act_rules(path: str | Path | None = None) -> AiActRules:
    return AiActRules.model_validate(load_yaml(path or CONFIG_DIR / "ai_act_rules.yaml"))
