"""Hashing-, Signatur- und Hash-Chain-Helfer.

Alle Ausgaben sind deterministisch (kanonisches JSON mit sortierten Schluesseln).
Genutzt fuer:
- Signatur des Hermes-Gate-Contracts (``runtime/gate_state.json``)
- Hash-Verkettung des Append-only-Audit-Logs (Art. 12)
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
from typing import Any


def canonical_json(obj: Any) -> str:
    """Kanonische JSON-Repraesentation (stabil sortiert, kompakt)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def sha256_hex(data: str | bytes) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def canonical_sha256(obj: Any) -> str:
    return sha256_hex(canonical_json(obj))


def chain_hash(prev_hash: str, payload: dict[str, Any]) -> str:
    """Naechster Hash in einer Hash-Chain: sha256(prev_hash || canonical(payload))."""
    return sha256_hex(prev_hash + canonical_json(payload))


def hmac_sign(payload: dict[str, Any], key: bytes) -> str:
    digest = hmac.new(key, canonical_json(payload).encode("utf-8"), hashlib.sha256).hexdigest()
    return f"hmac-sha256:{digest}"


def hmac_verify(payload: dict[str, Any], signature: str, key: bytes) -> bool:
    expected = hmac_sign(payload, key)
    return hmac.compare_digest(expected, signature or "")


def load_or_create_key(path: str | Path) -> bytes:
    """Laedt (oder erzeugt) einen lokalen HMAC-Schluessel.

    Der Schluessel bleibt lokal (nicht im Repo); Rechte werden - wo moeglich -
    auf 0600 gesetzt.
    """
    p = Path(path)
    if p.exists():
        data = p.read_bytes()
        if data:
            return data
    p.parent.mkdir(parents=True, exist_ok=True)
    key = os.urandom(32)
    p.write_bytes(key)
    try:  # POSIX; unter Windows ein No-op
        os.chmod(p, 0o600)
    except OSError:
        pass
    return key
