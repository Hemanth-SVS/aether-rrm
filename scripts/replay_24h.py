#!/usr/bin/env python3
"""Run offline replay and write KPI report artifact."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.analytics.replay_harness import run_replay, save_report


def main():
    parser = argparse.ArgumentParser(description="RRM-Plus offline replay harness")
    parser.add_argument("--hours", type=float, default=24.0, help="Replay duration in hours")
    parser.add_argument("--steps", type=int, default=None, help="Override: total steps (instead of hours)")
    parser.add_argument("--aps", type=int, default=3, help="Number of APs")
    parser.add_argument("--policy", action="store_true", help="Apply RRM policy in replay loop")
    parser.add_argument("--output", type=str, default=None, help="Output directory for JSON report")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    hours = args.hours
    if args.steps:
        hours = (args.steps * 60) / 3600.0

    print(f"Running {hours}h replay with {args.aps} APs (policy={args.policy})...")
    report = run_replay(hours=hours, num_aps=args.aps, apply_policy=args.policy, seed=args.seed)
    path = save_report(report, args.output)
    print(f"Report saved: {path}")
    print(f"Baseline QoE: {report.baseline['avg_qoe']:.2f}")
    print(f"With policy QoE: {report.with_policy['avg_qoe']:.2f}")
    print(f"SLO attainment: {report.slo_attainment}")


if __name__ == "__main__":
    main()
