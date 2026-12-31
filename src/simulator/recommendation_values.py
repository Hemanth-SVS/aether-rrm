"""Translate a diagnosis into a concrete, reviewable RRM configuration change."""

from typing import Tuple

from src.realistic_simulator.models import APState


CHANNELS_2_4_GHZ = (1, 6, 11)
CHANNELS_5_GHZ = (36, 40, 44, 48, 149, 153, 157, 161)


def _next_allowed_channel(current_channel: int) -> int:
    """Select a deterministic same-band demo channel for a proposed change.

    The simulator has no live channel-quality history for every candidate.
    Determinism keeps replay behaviour repeatable; a production controller would
    replace this with a scored channel-selection service.
    """
    channels = CHANNELS_2_4_GHZ if current_channel in CHANNELS_2_4_GHZ else CHANNELS_5_GHZ
    if current_channel not in channels:
        return channels[0]
    return channels[(channels.index(current_channel) + 1) % len(channels)]


def build_recommendation_values(
    ap_state: APState,
    action: str,
    root_cause: str = "",
) -> Tuple[str, str]:
    """Return current and proposed values for a simulator recommendation.

    These values are persisted for planner review only. This function never
    mutates ``ap_state``: changing an AP remains an explicit guarded action.
    """
    normalized_action = (action or "").upper()
    normalized_cause = (root_cause or "").lower()

    if normalized_action == "CHANNEL_CHANGE":
        return str(ap_state.channel), str(_next_allowed_channel(ap_state.channel))

    if normalized_action == "WIDTH_ADJUST":
        current_width = f"{ap_state.channel_width}MHz"
        proposed_width = "20MHz" if "congestion" in normalized_cause else "40MHz"
        if current_width == proposed_width:
            proposed_width = "20MHz" if proposed_width == "40MHz" else "40MHz"
        return current_width, proposed_width

    if normalized_action in {"POWER_INCREASE", "POWER_ADJUST"}:
        current_power = round(ap_state.tx_power_dbm, 1)
        proposed_power = min(30.0, current_power + 3.0)
        if proposed_power == current_power:
            proposed_power = max(1.0, current_power - 3.0)
        return f"{current_power:g}dBm", f"{proposed_power:g}dBm"

    if normalized_action == "LOAD_BALANCE":
        return "current_association", "steer_to_best_neighbor"

    return "no_change", "no_change"
