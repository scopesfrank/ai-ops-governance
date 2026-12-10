# Security Policy

## Geltungsbereich
Lokales Referenz-Projekt (Governance-as-Code). Keine externen Dienste, keine
paid APIs. LLM-/Embedding-Aufrufe laufen im Test deterministisch gegen Fixtures.

## Grundsaetze
- Keine Secrets im Repo. Der HMAC-Schluessel (`runtime/gate.key`) wird lokal
  erzeugt und ist via `.gitignore` ausgenommen.
- Secret-Scan via gitleaks (`.pre-commit-config.yaml`, `.gitleaks.toml`).
- Append-only, hash-verkettetes Audit-Log (Manipulation wird erkannt).
- Gate-Contract signiert (HMAC-SHA256) + hash-verkettet.

## Melden
Sicherheitsrelevante Befunde bitte vertraulich an den Betreiber melden; nicht
oeffentlich als Issue einstellen.