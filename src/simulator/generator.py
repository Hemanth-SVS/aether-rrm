"""
Thread-safe Background Digital-Twin Simulator & Multi-Timescale Control Loop.

Upgrades over prototype:
- Single shared ``WirelessEnvironment`` per floor so APs genuinely couple.
- Accurate ``channel_to_freq_mhz`` mapping (never maps 2.4 GHz ch 6 to 5180 MHz!).
- Proper JSON dict storage in ``Telemetry.spectrum_snapshot`` (no double encoding).
- Wired Discounted-UCB1 ``MultiArmedBanditScheduler`` tracking *measured* airtime %.
- Wired persisted ``LightweightInterferenceClassifier`` on live FFT sweeps.
- Real AP state mutation hooks (``get_ap_config`` / ``apply_ap_config``) for
  closed-loop planner commits & rollbacks protected by ``threading.RLock``.
- Automatic post-commit rollback watchdog evaluating QoE degradation.
- SSE pub/sub subscriber queues for live streaming to the React dashboard.
"""

from __future__ import annotations

import datetime
import json
import logging
import math
import os
import queue
import random
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
from sqlalchemy.orm import Session

from src.analytics.audit_chain import GENESIS_HASH, compute_audit_hash
from src.analytics.change_detection import ChangeDetectionEngine
from src.analytics.controller_adapter import APConfigSnapshot, SimulatedControllerAdapter
from src.analytics.interference_classifier import extract_fft_features, get_classifier
from src.analytics.policy_loader import load_guardrail_policy, load_privacy_policy
from src.analytics.sensing_scheduler import MultiArmedBanditScheduler
from src.database.connection import SessionLocal, init_db
from src.database.models import Alert, PlannerAudit, Recommendation, ScenarioEvent, Telemetry
from src.observability import (
    ALERTS_FIRED_TOTAL,
    PLANNER_ROLLBACKS_TOTAL,
    SIMULATOR_LAST_TICK_TS,
    SIMULATOR_TICK_DURATION,
)
from src.realistic_simulator.constants import channel_to_freq_mhz
from src.realistic_simulator.digital_twin import DigitalTwinManager
from src.realistic_simulator.environment import create_office_environment
from src.realistic_simulator.models import APState, ClientState
from src.realistic_simulator.scenario_engine import ScenarioEngine
from src.realistic_simulator.telemetry_simulator import TelemetrySimulator
from src.security import rtt_distance_bin
from src.simulator.recommendation_values import build_recommendation_values
from src.time_utils import utcnow

logger = logging.getLogger("RRM.Simulator")


class BackgroundSimulator:
    """Thread-safe digital-twin worker with multi-timescale loop tracking."""

    def __init__(self):
        self._lock = threading.RLock()
        self.interval = int(os.getenv("SIMULATOR_INTERVAL_SECONDS", 10))
        self.speed_multiplier = max(0.1, float(os.getenv("SIMULATOR_SPEED_MULTIPLIER", 1.0)))
        self.num_aps = max(1, int(os.getenv("NUMBER_OF_APS", 3)))
        self.simulator_mode = os.getenv("SIMULATOR_MODE", "demo").lower()
        self.scenario_duration_seconds = int(os.getenv("SIMULATOR_SCENARIO_DURATION_SECONDS", 30))

        self.sim_tick = 0
        self.last_tick_at: Optional[datetime.datetime] = None
        self.last_fast_loop_at: Optional[datetime.datetime] = None
        self.last_slow_loop_at: Optional[datetime.datetime] = None
        self.last_event_loop_at: Optional[datetime.datetime] = None
        self._retention_tick_counter = 0

        # Shared floor environment so APs experience true co-channel/adjacent coupling
        self.shared_env = create_office_environment(width_m=40.0, height_m=30.0)
        self.change_detector = ChangeDetectionEngine()
        self.digital_twin = DigitalTwinManager()
        self.sensing_scheduler = MultiArmedBanditScheduler()

        # SSE subscriber queues
        self._subscribers: List[queue.Queue] = []
        self._sub_lock = threading.Lock()

        roles = ["default", "voice_wlan", "guest"]
        self.ap_configs = [
            {
                "ap_id": f"AP_00{i + 1}_Floor{1 if i < 2 else 2}",
                "channel": 36 if i < 2 else 6,  # Intentional initial co-channel pair for RRM demo
                "channel_width": 20 if roles[i % len(roles)] == "voice_wlan" else 40,
                "base_clients": 5 + i * 7,
                "ssid_role": roles[i % len(roles)],
                "rf_domain": "floor-1" if i < 2 else "floor-2",
                "x": 10.0 + (i % 2) * 14.0,
                "y": 10.0 + (i // 2) * 12.0,
            }
            for i in range(self.num_aps)
        ]

        self.states: Dict[str, Dict[str, Any]] = {}
        for cfg in self.ap_configs:
            ch = cfg["channel"]
            ap_state = APState(
                ap_id=cfg["ap_id"],
                channel=ch,
                channel_width=cfg["channel_width"],
                base_noise=-95.0,
                x=cfg["x"],
                y=cfg["y"],
                freq_mhz=channel_to_freq_mhz(ch),
                tx_power_dbm=18.0,
                channel_capacity_mbps=300.0,
                ssid_role=cfg["ssid_role"],
                rf_domain=cfg["rf_domain"],
            )
            self.states[cfg["ap_id"]] = {
                "channel": ch,
                "base_clients": cfg["base_clients"],
                "ap_state": ap_state,
                "clients": None,
                "scenario_idx": 0,
                "scenario_start_time": None,
                "current_scenario_name": "Normal Office",
                "manual_override": None,
                "manual_override_until": None,
                "active_scenario_event_id": None,
            }

    # ── SSE pub/sub ──────────────────────────────────────────────────────────
    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=50)
        with self._sub_lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._sub_lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def _publish(self, event_type: str, data: Dict[str, Any]) -> None:
        msg = {"event": event_type, "data": data}
        with self._sub_lock:
            dead = []
            for q in self._subscribers:
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self._subscribers.remove(q)

    # ── Thread-safe controller hooks ─────────────────────────────────────────
    def get_ap_ids(self) -> List[str]:
        with self._lock:
            return list(self.states.keys())

    def get_ap_positions(self) -> Dict[str, Tuple[float, float]]:
        with self._lock:
            return {
                ap_id: (st["ap_state"].x, st["ap_state"].y)
                for ap_id, st in self.states.items()
            }

    def get_ap_config(self, ap_id: str) -> Optional[APConfigSnapshot]:
        with self._lock:
            st = self.states.get(ap_id)
            if not st:
                return None
            ap: APState = st["ap_state"]
            return APConfigSnapshot(
                ap_id=ap.ap_id,
                channel=ap.channel,
                freq_mhz=ap.freq_mhz,
                channel_width=ap.channel_width,
                tx_power_dbm=ap.tx_power_dbm,
                obss_pd_dbm=ap.obss_pd_dbm,
            )

    def get_ap_role_and_domain(self, ap_id: str) -> Tuple[str, str]:
        with self._lock:
            st = self.states.get(ap_id)
            if not st:
                return "default", "floor-1"
            ap: APState = st["ap_state"]
            return ap.ssid_role, ap.rf_domain

    def apply_ap_config(
        self,
        ap_id: str,
        *,
        channel: Optional[int] = None,
        freq_mhz: Optional[float] = None,
        channel_width: Optional[int] = None,
        tx_power_dbm: Optional[float] = None,
        obss_pd_dbm: Optional[float] = None,
    ) -> tuple[Optional[APConfigSnapshot], Optional[APConfigSnapshot]]:
        with self._lock:
            st = self.states.get(ap_id)
            if not st:
                return None, None
            ap: APState = st["ap_state"]
            prev = APConfigSnapshot(
                ap_id=ap.ap_id,
                channel=ap.channel,
                freq_mhz=ap.freq_mhz,
                channel_width=ap.channel_width,
                tx_power_dbm=ap.tx_power_dbm,
                obss_pd_dbm=ap.obss_pd_dbm,
            )
            if channel is not None:
                ap.channel = int(channel)
                st["channel"] = int(channel)
                ap.freq_mhz = float(freq_mhz if freq_mhz is not None else channel_to_freq_mhz(int(channel)))
            elif freq_mhz is not None:
                ap.freq_mhz = float(freq_mhz)
            if channel_width is not None:
                ap.channel_width = int(channel_width)
            if tx_power_dbm is not None:
                ap.tx_power_dbm = float(tx_power_dbm)
            if obss_pd_dbm is not None:
                ap.obss_pd_dbm = float(obss_pd_dbm)
            new_snap = APConfigSnapshot(
                ap_id=ap.ap_id,
                channel=ap.channel,
                freq_mhz=ap.freq_mhz,
                channel_width=ap.channel_width,
                tx_power_dbm=ap.tx_power_dbm,
                obss_pd_dbm=ap.obss_pd_dbm,
            )
            return prev, new_snap

    def force_scenario(self, ap_id: str, scenario_name: str, duration_seconds: int = 120) -> None:
        """Validate and schedule a scenario override on an AP (thread-safe)."""
        if scenario_name not in ScenarioEngine.SCENARIO_NAMES:
            raise ValueError(
                f"Unknown scenario '{scenario_name}'. Allowed: {ScenarioEngine.SCENARIO_NAMES}"
            )
        with self._lock:
            if ap_id not in self.states:
                raise KeyError(f"Unknown AP '{ap_id}'. Known APs: {list(self.states.keys())}")
            self.states[ap_id]["manual_override"] = scenario_name
            self.states[ap_id]["manual_override_until"] = utcnow() + datetime.timedelta(
                seconds=max(10, int(duration_seconds))
            )
            self.last_event_loop_at = utcnow()

    def loop_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "sim_tick": self.sim_tick,
                "last_tick_at": self.last_tick_at.isoformat() if self.last_tick_at else None,
                "fast_loop_last_run": self.last_fast_loop_at.isoformat() if self.last_fast_loop_at else None,
                "slow_loop_last_run": self.last_slow_loop_at.isoformat() if self.last_slow_loop_at else None,
                "event_loop_last_run": self.last_event_loop_at.isoformat() if self.last_event_loop_at else None,
                "measured_sensing_airtime_percent": self.sensing_scheduler.sensing_airtime_budget_percent(),
                "aps": [
                    {
                        "ap_id": ap_id,
                        "channel": st["ap_state"].channel,
                        "channel_width": st["ap_state"].channel_width,
                        "tx_power_dbm": st["ap_state"].tx_power_dbm,
                        "obss_pd_dbm": st["ap_state"].obss_pd_dbm,
                        "ssid_role": st["ap_state"].ssid_role,
                        "rf_domain": st["ap_state"].rf_domain,
                        "scenario": st["current_scenario_name"],
                    }
                    for ap_id, st in self.states.items()
                ],
            }

    # ── Execution loop ───────────────────────────────────────────────────────
    @property
    def control_lock(self):
        return self._lock

    def step(self) -> None:
        t0 = time.perf_counter()
        db: Session = SessionLocal()
        try:
            with self._lock:
                self.sim_tick += 1
                now = utcnow()
                self._execute_simulation_step(db, now)
                self._run_auto_rollback_watchdog(db, now)
                self.last_tick_at = now
                self.last_fast_loop_at = now
            self._retention_tick_counter += 1
            if self._retention_tick_counter % 60 == 0:
                self._purge_expired_telemetry(db)
            SIMULATOR_LAST_TICK_TS.set(time.time())
        except Exception:
            logger.exception("Error executing real-time simulation step")
            db.rollback()
        finally:
            db.close()
            SIMULATOR_TICK_DURATION.observe(time.perf_counter() - t0)

    def run_loop(self, stop_event: Optional[threading.Event] = None) -> None:
        init_db()
        adjusted_interval = self.interval / self.speed_multiplier
        logger.info(
            "Starting simulation loop (interval=%.1fs, mode=%s, aps=%d)",
            adjusted_interval,
            self.simulator_mode,
            self.num_aps,
        )
        while True:
            if stop_event and stop_event.is_set():
                logger.info("Stopping background simulation loop.")
                break
            start = time.time()
            self.step()
            sleep_for = max(0.2, adjusted_interval - (time.time() - start))
            if stop_event:
                stop_event.wait(timeout=sleep_for)
            else:
                time.sleep(sleep_for)

    def _run_auto_rollback_watchdog(self, db: Session, now: datetime.datetime) -> None:
        """Automatically revert committed changes whose post-commit QoE degraded past policy."""
        gp = load_guardrail_policy()
        obs_cutoff = now - datetime.timedelta(minutes=gp.rollback.observation_window_minutes)
        candidates = (
            db.query(PlannerAudit)
            .filter(
                PlannerAudit.status == "committed",
                PlannerAudit.rolled_back_by_token.is_(None),
                PlannerAudit.timestamp >= obs_cutoff,
            )
            .all()
        )
        degrade_pct = gp.rollback.auto_revert_on_kpi_degrade_percent

        for audit in candidates:
            if not audit.prev_snapshot:
                continue
            pre_row = (
                db.query(Telemetry)
                .filter(Telemetry.ap_id == audit.ap_id, Telemetry.timestamp <= audit.timestamp)
                .order_by(Telemetry.timestamp.desc())
                .first()
            )
            post_rows = (
                db.query(Telemetry)
                .filter(Telemetry.ap_id == audit.ap_id, Telemetry.timestamp > audit.timestamp)
                .order_by(Telemetry.timestamp.desc())
                .limit(3)
                .all()
            )
            if not pre_row or len(post_rows) < 3 or not pre_row.qoe_score:
                continue
            post_avg_qoe = sum(r.qoe_score or 0.0 for r in post_rows) / len(post_rows)
            if post_avg_qoe < pre_row.qoe_score * (1.0 - degrade_pct / 100.0):
                prev = audit.prev_snapshot
                adapter = SimulatedControllerAdapter(self)
                current = adapter.get_config(audit.ap_id)
                if audit.new_snapshot and (not current or current.to_dict() != audit.new_snapshot):
                    continue
                if not adapter.restore_config(audit.ap_id, APConfigSnapshot(**prev)):
                    continue
                last_audit = db.query(PlannerAudit).order_by(PlannerAudit.id.desc()).first()
                prev_hash = last_audit.entry_hash if last_audit and last_audit.entry_hash else GENESIS_HASH
                rb_token = f"rb-auto-{audit.id}-{int(now.timestamp())}"
                ts = utcnow()
                reason = (
                    f"Auto-rollback watchdog: QoE degraded {pre_row.qoe_score:.1f} -> "
                    f"{post_avg_qoe:.1f} (>{degrade_pct:.0f}% threshold)"
                )
                entry_hash = compute_audit_hash(
                    prev_hash=prev_hash,
                    ap_id=audit.ap_id,
                    action=f"AUTO_ROLLBACK_{audit.action}",
                    current_value=audit.recommended_value,
                    recommended_value=audit.current_value,
                    status="rolled_back",
                    rollback_token=rb_token,
                    operator="auto-watchdog",
                    reason=reason,
                    timestamp_iso=ts.isoformat(),
                )
                rb_entry = PlannerAudit(
                    timestamp=ts,
                    ap_id=audit.ap_id,
                    rf_domain=audit.rf_domain,
                    action=f"AUTO_ROLLBACK_{audit.action}",
                    current_value=audit.recommended_value,
                    recommended_value=audit.current_value,
                    status="rolled_back",
                    rollback_token=rb_token,
                    operator="auto-watchdog",
                    reason=reason,
                    guardrails=audit.guardrails,
                    prev_snapshot=audit.new_snapshot,
                    new_snapshot=audit.prev_snapshot,
                    prev_hash=prev_hash,
                    entry_hash=entry_hash,
                )
                audit.rolled_back_by_token = rb_token
                db.add(rb_entry)
                try:
                    db.commit()
                except Exception:
                    if current:
                        adapter.restore_config(current.ap_id, current)
                    raise
                PLANNER_ROLLBACKS_TOTAL.labels(source="auto_watchdog").inc()
                self._publish("rollback", {"ap_id": audit.ap_id, "reason": reason, "token": rb_token})

    def _purge_expired_telemetry(self, db: Session) -> None:
        """Apply data retention cutoff defined in privacy_retention.yaml."""
        try:
            priv = load_privacy_policy()
            cutoff = utcnow() - datetime.timedelta(days=priv.retention_days)
            deleted = db.query(Telemetry).filter(Telemetry.timestamp < cutoff).delete()
            if deleted:
                db.commit()
                logger.info("Retention purge removed %d telemetry rows older than %d days", deleted, priv.retention_days)
        except Exception:
            db.rollback()
            logger.exception("Retention purge failed")

    def _execute_simulation_step(self, db: Session, timestamp: datetime.datetime) -> None:
        all_ap_states = [st["ap_state"] for st in self.states.values()]
        classifier = get_classifier()
        period_ms = (self.interval / self.speed_multiplier) * 1000.0

        for ap_id, state in self.states.items():
            ap_state: APState = state["ap_state"]
            if state["scenario_start_time"] is None:
                state["scenario_start_time"] = timestamp

            elapsed_seconds = (timestamp - state["scenario_start_time"]).total_seconds()
            transitioned = False

            if state["manual_override"]:
                override_until = state.get("manual_override_until")
                if override_until and timestamp >= override_until:
                    state["manual_override"] = None
                    state["manual_override_until"] = None
                    state["scenario_start_time"] = timestamp
                elif state["current_scenario_name"] != state["manual_override"]:
                    state["current_scenario_name"] = state["manual_override"]
                    state["scenario_start_time"] = timestamp
                    transitioned = True
            elif elapsed_seconds >= self.scenario_duration_seconds:
                if self.simulator_mode == "demo":
                    state["scenario_idx"] = (state["scenario_idx"] + 1) % len(ScenarioEngine.SCENARIO_NAMES)
                    state["current_scenario_name"] = ScenarioEngine.SCENARIO_NAMES[state["scenario_idx"]]
                elif self.simulator_mode == "auto":
                    state["current_scenario_name"] = random.choice(ScenarioEngine.SCENARIO_NAMES)
                state["scenario_start_time"] = timestamp
                transitioned = True

            scenario = ScenarioEngine.get_scenario(state["current_scenario_name"])

            target_clients = state["base_clients"]
            if scenario.client_count_override:
                target_clients = random.randint(
                    scenario.client_count_override[0], scenario.client_count_override[1]
                )

            if state["clients"] is None or transitioned:
                state["clients"] = []
                for i in range(target_clients):
                    if scenario.client_distance_override:
                        distance = scenario.client_distance_override * random.uniform(0.85, 1.15)
                    else:
                        distance = random.uniform(2.0, 15.0)
                    angle = random.uniform(0.0, 2.0 * math.pi)
                    dx = distance * math.cos(angle)
                    dy = distance * math.sin(angle)
                    wall_count = (
                        random.randint(2, 4)
                        if scenario.name == "Weak Signal Corner"
                        else (0 if distance < 5.0 else (random.randint(0, 1) if distance < 10.0 else random.randint(1, 2)))
                    )
                    state["clients"].append(
                        ClientState(
                            client_id=f"{ap_id}_C{i}",
                            x=max(0.5, min(39.5, ap_state.x + dx)),
                            y=max(0.5, min(29.5, ap_state.y + dy)),
                            demand_mbps=random.uniform(2.0, 15.0),
                            wall_count=wall_count,
                        )
                    )

            self.digital_twin.sync_ap(ap_state)
            self.digital_twin.sync_clients(ap_id, state["clients"])

            sim = TelemetrySimulator(ap_state, environment=self.shared_env, peer_aps=all_ap_states)
            record = sim.generate_telemetry(state["clients"], scenario=scenario)

            # Enrich sensing report with ML classification & measured D-UCB airtime
            sensing_dict = record.sensing_report
            dwell_ms = self.sensing_scheduler.peek_next(period_ms=period_ms).dwell_ms
            if isinstance(sensing_dict, dict):
                spec_info = sensing_dict.get("spectrum") or {}
                busy = float(spec_info.get("channel_busy_fraction", 0.0))
                interferers = sensing_dict.get("detected_interferers") or []
                self.sensing_scheduler.observe(
                    ap_state.channel,
                    busy,
                    len(interferers),
                    dwell_ms=dwell_ms,
                    period_ms=period_ms,
                )
                # Run multi-label TinyML-scale classifier on every live sweep (including clean!)
                live_snap = sim.sensing_radio.perform_fft_sweep(
                    ap_state.channel, ap_state.channel_width, sim.env, sim.ap_loc
                )
                ml_res = classifier.predict_detailed(extract_fft_features(live_snap))
                # Preserve the exact classifier input separately from the sensing summary.
                sensing_dict["classifier_sweep"] = {
                    **live_snap.to_dict(),
                    "noise_floor_dbm": live_snap.noise_floor_dbm,
                    "bins": [b.power_dbm for b in live_snap.bins],
                    "start_mhz": live_snap.bins[0].freq_mhz,
                    "end_mhz": live_snap.bins[-1].freq_mhz,
                }
                sensing_dict["ml_classification"] = ml_res.to_dict()
                sensing_dict["dwell_ms"] = dwell_ms
            measured_airtime_pct = self.sensing_scheduler.sensing_airtime_budget_percent()

            topology_json = json.dumps(
                [{"id": c.client_id, "x": round(c.x, 2), "y": round(c.y, 2)} for c in state["clients"]]
            )
            if transitioned or state["active_scenario_event_id"] is None:
                if state["active_scenario_event_id"] is not None:
                    old_event = db.query(ScenarioEvent).filter(
                        ScenarioEvent.id == state["active_scenario_event_id"]
                    ).first()
                    if old_event:
                        old_event.end_time = timestamp
                new_event = ScenarioEvent(
                    ap_id=ap_id,
                    start_time=timestamp,
                    scenario_name=scenario.name,
                    root_cause=scenario.interference_type,
                    client_topology_snapshot=topology_json,
                )
                db.add(new_event)
                db.flush()
                state["active_scenario_event_id"] = new_event.id

            distances = [
                math.hypot(c.x - ap_state.x, c.y - ap_state.y) for c in state["clients"]
            ]
            max_dist = max(distances) if distances else 0.0
            min_dist = min(distances) if distances else 0.0
            uplink_per = min(1.0, round(record.retry_rate * 1.25, 4))

            telemetry_row = Telemetry(
                timestamp=timestamp,
                ap_id=ap_id,
                channel=ap_state.channel,
                rssi=round(record.rssi, 2),
                snr=round(record.snr, 2),
                noise_floor=round(record.noise_floor, 2),
                airtime_utilization=round(record.airtime_utilization / 100.0, 4),
                retry_rate=round(record.retry_rate, 4),
                client_count=record.client_count,
                qoe_score=record.qoe_score,
                qoe_category=record.qoe_category,
                interference_type=record.interference_type,
                distance=round(record.distance, 2),
                max_distance=round(max_dist, 2),
                closest_client=round(min_dist, 2),
                furthest_client=round(max_dist, 2),
                freq_mhz=record.freq_mhz,
                tx_power=ap_state.tx_power_dbm,
                wall_count=record.wall_count,
                wall_loss=round(record.wall_loss, 2),
                scenario_name=scenario.name,
                path_loss_db=record.path_loss_db,
                estimated_rx_power_dbm=record.estimated_rx_power_dbm,
                sinr_db=record.sinr_db,
                mcs_index=record.mcs_index,
                phy_rate_mbps=record.phy_rate_mbps,
                latency_ms=record.latency_ms,
                throughput_mbps=record.throughput_mbps,
                spectrum_snapshot=sensing_dict,  # Native JSON dict — no double dumps!
                ssid_role=ap_state.ssid_role,
                rf_domain=ap_state.rf_domain,
                channel_width=ap_state.channel_width,
                obss_pd_dbm=ap_state.obss_pd_dbm,
                uplink_per=uplink_per,
                rtt_bin_m=rtt_distance_bin(record.distance),
                sensing_airtime_percent=measured_airtime_pct,
            )
            db.add(telemetry_row)
            db.flush()

            history = (
                db.query(Telemetry)
                .filter(Telemetry.ap_id == ap_id)
                .order_by(Telemetry.timestamp.desc())
                .limit(40)
                .all()
            )
            history.reverse()
            df = pd.DataFrame(
                [
                    {
                        "timestamp": r.timestamp,
                        "ap_id": r.ap_id,
                        "retry_rate": r.retry_rate,
                        "airtime_utilization": r.airtime_utilization,
                        "noise_floor": r.noise_floor,
                    }
                    for r in history
                ]
            )
            new_alerts = self.change_detector.analyze_ap_telemetry(df)
            for alert_data in new_alerts:
                ALERTS_FIRED_TOTAL.labels(alert_type=alert_data["alert_type"]).inc()
                db.add(
                    Alert(
                        timestamp=alert_data["timestamp"],
                        ap_id=alert_data["ap_id"],
                        alert_type=alert_data["alert_type"],
                        metric=alert_data["metric"],
                        value=alert_data["value"],
                        threshold=alert_data["threshold"],
                        description=f"[{scenario.name}] {alert_data['description']}",
                    )
                )

            if record.recommendations:
                top_rec = sorted(record.recommendations, key=lambda x: x["confidence"], reverse=True)[0]
                if state["active_scenario_event_id"]:
                    curr_event = db.query(ScenarioEvent).filter(
                        ScenarioEvent.id == state["active_scenario_event_id"]
                    ).first()
                    if curr_event:
                        curr_event.recommendation_triggered = top_rec["action"]

                for rec_data in record.recommendations:
                    current_value, recommended_value = build_recommendation_values(
                        ap_state,
                        rec_data["action"],
                        rec_data.get("root_cause", scenario.interference_type),
                    )
                    db.add(
                        Recommendation(
                            timestamp=timestamp,
                            ap_id=ap_id,
                            action=rec_data["action"],
                            current_value=current_value,
                            recommended_value=recommended_value,
                            confidence=rec_data["confidence"],
                            root_cause=rec_data.get("root_cause", scenario.interference_type),
                            reason=rec_data["reason"],
                            expected_qoe_gain=rec_data.get("expected_qoe_gain", 0.0),
                            expected_retry_reduction=rec_data.get("expected_retry_reduction", 0.0),
                        )
                    )

            self._publish(
                "telemetry",
                {
                    "ap_id": ap_id,
                    "timestamp": timestamp.isoformat(),
                    "channel": ap_state.channel,
                    "qoe_score": record.qoe_score,
                    "retry_rate": round(record.retry_rate, 4),
                    "interference_type": record.interference_type,
                    "alerts": len(new_alerts),
                },
            )

        db.commit()
