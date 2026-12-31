"""
Controller port/adapter abstraction for applying AP configuration changes.

Keeping mutations behind ``APControllerAdapter`` allows the modular monolith to
run closed-loop against the digital twin today and swap in a real Arista CV-CUE
or NETCONF/gNMI controller later without rewriting planner or guardrail logic.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, Optional

from src.analytics.policy_loader import parse_power_dbm, parse_width_mhz
from src.realistic_simulator.constants import channel_to_freq_mhz


@dataclass
class APConfigSnapshot:
    """Reversible snapshot of an AP's tunable radio parameters."""

    ap_id: str
    channel: int
    freq_mhz: float
    channel_width: int
    tx_power_dbm: float
    obss_pd_dbm: float = -82.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ap_id": self.ap_id,
            "channel": self.channel,
            "freq_mhz": self.freq_mhz,
            "channel_width": self.channel_width,
            "tx_power_dbm": self.tx_power_dbm,
            "obss_pd_dbm": self.obss_pd_dbm,
        }


class APControllerAdapter(ABC):
    """Port implemented by simulated or hardware AP controllers."""

    @abstractmethod
    def get_config(self, ap_id: str) -> Optional[APConfigSnapshot]:
        raise NotImplementedError

    @abstractmethod
    def apply_action(
        self, ap_id: str, action: str, recommended_value: str
    ) -> tuple[Optional[APConfigSnapshot], Optional[APConfigSnapshot]]:
        """Apply action and return ``(previous_snapshot, new_snapshot)``."""
        raise NotImplementedError

    @abstractmethod
    def restore_config(self, ap_id: str, snapshot: APConfigSnapshot) -> bool:
        """Restore a prior AP config snapshot during rollback."""
        raise NotImplementedError


class SimulatedControllerAdapter(APControllerAdapter):
    """Thread-safe adapter that mutates the running ``BackgroundSimulator`` twin."""

    def __init__(self, simulator: Any):
        self._simulator = simulator

    def get_config(self, ap_id: str) -> Optional[APConfigSnapshot]:
        return self._simulator.get_ap_config(ap_id)

    def apply_action(
        self, ap_id: str, action: str, recommended_value: str
    ) -> tuple[Optional[APConfigSnapshot], Optional[APConfigSnapshot]]:
        normalized = (action or "").upper()
        kwargs: Dict[str, Any] = {}
        if normalized == "CHANNEL_CHANGE":
            ch = int(recommended_value)
            kwargs["channel"] = ch
            kwargs["freq_mhz"] = channel_to_freq_mhz(ch)
        elif normalized == "WIDTH_ADJUST":
            w = parse_width_mhz(recommended_value)
            if w is None:
                raise ValueError(f"Invalid channel width: {recommended_value}")
            kwargs["channel_width"] = w
        elif normalized in {"POWER_ADJUST", "POWER_INCREASE", "POWER_DECREASE"}:
            p = parse_power_dbm(recommended_value)
            if p is None:
                raise ValueError(f"Invalid TX power: {recommended_value}")
            kwargs["tx_power_dbm"] = p
        elif normalized == "OBSS_PD_ADJUST":
            obss = parse_power_dbm(recommended_value)
            if obss is None:
                raise ValueError(f"Invalid OBSS-PD value: {recommended_value}")
            kwargs["obss_pd_dbm"] = obss
        elif normalized in {"LOAD_BALANCE", "NONE"}:
            cfg = self._simulator.get_ap_config(ap_id)
            return cfg, cfg
        else:
            raise ValueError(f"Unsupported controller action: {action}")

        return self._simulator.apply_ap_config(ap_id, **kwargs)

    def restore_config(self, ap_id: str, snapshot: APConfigSnapshot) -> bool:
        prev, new = self._simulator.apply_ap_config(
            ap_id,
            channel=snapshot.channel,
            freq_mhz=snapshot.freq_mhz,
            channel_width=snapshot.channel_width,
            tx_power_dbm=snapshot.tx_power_dbm,
            obss_pd_dbm=snapshot.obss_pd_dbm,
        )
        return prev is not None and new is not None


class ReplayRadioStore:
    """Single-threaded backing store for the adapter in an isolated replay."""

    def __init__(self, radios: list[Any]):
        self.radios = {radio.ap_id: radio for radio in radios}

    def get_ap_config(self, ap_id: str) -> APConfigSnapshot:
        radio = self.radios[ap_id]
        return APConfigSnapshot(
            ap_id, radio.channel, radio.freq_mhz, radio.channel_width, radio.tx_power_dbm, radio.obss_pd_dbm
        )

    def apply_ap_config(self, ap_id: str, **changes: Any) -> tuple[APConfigSnapshot, APConfigSnapshot]:
        before = self.get_ap_config(ap_id)
        for field, value in changes.items():
            setattr(self.radios[ap_id], field, value)
        return before, self.get_ap_config(ap_id)
