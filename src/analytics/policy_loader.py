"""
Validated policy template loader backed by PyYAML and Pydantic v2.

Loads exportable SLO catalogs, change guardrails, and privacy retention policies
from ``config/policies/*.yaml`` and validates every field (including YAML lists).
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Dict, List, Optional

import yaml
from pydantic import BaseModel, Field

POLICY_DIR = Path(__file__).resolve().parents[2] / "config" / "policies"


class FleetSLO(BaseModel):
    p95_retry_rate_max: float = Field(0.08, ge=0.0, le=1.0)
    p95_uplink_per_max: float = Field(0.12, ge=0.0, le=1.0)
    config_churn_max_per_ap_day: float = Field(0.2, ge=0.0)
    sensing_airtime_max_percent: float = Field(2.0, gt=0.0, le=100.0)
    edge_client_throughput_lift_target_percent: float = Field(18.0, ge=0.0)


class RolePolicy(BaseModel):
    max_channel_width_mhz: int = Field(80, ge=20, le=160)
    max_latency_ms: Optional[float] = Field(None, gt=0.0)
    priority: Optional[str] = None
    changes_allowed: bool = True
    quiet_hours_only: bool = False
    band_steering: Optional[str] = None
    target_median_qoe: Optional[float] = Field(None, ge=0.0, le=100.0)


class SLOPolicy(BaseModel):
    version: int = 1
    fleet: FleetSLO = Field(default_factory=FleetSLO)
    roles: Dict[str, RolePolicy] = Field(
        default_factory=lambda: {"default": RolePolicy()}
    )


class HysteresisConfig(BaseModel):
    power_min_delta_db: float = Field(2.0, ge=0.0)
    width_min_steps: int = Field(1, ge=1)


class RollbackConfig(BaseModel):
    auto_revert_on_kpi_degrade_percent: float = Field(10.0, gt=0.0, le=100.0)
    observation_window_minutes: int = Field(15, ge=1)


class TimeWindowsConfig(BaseModel):
    avoid_peak_hours: bool = True
    peak_hours: str = "09:00-17:00"


class RegulatoryConfig(BaseModel):
    allowed_2g_channels: List[int] = Field(default_factory=lambda: [1, 6, 11])
    allowed_5g_channels: List[int] = Field(
        default_factory=lambda: [36, 40, 44, 48, 149, 153, 157, 161]
    )
    dfs_5g_channels: List[int] = Field(
        default_factory=lambda: [52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128, 132, 136, 140, 144]
    )
    allow_dfs_without_cac: bool = False
    eirp_min_dbm: float = Field(1.0)
    eirp_max_dbm: float = Field(30.0)


class GuardrailPolicy(BaseModel):
    version: int = 1
    confidence_floor: float = Field(0.70, ge=0.0, le=1.0)
    cooldown_hours: float = Field(4.0, ge=0.0)
    max_changes_per_ap_per_window: int = Field(1, ge=1)
    change_window_hours: float = Field(4.0, gt=0.0)
    blast_radius_max_aps: int = Field(3, ge=1)
    hysteresis: HysteresisConfig = Field(default_factory=HysteresisConfig)
    rollback: RollbackConfig = Field(default_factory=RollbackConfig)
    time_windows: TimeWindowsConfig = Field(default_factory=TimeWindowsConfig)
    regulatory: RegulatoryConfig = Field(default_factory=RegulatoryConfig)


class PrivacyPolicy(BaseModel):
    version: int = 1
    pii_collection: bool = False
    mac_address_handling: str = "hashed_or_not_collected"
    client_identifiers: str = "synthetic_or_ephemeral"
    opt_out_supported: bool = True
    retention_days: int = Field(30, ge=1)
    telemetry_fields_excluded: List[str] = Field(
        default_factory=lambda: ["raw_mac", "hostname", "user_identity"]
    )
    mdm_guidance: str = "no_agent_mandated"


_POWER_RE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*(?:dBm)?\s*$", re.IGNORECASE)
_WIDTH_RE = re.compile(r"^\s*(\d+)\s*(?:MHz)?\s*$", re.IGNORECASE)
_WINDOW_RE = re.compile(r"^(\d{2}):(\d{2})-(\d{2}):(\d{2})$")


def parse_power_dbm(value: Optional[str]) -> Optional[float]:
    """Parse signed transmit power strings such as '-5dBm', '14dBm', or '18.5'."""
    if value is None:
        return None
    match = _POWER_RE.match(str(value))
    if not match:
        return None
    return float(match.group(1))


def parse_width_mhz(value: Optional[str]) -> Optional[int]:
    """Parse channel width strings such as '20MHz' or '40'."""
    if value is None:
        return None
    match = _WIDTH_RE.match(str(value))
    if not match:
        return None
    return int(match.group(1))


def is_in_peak_hours(peak_hours: str, hour_utc: int, minute_utc: int = 0) -> bool:
    """Return True if (hour_utc, minute_utc) falls inside 'HH:MM-HH:MM'."""
    match = _WINDOW_RE.match(peak_hours.strip())
    if not match:
        return False
    sh, sm, eh, em = (int(g) for g in match.groups())
    now_m = hour_utc * 60 + minute_utc
    start_m = sh * 60 + sm
    end_m = eh * 60 + em
    if start_m <= end_m:
        return start_m <= now_m < end_m
    return now_m >= start_m or now_m < end_m


def _validate_policy_name(name: str) -> str:
    """Guard against path traversal on user-supplied policy names."""
    if not re.match(r"^[a-zA-Z0-9_-]+$", name):
        raise FileNotFoundError(f"Invalid policy name '{name}'")
    return name


def load_policy(name: str, policy_dir: Path | None = None) -> Dict[str, Any]:
    """Load and safely parse a YAML or JSON policy template by stem name."""
    safe_name = _validate_policy_name(name)
    base_dir = policy_dir or POLICY_DIR
    for ext in (".yaml", ".yml", ".json"):
        path = base_dir / f"{safe_name}{ext}"
        if path.exists():
            raw = path.read_text(encoding="utf-8")
            if ext == ".json":
                parsed = json.loads(raw)
            else:
                parsed = yaml.safe_load(raw)
            if parsed is None:
                return {}
            if not isinstance(parsed, dict):
                raise ValueError(f"Policy '{safe_name}' must be a mapping at top level")
            return parsed
    raise FileNotFoundError(f"Policy template '{safe_name}' not found in {base_dir}")


def load_slo_policy() -> SLOPolicy:
    return SLOPolicy.model_validate(load_policy("default_slo"))


def load_guardrail_policy() -> GuardrailPolicy:
    return GuardrailPolicy.model_validate(load_policy("change_guardrails"))


def load_privacy_policy() -> PrivacyPolicy:
    return PrivacyPolicy.model_validate(load_policy("privacy_retention"))


def list_policies(policy_dir: Path | None = None) -> List[Dict[str, str]]:
    base_dir = policy_dir or POLICY_DIR
    if not base_dir.exists():
        return []
    entries = []
    for path in sorted(base_dir.glob("*")):
        if path.suffix.lower() in {".yaml", ".yml", ".json"}:
            entries.append({"name": path.stem, "format": path.suffix.lstrip("."), "path": str(path)})
    return entries


def save_policy(name: str, content: Dict[str, Any], policy_dir: Path | None = None) -> Path:
    """Validate and persist a policy YAML template."""
    safe_name = _validate_policy_name(name)
    if safe_name == "default_slo":
        validated = SLOPolicy.model_validate(content).model_dump()
    elif safe_name == "change_guardrails":
        validated = GuardrailPolicy.model_validate(content).model_dump()
    elif safe_name == "privacy_retention":
        validated = PrivacyPolicy.model_validate(content).model_dump()
    else:
        validated = content

    base_dir = policy_dir or POLICY_DIR
    base_dir.mkdir(parents=True, exist_ok=True)
    path = base_dir / f"{safe_name}.yaml"
    # Replace only after a complete write so concurrent simulator reads see a valid document.
    text = yaml.safe_dump(validated, sort_keys=False)
    with NamedTemporaryFile(dir=base_dir, mode="w", encoding="utf-8", delete=False) as temp:
        staged = Path(temp.name)
        try:
            temp.write(text)
        except OSError:
            temp.close()
            staged.unlink(missing_ok=True)
            raise
    try:
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)
    clear_policy_cache()
    return path


@lru_cache(maxsize=1)
def get_guardrail_defaults() -> Dict[str, Any]:
    """Return validated merged SLO, guardrail, and privacy policy dicts."""
    try:
        slo = load_slo_policy().model_dump()
    except FileNotFoundError:
        slo = SLOPolicy().model_dump()
    try:
        guardrails = load_guardrail_policy().model_dump()
    except FileNotFoundError:
        guardrails = GuardrailPolicy().model_dump()
    try:
        privacy = load_privacy_policy().model_dump()
    except FileNotFoundError:
        privacy = PrivacyPolicy().model_dump()
    return {"slo": slo, "guardrails": guardrails, "privacy": privacy}


def clear_policy_cache() -> None:
    get_guardrail_defaults.cache_clear()


WIDTH_STEPS = [20, 40, 80, 160]


def evaluate_policy_guardrails(
    *,
    action: str,
    current_value: Optional[str],
    recommended_value: Optional[str],
    confidence: float,
    recent_ap_commits_in_window: int,
    active_domain_commits_in_window: int,
    role: str = "default",
    hour_utc: Optional[int] = None,
    minute_utc: int = 0,
    is_emergency: bool = False,
    guardrails_policy: Optional[GuardrailPolicy] = None,
    slo_policy: Optional[SLOPolicy] = None,
) -> List[Dict[str, Any]]:
    """
    Evaluate all policy-driven safety guardrails for a proposed AP mutation.

    Reads limits from validated YAML policies rather than hardcoded constants.
    """
    gp = guardrails_policy or GuardrailPolicy.model_validate(get_guardrail_defaults()["guardrails"])
    sp = slo_policy or SLOPolicy.model_validate(get_guardrail_defaults()["slo"])
    role_policy = sp.roles.get(role) or sp.roles.get("default") or RolePolicy()
    normalized_action = (action or "").upper()
    recommended = str(recommended_value or "")
    results: List[Dict[str, Any]] = []

    # 1. Confidence floor
    results.append({
        "name": "confidence_floor",
        "passed": confidence >= gp.confidence_floor,
        "detail": f"confidence={confidence:.2f}; minimum={gp.confidence_floor:.2f}",
    })

    # 2. Per-AP change budget / cooldown window
    budget_ok = is_emergency or (recent_ap_commits_in_window < gp.max_changes_per_ap_per_window)
    results.append({
        "name": "change_budget",
        "passed": budget_ok,
        "detail": (
            f"ap_commits={recent_ap_commits_in_window} "
            f"max={gp.max_changes_per_ap_per_window} per {gp.change_window_hours:g}h window"
            + (" (emergency bypass)" if is_emergency else "")
        ),
    })

    # 3. Blast radius across RF domain
    blast_ok = is_emergency or (active_domain_commits_in_window < gp.blast_radius_max_aps)
    results.append({
        "name": "blast_radius",
        "passed": blast_ok,
        "detail": f"domain_commits={active_domain_commits_in_window}; limit={gp.blast_radius_max_aps} APs",
    })

    # 4. Peak-hour maintenance window
    if gp.time_windows.avoid_peak_hours and hour_utc is not None:
        in_peak = is_in_peak_hours(gp.time_windows.peak_hours, hour_utc, minute_utc)
        window_ok = (not in_peak) or is_emergency or (normalized_action == "NONE")
        results.append({
            "name": "time_window",
            "passed": window_ok,
            "detail": (
                f"hour_utc={hour_utc:02d}:{minute_utc:02d}; peak={gp.time_windows.peak_hours}"
                + (" (incident bypass)" if (in_peak and is_emergency) else "")
            ),
        })
    else:
        results.append({
            "name": "time_window",
            "passed": True,
            "detail": "peak-hour gate inactive or not constrained",
        })

    # 5. Per-SSID / role policy (e.g., exam_hall read-only, voice_wlan max 20 MHz)
    role_ok = role_policy.changes_allowed or is_emergency or (normalized_action == "NONE")
    role_detail = f"role={role}; changes_allowed={role_policy.changes_allowed}; max_width={role_policy.max_channel_width_mhz}MHz"
    if normalized_action == "WIDTH_ADJUST":
        target_w = parse_width_mhz(recommended)
        if target_w is None or target_w > role_policy.max_channel_width_mhz:
            role_ok = False
            role_detail += f"; requested={recommended} exceeds role max"
    results.append({
        "name": "role_slo_policy",
        "passed": role_ok,
        "detail": role_detail,
    })

    # 6. Action-specific regulatory, EIRP, DFS, and hysteresis checks
    if normalized_action == "CHANNEL_CHANGE":
        try:
            channel = int(recommended)
        except ValueError:
            channel = -1
        allowed = set(gp.regulatory.allowed_2g_channels) | set(gp.regulatory.allowed_5g_channels)
        is_dfs = channel in set(gp.regulatory.dfs_5g_channels)
        reg_pass = channel in allowed or (is_dfs and gp.regulatory.allow_dfs_without_cac)
        results.append({
            "name": "regulatory_channel",
            "passed": reg_pass,
            "detail": (
                f"channel={channel}; dfs={is_dfs}; "
                f"allowed_non_dfs={sorted(allowed)}"
            ),
        })
    elif normalized_action in {"POWER_ADJUST", "POWER_INCREASE", "POWER_DECREASE"}:
        power = parse_power_dbm(recommended)
        eirp_ok = (
            power is not None
            and gp.regulatory.eirp_min_dbm <= power <= gp.regulatory.eirp_max_dbm
        )
        results.append({
            "name": "eirp_limit",
            "passed": eirp_ok,
            "detail": (
                f"parsed_power={power} dBm; "
                f"allowed=[{gp.regulatory.eirp_min_dbm}, {gp.regulatory.eirp_max_dbm}] dBm"
            ),
        })
        cur_power = parse_power_dbm(current_value)
        if cur_power is not None and power is not None:
            delta = abs(power - cur_power)
            results.append({
                "name": "hysteresis_power_delta",
                "passed": delta >= gp.hysteresis.power_min_delta_db,
                "detail": f"delta={delta:.1f} dB; minimum={gp.hysteresis.power_min_delta_db:.1f} dB",
            })
    elif normalized_action == "WIDTH_ADJUST":
        target_w = parse_width_mhz(recommended)
        cur_w = parse_width_mhz(current_value)
        width_ok = target_w in {20, 40, 80} and (target_w <= role_policy.max_channel_width_mhz)
        results.append({
            "name": "channel_width_set",
            "passed": width_ok,
            "detail": f"width={recommended}; allowed={{20,40,80}}MHz and <= {role_policy.max_channel_width_mhz}MHz",
        })
        if cur_w in WIDTH_STEPS and target_w in WIDTH_STEPS:
            steps = abs(WIDTH_STEPS.index(target_w) - WIDTH_STEPS.index(cur_w))
            results.append({
                "name": "hysteresis_width_step",
                "passed": steps >= gp.hysteresis.width_min_steps,
                "detail": f"width_steps={steps}; minimum={gp.hysteresis.width_min_steps}",
            })
    elif normalized_action == "OBSS_PD_ADJUST":
        obss = parse_power_dbm(recommended)
        obss_ok = obss is not None and -82.0 <= obss <= -62.0
        results.append({
            "name": "obss_pd_bounds",
            "passed": obss_ok,
            "detail": f"obss_pd={obss} dBm; allowed=[-82, -62] dBm",
        })
    else:
        results.append({
            "name": "monitor_only",
            "passed": normalized_action in {"NONE", "LOAD_BALANCE"},
            "detail": f"action={normalized_action or 'UNKNOWN'}",
        })

    # 7. Reject no-op changes
    if current_value is not None and recommended_value is not None:
        results.append({
            "name": "no_empty_change",
            "passed": (str(current_value) != str(recommended_value)) or normalized_action == "NONE",
            "detail": "recommended value must differ from current value for a config change",
        })

    return results
