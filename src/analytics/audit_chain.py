"""
Tamper-evident SHA-256 hash chaining for PlannerAudit records.

Each audit entry commits to its predecessor's digest (``prev_hash``) and its own
canonical JSON payload, enabling automated verification that no historical audit
row was silently altered or deleted.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Iterable, Optional, Tuple

GENESIS_HASH = "0" * 64


def compute_audit_hash(
    *,
    prev_hash: str,
    ap_id: str,
    action: str,
    current_value: Optional[str],
    recommended_value: Optional[str],
    status: str,
    rollback_token: str,
    operator: str,
    reason: Optional[str],
    timestamp_iso: str,
) -> str:
    payload: Dict[str, Any] = {
        "prev_hash": prev_hash,
        "ap_id": ap_id,
        "action": action,
        "current_value": current_value,
        "recommended_value": recommended_value,
        "status": status,
        "rollback_token": rollback_token,
        "operator": operator,
        "reason": reason,
        "timestamp_iso": timestamp_iso,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def verify_audit_chain(entries: Iterable[Any]) -> Tuple[bool, Optional[int], str]:
    """
    Verify sequential hash integrity of audit ORM rows ordered oldest -> newest.

    Returns ``(is_valid, broken_entry_id, detail)``.
    """
    expected_prev = GENESIS_HASH
    checked = 0
    for entry in entries:
        ts_iso = entry.timestamp.isoformat() if entry.timestamp else ""
        actual_prev = entry.prev_hash or GENESIS_HASH
        if actual_prev != expected_prev:
            return False, getattr(entry, "id", None), "prev_hash mismatch (broken chain or deletion)"
        recomputed = compute_audit_hash(
            prev_hash=actual_prev,
            ap_id=entry.ap_id,
            action=entry.action,
            current_value=entry.current_value,
            recommended_value=entry.recommended_value,
            status=entry.status,
            rollback_token=entry.rollback_token,
            operator=entry.operator,
            reason=entry.reason,
            timestamp_iso=ts_iso,
        )
        if entry.entry_hash != recomputed:
            return False, getattr(entry, "id", None), "entry_hash mismatch (payload tampered)"
        expected_prev = entry.entry_hash
        checked += 1
    return True, None, f"Verified {checked} chained audit entries"
