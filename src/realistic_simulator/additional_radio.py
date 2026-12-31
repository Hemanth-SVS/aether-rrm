"""
Additional (Sensing) Radio Model for the Client-Aware WiFi RRM Simulator.

Models a dedicated sensing radio that operates independently from the serving
radio. Produces physically grounded spectrum sweeps across a channel with
distinct RF spectral signatures for:
- Neighbor Wi-Fi AP (OFDM flat-top plateau with raised-cosine skirts)
- Microwave oven (sweeping magnetron high-crest-factor lobe)
- Bluetooth / BLE (narrowband FHSS hopping spikes)
- Zigbee / 802.15.4 (single narrowband DSSS bell lobe)
- Adjacent-channel leakage (asymmetric spectral edge shoulder)

Sources:
    - Arista Networks Cognitive WiFi documentation
    - IEEE 802.11ax-2021 Section 27 (Spectrum Management)
"""

from __future__ import annotations

import logging
import math
import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from src.realistic_simulator.constants import (
    BANDWIDTH_PARAMS,
    SUBCARRIER_SPACING_KHZ,
    THERMAL_NOISE_DENSITY_DBM_HZ,
    InterferenceType,
    channel_to_freq_mhz,
    dbm_to_mw,
    mw_to_dbm,
)
from src.realistic_simulator.environment import Point, WirelessEnvironment

logger = logging.getLogger("RRM.SensingRadio")


@dataclass
class FFTBin:
    """A single FFT frequency bin measurement."""

    freq_mhz: float
    power_dbm: float


@dataclass
class SpectrumSnapshot:
    """A complete FFT snapshot across the channel bandwidth."""

    channel: int
    center_freq_mhz: float
    bandwidth_mhz: int
    bins: List[FFTBin] = field(default_factory=list)
    noise_floor_dbm: float = -95.0
    peak_power_dbm: float = -95.0
    avg_power_dbm: float = -95.0
    channel_busy_fraction: float = 0.0

    def to_dict(self) -> dict:
        return {
            "channel": self.channel,
            "center_freq_mhz": self.center_freq_mhz,
            "bandwidth_mhz": self.bandwidth_mhz,
            "noise_floor_dbm": round(self.noise_floor_dbm, 2),
            "peak_power_dbm": round(self.peak_power_dbm, 2),
            "avg_power_dbm": round(self.avg_power_dbm, 2),
            "channel_busy_fraction": round(self.channel_busy_fraction, 4),
            "num_bins": len(self.bins),
        }


@dataclass
class DetectedInterferer:
    """A classified interference source detected by the sensing radio."""

    classification: str
    center_freq_mhz: float
    bandwidth_mhz: float
    power_dbm: float
    duty_cycle: float
    confidence: float

    def to_dict(self) -> dict:
        return {
            "classification": self.classification,
            "center_freq_mhz": round(self.center_freq_mhz, 1),
            "bandwidth_mhz": round(self.bandwidth_mhz, 1),
            "power_dbm": round(self.power_dbm, 2),
            "duty_cycle": round(self.duty_cycle, 4),
            "confidence": round(self.confidence, 3),
        }


@dataclass
class SensingRadioReport:
    """Complete output from a sensing radio measurement cycle."""

    spectrum: SpectrumSnapshot
    detected_interferers: List[DetectedInterferer] = field(default_factory=list)
    channel_quality_score: float = 100.0
    dwell_ms: float = 50.0

    def to_dict(self) -> dict:
        return {
            "spectrum": self.spectrum.to_dict(),
            "detected_interferers": [d.to_dict() for d in self.detected_interferers],
            "channel_quality_score": round(self.channel_quality_score, 1),
            "dwell_ms": round(self.dwell_ms, 1),
        }


class SensingRadio:
    """Models an additional/sensing radio performing independent spectrum analysis."""

    WIFI_SIGNAL_BW_MHZ = 18.0
    BT_SIGNAL_BW_MHZ = 2.0
    MICROWAVE_BW_MIN_MHZ = 10.0
    DETECTION_THRESHOLD_DB = 6.0

    def __init__(self, noise_figure_db: float = 5.0):
        self.noise_figure_db = noise_figure_db

    def compute_thermal_floor(self, bandwidth_hz: float) -> float:
        """Computes the thermal noise floor for the sensing radio."""
        if bandwidth_hz <= 0:
            return -150.0
        return THERMAL_NOISE_DENSITY_DBM_HZ + 10.0 * math.log10(bandwidth_hz) + self.noise_figure_db

    @staticmethod
    def _shape_gain_db(
        src_type: InterferenceType,
        bin_freq_mhz: float,
        src_center_mhz: float,
        src_bw_mhz: float,
        chan_center_mhz: float,
        chan_bw_mhz: float,
        sim_time_s: float,
        fhss_offsets_mhz: Optional[List[float]] = None,
        edge_side: int = 1,
        rng: Optional[random.Random] = None,
    ) -> Optional[float]:
        """Return relative spectral shaping in dB (None if outside emitter mask)."""
        r = rng or random
        half_bw = max(0.5, src_bw_mhz / 2.0)

        if src_type == InterferenceType.NEIGHBOR_AP:
            # Flat OFDM plateau with raised-cosine skirts across ~20 MHz
            delta = abs(bin_freq_mhz - src_center_mhz)
            if delta > half_bw * 1.15:
                return None
            if delta <= half_bw * 0.85:
                return r.gauss(0.0, 0.7)
            frac = (delta - half_bw * 0.85) / (half_bw * 0.30)
            return -14.0 * frac + r.gauss(0.0, 0.5)

        if src_type == InterferenceType.MICROWAVE:
            # Sweeping magnetron broadband lobe with high crest factor
            sweep_shift = math.sin(sim_time_s * 1.7) * (chan_bw_mhz * 0.12)
            lobe_center = src_center_mhz + sweep_shift
            sigma = max(1.8, half_bw * 0.42)
            delta = bin_freq_mhz - lobe_center
            if abs(delta) > half_bw * 1.25:
                return None
            gauss_env = -0.5 * (delta / sigma) ** 2 * 4.3429  # natural exp -> dB
            magnetron_ripple = 5.5 * math.cos(delta * 1.9 + sim_time_s * 3.1)
            return gauss_env + magnetron_ripple + r.gauss(0.0, 1.2)

        if src_type == InterferenceType.BLUETOOTH:
            # Multiple narrowband FHSS hops (1.0 MHz each) across the sweep window
            offsets = fhss_offsets_mhz or [-5.0, 1.0, 6.0]
            best: Optional[float] = None
            for off in offsets:
                hop_center = chan_center_mhz + off
                delta = abs(bin_freq_mhz - hop_center)
                if delta <= 0.75:
                    g = -6.0 * (delta / 0.75) ** 2 + r.gauss(0.0, 0.8)
                    if best is None or g > best:
                        best = g
            return best

        if src_type == InterferenceType.ZIGBEE:
            # Single narrowband DSSS bell lobe (~2.5-3.5 MHz)
            delta = abs(bin_freq_mhz - src_center_mhz)
            if delta > half_bw * 1.2:
                return None
            sigma = max(0.7, half_bw * 0.45)
            return -0.5 * (delta / sigma) ** 2 * 4.3429 + r.gauss(0.0, 0.5)

        if src_type == InterferenceType.ADJACENT_CHANNEL:
            # Asymmetric skirt leaking from an adjacent channel edge
            if edge_side >= 0:
                edge_freq = chan_center_mhz + chan_bw_mhz / 2.0
                dist_from_edge = edge_freq - bin_freq_mhz
            else:
                edge_freq = chan_center_mhz - chan_bw_mhz / 2.0
                dist_from_edge = bin_freq_mhz - edge_freq
            if dist_from_edge < 0.0 or dist_from_edge > src_bw_mhz * 1.4:
                return None
            return -2.2 * dist_from_edge + r.gauss(0.0, 0.6)

        # Generic rectangular mask fallback
        if abs(bin_freq_mhz - src_center_mhz) <= half_bw:
            return r.gauss(0.0, 0.8)
        return None

    def perform_fft_sweep(
        self,
        channel: int,
        bandwidth_mhz: int,
        environment: WirelessEnvironment,
        ap_location: Point,
        sim_time_s: float = 0.0,
        seed: Optional[int] = None,
    ) -> SpectrumSnapshot:
        """Perform an FFT sweep across the specified channel bandwidth."""
        rng = random.Random(seed) if seed is not None else random
        if bandwidth_mhz not in BANDWIDTH_PARAMS:
            bandwidth_mhz = 20

        alloc = BANDWIDTH_PARAMS[bandwidth_mhz]
        num_bins = alloc.fft_size
        center_freq_mhz = channel_to_freq_mhz(channel)
        sc_spacing_mhz = SUBCARRIER_SPACING_KHZ / 1000.0
        bin_bw_hz = sc_spacing_mhz * 1e6
        bin_noise_floor_dbm = self.compute_thermal_floor(bin_bw_hz)

        # Precompute burst-level activation & hop positions ONCE per sweep (not per bin!)
        active_sources = environment.active_interference_sources(sim_time_s)
        prepared = []
        for src in active_sources:
            is_burst_on = (src.duty_cycle >= 0.999) or (rng.random() < max(src.duty_cycle, 0.35))
            if not is_burst_on:
                continue
            dist = max(0.5, ap_location.distance_to(src.location))
            pl_db = 40.0 + 30.0 * math.log10(max(1.0, dist))
            rx_power_dbm = src.tx_power_dbm - pl_db

            fhss_offsets = None
            edge_side = 1
            if src.interference_type == InterferenceType.BLUETOOTH:
                n_hops = rng.randint(2, 4)
                half_span = max(2.0, bandwidth_mhz * 0.42)
                fhss_offsets = sorted(
                    rng.sample([round(-half_span + k * 2.0, 2) for k in range(int(half_span) + 1)], k=min(n_hops, int(half_span) + 1))
                )
            elif src.interference_type == InterferenceType.ADJACENT_CHANNEL:
                edge_side = 1 if src.frequency_mhz >= center_freq_mhz else -1

            prepared.append((src, rx_power_dbm, fhss_offsets, edge_side))

        bins: List[FFTBin] = []
        total_power_mw = 0.0
        peak_power_dbm = -150.0
        busy_bins = 0
        start_freq = center_freq_mhz - (bandwidth_mhz / 2.0)

        for i in range(num_bins):
            bin_freq_mhz = start_freq + (i * sc_spacing_mhz)
            bin_power_mw = dbm_to_mw(bin_noise_floor_dbm + rng.gauss(0.0, 0.5))

            for src, rx_power_dbm, fhss_offsets, edge_side in prepared:
                gain_db = self._shape_gain_db(
                    src_type=src.interference_type,
                    bin_freq_mhz=bin_freq_mhz,
                    src_center_mhz=src.frequency_mhz,
                    src_bw_mhz=src.bandwidth_mhz,
                    chan_center_mhz=center_freq_mhz,
                    chan_bw_mhz=float(bandwidth_mhz),
                    sim_time_s=sim_time_s,
                    fhss_offsets_mhz=fhss_offsets,
                    edge_side=edge_side,
                    rng=rng,
                )
                if gain_db is not None:
                    bin_power_mw += dbm_to_mw(rx_power_dbm + gain_db)

            bin_power_dbm = mw_to_dbm(bin_power_mw)
            bins.append(FFTBin(freq_mhz=round(bin_freq_mhz, 3), power_dbm=round(bin_power_dbm, 2)))
            total_power_mw += bin_power_mw
            peak_power_dbm = max(peak_power_dbm, bin_power_dbm)
            if bin_power_dbm > bin_noise_floor_dbm + self.DETECTION_THRESHOLD_DB:
                busy_bins += 1

        avg_power_dbm = mw_to_dbm(total_power_mw / max(1, num_bins))
        channel_busy_fraction = busy_bins / max(1, num_bins)

        return SpectrumSnapshot(
            channel=channel,
            center_freq_mhz=center_freq_mhz,
            bandwidth_mhz=bandwidth_mhz,
            bins=bins,
            noise_floor_dbm=round(bin_noise_floor_dbm, 2),
            peak_power_dbm=round(peak_power_dbm, 2),
            avg_power_dbm=round(avg_power_dbm, 2),
            channel_busy_fraction=round(channel_busy_fraction, 4),
        )

    def classify_interferers(self, snapshot: SpectrumSnapshot) -> List[DetectedInterferer]:
        """Classify elevated energy regions into interferer types (rule-based fallback)."""
        if not snapshot.bins:
            return []

        threshold = snapshot.noise_floor_dbm + self.DETECTION_THRESHOLD_DB
        regions: List[List[FFTBin]] = []
        current_region: List[FFTBin] = []
        for fft_bin in snapshot.bins:
            if fft_bin.power_dbm > threshold:
                current_region.append(fft_bin)
            elif current_region:
                regions.append(current_region)
                current_region = []
        if current_region:
            regions.append(current_region)

        detected: List[DetectedInterferer] = []
        sc_spacing_mhz = SUBCARRIER_SPACING_KHZ / 1000.0
        for region in regions:
            region_bw_mhz = len(region) * sc_spacing_mhz
            center = (region[0].freq_mhz + region[-1].freq_mhz) / 2.0
            peak = max(b.power_dbm for b in region)
            active_bins = sum(1 for b in region if b.power_dbm > threshold)
            duty_cycle = active_bins / max(1, len(region))

            if region_bw_mhz >= self.WIFI_SIGNAL_BW_MHZ:
                classification = "wifi"
                confidence = min(1.0, region_bw_mhz / 20.0) * 0.85
            elif region_bw_mhz <= self.BT_SIGNAL_BW_MHZ + 0.5:
                classification = "bluetooth"
                confidence = 0.78
            elif region_bw_mhz >= self.MICROWAVE_BW_MIN_MHZ:
                classification = "microwave"
                confidence = 0.82
            else:
                classification = "unknown"
                confidence = 0.55

            detected.append(
                DetectedInterferer(
                    classification=classification,
                    center_freq_mhz=center,
                    bandwidth_mhz=region_bw_mhz,
                    power_dbm=peak,
                    duty_cycle=duty_cycle,
                    confidence=confidence,
                )
            )
        return detected

    def compute_channel_quality(
        self, snapshot: SpectrumSnapshot, interferers: List[DetectedInterferer]
    ) -> float:
        """Compute a 0-100 channel quality score (higher is cleaner)."""
        score = 100.0
        score -= snapshot.channel_busy_fraction * 40.0
        for intf in interferers:
            excess_db = max(0.0, intf.power_dbm - snapshot.noise_floor_dbm)
            score -= min(20.0, excess_db * intf.duty_cycle * 0.5)
        peak_excess = max(0.0, snapshot.peak_power_dbm - snapshot.noise_floor_dbm - 10.0)
        score -= min(10.0, peak_excess * 0.5)
        return max(0.0, min(100.0, score))

    def scan(
        self,
        channel: int,
        bandwidth_mhz: int,
        environment: WirelessEnvironment,
        ap_location: Point,
        sim_time_s: float = 0.0,
        dwell_ms: float = 50.0,
    ) -> SensingRadioReport:
        """Perform a complete sensing radio measurement cycle."""
        spectrum = self.perform_fft_sweep(
            channel, bandwidth_mhz, environment, ap_location, sim_time_s
        )
        interferers = self.classify_interferers(spectrum)
        quality = self.compute_channel_quality(spectrum, interferers)
        logger.debug(
            "Sensing scan ch=%d bw=%dMHz dwell=%.0fms: busy=%.1f%%, interferers=%d, quality=%.1f",
            channel, bandwidth_mhz, dwell_ms,
            spectrum.channel_busy_fraction * 100.0, len(interferers), quality,
        )
        return SensingRadioReport(
            spectrum=spectrum,
            detected_interferers=interferers,
            channel_quality_score=quality,
            dwell_ms=dwell_ms,
        )
