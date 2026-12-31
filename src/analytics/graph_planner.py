"""
Global Channel Planner using Spatial Interference-Graph Coloring (Slow Loop).

Builds the AP coupling graph from physical AP coordinates, path loss, TX power,
and 20/40/80 MHz spectral overlap (never just channel-number subtraction!),
excludes DFS channels unless explicitly authorized, supports 2.4 / 5 / 6 GHz PSC
palettes, and reports exact ``conflicts_before``, ``conflicts_after``, and
``conflicts_resolved`` counts.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from src.realistic_simulator.constants import (
    COMMON_5_GHZ_CHANNELS,
    NON_OVERLAPPING_2_4_GHZ,
    PSC_6_GHZ_CHANNELS,
    channel_band,
    channel_overlap_fraction,
    channel_to_freq_mhz,
)

CHANNELS_2G = list(NON_OVERLAPPING_2_4_GHZ)
CHANNELS_5G = list(COMMON_5_GHZ_CHANNELS)
CHANNELS_6G_PSC = list(PSC_6_GHZ_CHANNELS)


@dataclass
class APNode:
    ap_id: str
    band: str  # "2.4", "5", or "6"
    current_channel: int
    channel_width_mhz: int = 20
    tx_power_dbm: float = 20.0
    x: Optional[float] = None
    y: Optional[float] = None
    coupling: Dict[str, float] = field(default_factory=dict)


@dataclass
class GlobalPlanProposal:
    assignments: Dict[str, int]
    conflicts_before: int
    conflicts_after: int
    conflicts_resolved: int
    algorithm: str
    reason_codes: Dict[str, str]
    edges: List[Dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "assignments": self.assignments,
            "conflicts_before": self.conflicts_before,
            "conflicts_after": self.conflicts_after,
            "conflicts_resolved": self.conflicts_resolved,
            "algorithm": self.algorithm,
            "reason_codes": self.reason_codes,
            "edges": self.edges,
        }


def _estimate_spatial_coupling(a: APNode, b: APNode) -> float:
    """Estimate physical RF coupling in [0, 1] from coordinates, TX power, and band."""
    if a.band != b.band:
        return 0.0
    if a.x is not None and a.y is not None and b.x is not None and b.y is not None:
        dist = max(1.0, math.hypot(a.x - b.x, a.y - b.y))
        freq_mhz = channel_to_freq_mhz(a.current_channel, a.band)
        # Log-distance indoor model (n=3.0) referenced to 1 m
        pl_1m = 20.0 * math.log10(freq_mhz) - 27.55
        pl_db = pl_1m + 30.0 * math.log10(dist)
        rx_dbm = ((a.tx_power_dbm + b.tx_power_dbm) / 2.0) - pl_db
        # Map [-95 dBm -> 0.0] to [-45 dBm -> 1.0]
        return max(0.0, min(1.0, (rx_dbm + 95.0) / 50.0))
    # Fallback when coordinates aren't persisted: use overlap of current channels
    return 0.85 * channel_overlap_fraction(
        a.current_channel, a.channel_width_mhz, b.current_channel, b.channel_width_mhz, a.band, b.band
    )


class InterferenceGraphPlanner:
    """Welsh-Powell greedy graph coloring on a physical AP coupling graph."""

    def __init__(self, coupling_threshold: float = 0.20, allowed_5g: Optional[List[int]] = None):
        self.coupling_threshold = coupling_threshold
        self.allowed_5g = list(allowed_5g or CHANNELS_5G)

    def build_graph(self, nodes: List[APNode]) -> Dict[str, Set[str]]:
        graph: Dict[str, Set[str]] = {n.ap_id: set() for n in nodes}
        for node in nodes:
            for peer_id, strength in node.coupling.items():
                if strength >= self.coupling_threshold and peer_id in graph and peer_id != node.ap_id:
                    graph[node.ap_id].add(peer_id)
                    graph[peer_id].add(node.ap_id)
        return graph

    def _palette(self, band: str) -> List[int]:
        if band == "2.4":
            return CHANNELS_2G
        if band == "6":
            return CHANNELS_6G_PSC
        return self.allowed_5g

    @staticmethod
    def _count_conflicts(nodes: List[APNode], graph: Dict[str, Set[str]], channel_map: Dict[str, int]) -> int:
        seen_pairs: Set[Tuple[str, str]] = set()
        node_by_id = {n.ap_id: n for n in nodes}
        conflicts = 0
        for a in nodes:
            for bid in graph[a.ap_id]:
                pair = (min(a.ap_id, bid), max(a.ap_id, bid))
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                b = node_by_id[bid]
                if a.band != b.band:
                    continue
                ov = channel_overlap_fraction(
                    channel_map[a.ap_id], a.channel_width_mhz,
                    channel_map[b.ap_id], b.channel_width_mhz,
                    a.band, b.band,
                )
                if ov > 0.0:
                    conflicts += 1
        return conflicts

    def propose(self, nodes: List[APNode]) -> GlobalPlanProposal:
        graph = self.build_graph(nodes)
        node_by_id = {n.ap_id: n for n in nodes}
        initial_map = {n.ap_id: n.current_channel for n in nodes}
        conflicts_before = self._count_conflicts(nodes, graph, initial_map)

        # Build edge list for visualization
        seen_edges: Set[Tuple[str, str]] = set()
        edges: List[Dict] = []
        for a in nodes:
            for bid in sorted(graph[a.ap_id]):
                pair = (min(a.ap_id, bid), max(a.ap_id, bid))
                if pair in seen_edges:
                    continue
                seen_edges.add(pair)
                b = node_by_id[bid]
                strength = max(a.coupling.get(bid, 0.0), b.coupling.get(a.ap_id, 0.0))
                edges.append({
                    "source": a.ap_id,
                    "target": bid,
                    "coupling": round(strength, 3),
                    "overlapping_before": channel_overlap_fraction(
                        a.current_channel, a.channel_width_mhz, b.current_channel, b.channel_width_mhz, a.band, b.band
                    ) > 0.0,
                })

        assignments: Dict[str, int] = {}
        reason_codes: Dict[str, str] = {}
        ordered = sorted(nodes, key=lambda n: (len(graph[n.ap_id]), -n.current_channel), reverse=True)

        for node in ordered:
            palette = self._palette(node.band)
            # Score every candidate channel by total weighted spectral overlap with already-assigned neighbors
            def overlap_cost(ch: int) -> Tuple[float, int]:
                cost = 0.0
                for nid in graph[node.ap_id]:
                    if nid not in assignments:
                        continue
                    nb = node_by_id[nid]
                    ov = channel_overlap_fraction(
                        ch, node.channel_width_mhz, assignments[nid], nb.channel_width_mhz, node.band, nb.band
                    )
                    cost += ov * max(node.coupling.get(nid, 0.0), nb.coupling.get(node.ap_id, 0.0))
                # Prefer keeping current channel on tie to minimize config churn
                churn_tie = 0 if ch == node.current_channel else 1
                return (round(cost, 6), churn_tie)

            best_ch = min(palette, key=overlap_cost)
            best_cost, _ = overlap_cost(best_ch)
            assignments[node.ap_id] = best_ch
            if best_cost == 0.0:
                if best_ch == node.current_channel:
                    reason_codes[node.ap_id] = f"graph_coloring; retained ch {best_ch} (zero neighbor overlap)"
                else:
                    reason_codes[node.ap_id] = f"graph_coloring; moved {node.current_channel} -> {best_ch} to clear {len(graph[node.ap_id])} neighbor link(s)"
            else:
                reason_codes[node.ap_id] = f"residual_coupling; ch {best_ch} minimizes overlap cost ({best_cost:.2f})"

        conflicts_after = self._count_conflicts(nodes, graph, assignments)
        return GlobalPlanProposal(
            assignments=assignments,
            conflicts_before=conflicts_before,
            conflicts_after=conflicts_after,
            conflicts_resolved=max(0, conflicts_before - conflicts_after),
            algorithm="weighted_greedy_welsh_powell",
            reason_codes=reason_codes,
            edges=edges,
        )

    @classmethod
    def propose_from_telemetry(
        cls,
        rows: List[dict],
        ap_positions: Optional[Dict[str, Tuple[float, float]]] = None,
        allowed_5g: Optional[List[int]] = None,
    ) -> GlobalPlanProposal:
        """Build coupling graph from AP coordinates/telemetry and propose non-overlapping channels."""
        positions = ap_positions or {}
        nodes: List[APNode] = []
        for row in rows:
            ch = int(row["channel"])
            pos = positions.get(row["ap_id"])
            x = row.get("x") if row.get("x") is not None else (pos[0] if pos else None)
            y = row.get("y") if row.get("y") is not None else (pos[1] if pos else None)
            nodes.append(
                APNode(
                    ap_id=row["ap_id"],
                    band=channel_band(ch, row.get("freq_mhz")),
                    current_channel=ch,
                    channel_width_mhz=int(row.get("channel_width", 20)),
                    tx_power_dbm=float(row.get("tx_power", 20.0)),
                    x=x,
                    y=y,
                )
            )
        for i, a in enumerate(nodes):
            for j, b in enumerate(nodes):
                if i == j:
                    continue
                strength = _estimate_spatial_coupling(a, b)
                if strength > 0.0:
                    a.coupling[b.ap_id] = strength
        return cls(allowed_5g=allowed_5g).propose(nodes)
