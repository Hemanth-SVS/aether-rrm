"""
Adaptive Sensing Radio Scheduler using Discounted UCB1 (D-UCB).

Handles non-stationary RF environments (e.g., microwave turning on/off) by
exponentially discounting stale scan rewards, prioritizes DFS pre-scans when
required, tracks *measured* airtime cost against a hard <2% SLA budget, and is
thread-safe for concurrent FastAPI reads and background simulator updates.
"""

from __future__ import annotations

import math
import threading
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, List, Optional, Set, Tuple

from src.realistic_simulator.constants import DFS_5_GHZ_CHANNELS


@dataclass
class ChannelArm:
    """Discounted bandit statistics for one Wi-Fi channel."""

    channel: int
    pulls: int = 0
    discounted_pulls: float = 0.0
    discounted_reward: float = 0.0
    last_dwell_ms: Optional[float] = None
    last_busy_fraction: float = 0.0
    last_interferer_count: int = 0
    is_dfs: bool = False
    dfs_cac_completed: bool = False

    @property
    def mean_reward(self) -> float:
        if self.discounted_pulls <= 1e-9:
            return 0.0
        return self.discounted_reward / self.discounted_pulls


@dataclass
class SensingScheduleDecision:
    """Read-only snapshot of one channel scheduling decision."""

    selected_channel: int
    dwell_ms: int
    ucb_score: Optional[float]
    reason: str
    arm_stats: List[Dict]
    sensing_airtime_budget_percent: float


class MultiArmedBanditScheduler:
    """
    Thread-safe Discounted UCB1 scheduler with DFS pre-scan priority and
    measured airtime budget enforcement (target < 2.0% of total AP airtime).
    """

    def __init__(
        self,
        channels: Optional[List[int]] = None,
        base_dwell_ms: int = 40,
        max_dwell_ms: int = 160,
        exploration_c: float = 1.2,
        discount_gamma: float = 0.92,
        max_airtime_percent: float = 1.9,
        dfs_channels: Optional[Set[int]] = None,
    ):
        self.channels = list(channels or [1, 6, 11, 36, 40, 44, 48, 149, 153, 157, 161])
        self.base_dwell_ms = base_dwell_ms
        self.max_dwell_ms = max_dwell_ms
        self.exploration_c = exploration_c
        self.discount_gamma = discount_gamma
        self.max_airtime_percent = max_airtime_percent
        self.dfs_channels = set(dfs_channels if dfs_channels is not None else DFS_5_GHZ_CHANNELS)
        self._lock = threading.Lock()
        self._arms: Dict[int, ChannelArm] = {
            ch: ChannelArm(channel=ch, is_dfs=(ch in self.dfs_channels)) for ch in self.channels
        }
        self._total_pulls = 0
        self._total_discounted_pulls = 0.0
        # Rolling window of (dwell_ms, period_ms) for real measured airtime cost
        self._scan_history: Deque[Tuple[float, float]] = deque(maxlen=120)

    def _clamp_dwell_for_budget(self, requested_dwell_ms: int, period_ms: float = 15_000.0) -> int:
        max_dwell_allowed = max(10, int((self.max_airtime_percent / 100.0) * period_ms))
        return max(10, min(requested_dwell_ms, max_dwell_allowed))

    def observe(
        self,
        channel: int,
        busy_fraction: float,
        interferer_count: int = 0,
        dwell_ms: Optional[int] = None,
        period_ms: float = 15_000.0,
        dfs_cac_completed: bool = False,
    ) -> None:
        """Record a completed scan observation and apply D-UCB exponential decay."""
        reward = max(0.0, min(1.0, float(busy_fraction) + 0.15 * float(interferer_count)))
        with self._lock:
            if channel not in self._arms:
                self._arms[channel] = ChannelArm(channel=channel, is_dfs=(channel in self.dfs_channels))
                self.channels.append(channel)

            # Discount all arms so old bursty events fade automatically
            for arm in self._arms.values():
                arm.discounted_pulls *= self.discount_gamma
                arm.discounted_reward *= self.discount_gamma
            self._total_discounted_pulls *= self.discount_gamma

            target = self._arms[channel]
            target.pulls += 1
            target.discounted_pulls += 1.0
            target.discounted_reward += reward
            target.last_busy_fraction = float(busy_fraction)
            target.last_interferer_count = int(interferer_count)
            if dfs_cac_completed:
                target.dfs_cac_completed = True
            self._total_pulls += 1
            self._total_discounted_pulls += 1.0

            effective_dwell = float(dwell_ms if dwell_ms is not None else self.base_dwell_ms)
            target.last_dwell_ms = effective_dwell
            self._scan_history.append((effective_dwell, max(1000.0, period_ms)))

    def _ucb_score(self, arm: ChannelArm) -> float:
        if arm.discounted_pulls < 1e-6:
            return float("inf")
        n_eff = max(1.0, self._total_discounted_pulls)
        exploration = self.exploration_c * math.sqrt(math.log(max(2.0, n_eff)) / arm.discounted_pulls)
        return arm.mean_reward + exploration

    def _arm_stats_locked(self) -> List[Dict]:
        return [
            {
                "channel": arm.channel,
                "pulls": arm.pulls,
                "last_dwell_ms": arm.last_dwell_ms,
                "discounted_pulls": round(arm.discounted_pulls, 3),
                "mean_reward": round(arm.mean_reward, 4),
                "last_busy_fraction": round(arm.last_busy_fraction, 4),
                "last_interferer_count": arm.last_interferer_count,
                "is_dfs": arm.is_dfs,
                "dfs_cac_completed": arm.dfs_cac_completed,
            }
            for arm in sorted(self._arms.values(), key=lambda a: a.channel)
        ]

    def _measured_airtime_locked(self, scans_per_minute: int = 8) -> float:
        if self._scan_history:
            total_dwell = sum(d for d, _ in self._scan_history)
            total_period = sum(p for _, p in self._scan_history)
            return round((total_dwell / max(1.0, total_period)) * 100.0, 4)
        avg_dwell = (self.base_dwell_ms + self.max_dwell_ms) / 2.0
        return round((scans_per_minute * avg_dwell / 60_000.0) * 100.0, 4)

    def sensing_airtime_budget_percent(self, scans_per_minute: int = 8) -> float:
        """Return *measured* sensing airtime % (or projected estimate before first scan)."""
        with self._lock:
            return self._measured_airtime_locked(scans_per_minute=scans_per_minute)

    def peek_next(self, period_ms: float = 15_000.0) -> SensingScheduleDecision:
        """Pure read-only recommendation for the next channel to scan (safe for GET)."""
        with self._lock:
            # 1. Prioritize any un-scanned DFS channel requiring pre-scan/CAC
            for ch in self.channels:
                arm = self._arms[ch]
                if arm.is_dfs and not arm.dfs_cac_completed:
                    dwell = self._clamp_dwell_for_budget(self.max_dwell_ms, period_ms)
                    return SensingScheduleDecision(
                        selected_channel=ch,
                        dwell_ms=dwell,
                        ucb_score=None,
                        reason="dfs_prescan_priority",
                        arm_stats=self._arm_stats_locked(),
                        sensing_airtime_budget_percent=self._measured_airtime_locked(),
                    )

            # 2. Cold-start coverage of unvisited arms
            for ch in self.channels:
                if self._arms[ch].pulls == 0:
                    dwell = self._clamp_dwell_for_budget(self.base_dwell_ms, period_ms)
                    return SensingScheduleDecision(
                        selected_channel=ch,
                        dwell_ms=dwell,
                        ucb_score=None,
                        reason="cold_start_exploration",
                        arm_stats=self._arm_stats_locked(),
                        sensing_airtime_budget_percent=self._measured_airtime_locked(),
                    )

            # 3. Discounted UCB1 selection
            best_ch = max(self.channels, key=lambda ch: self._ucb_score(self._arms[ch]))
            score = self._ucb_score(self._arms[best_ch])
            arm = self._arms[best_ch]
            requested_dwell = int(
                self.base_dwell_ms
                + (self.max_dwell_ms - self.base_dwell_ms) * min(1.0, arm.last_busy_fraction * 2.0)
            )
            dwell = self._clamp_dwell_for_budget(requested_dwell, period_ms)
            return SensingScheduleDecision(
                selected_channel=best_ch,
                dwell_ms=dwell,
                ucb_score=round(score, 4) if math.isfinite(score) else None,
                reason="discounted_ucb1_noisy_channel_focus",
                arm_stats=self._arm_stats_locked(),
                sensing_airtime_budget_percent=self._measured_airtime_locked(),
            )

    def select_next(self, period_ms: float = 15_000.0) -> SensingScheduleDecision:
        """Backward-compatible alias for ``peek_next``."""
        return self.peek_next(period_ms=period_ms)
