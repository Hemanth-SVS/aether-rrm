import { useState } from "react";
import { ListTree } from "lucide-react";
import { api, type Model, type Prediction } from "../services/api";
import {
  Classification,
  Section,
  Notice,
  Table,
  time,
  fmt,
  pct,
  useWorkspace,
} from "../shared";
import { useRead, useAction } from "../hooks";
type Sweep = Model["FFTRequest"] & { start_mhz: number; end_mhz: number };
type Snapshot = {
  classifier_sweep?: Sweep;
  ml_classification?: Prediction;
  spectrum?: {
    peak_power_dbm: number;
    noise_floor_dbm: number;
    avg_power_dbm: number;
  };
};
function parse(raw: unknown): Snapshot {
  try {
    return (typeof raw === "string" ? JSON.parse(raw) : raw) ?? {};
  } catch {
    return {};
  }
}
function SpectrumSnapshotPanel({
  snapshot,
  at,
}: {
  snapshot: Snapshot;
  at: string;
}) {
  const {
    classifier_sweep: s,
    ml_classification: ml,
    spectrum: summary,
  } = snapshot;
  const [cursor, point] = useState<number>(),
    [prediction, set] = useState<{ result: Prediction; at: string }>();
  const { run, error, busy } = useAction();
  if (!s)
    return (
      <Section title="Spectrum summary">
        <p>FFT bins unavailable for this sample.</p>
        {summary && (
          <dl>
            {Object.entries(summary)
              .filter(([k]) => k.includes("dbm"))
              .map(([k, v]) => (
                <div key={k}>
                  <dt>{k.replaceAll("_", " ")}</dt>
                  <dd>{v} dBm</dd>
                </div>
              ))}
          </dl>
        )}
        <Classification data={ml} />
      </Section>
    );
  const low = Math.floor(Math.min(...s.bins) / 10) * 10,
    high = Math.max(low + 30, Math.ceil(Math.max(...s.bins) / 10) * 10);
  const x = (i: number) => (i * 1000) / (s.bins.length - 1),
    y = (v: number) => 180 - ((v - low) * 180) / (high - low);
  const path = s.bins.map((v, i) => x(i) + "," + y(v)).join(" ");
  const frequency = (i: number) =>
    s.start_mhz + ((s.end_mhz - s.start_mhz) * i) / (s.bins.length - 1);
  const index = cursor ?? s.bins.indexOf(Math.max(...s.bins));
  return (
    <Section
      title="Spectrum snapshot"
      aside={
        <code>
          {s.bins.length} bins · Ch {s.channel} · {s.bandwidth_mhz} MHz
        </code>
      }
    >
      <div className="line">
        <span>{cursor == null ? "Peak" : "Cursor"}</span>
        <code>
          {fmt(s.bins[index])} dBm at {fmt(frequency(index), 2)} MHz
        </code>
      </div>
      <div className="spectrum">
        <div className="axis">
          {[0, 1, 2, 3].map((i) => (
            <span key={i}>{fmt(high - ((high - low) * i) / 3, 0)}</span>
          ))}
        </div>
        <svg
          role="img"
          aria-label="FFT power in dBm by frequency"
          viewBox="0 0 1000 180"
          preserveAspectRatio="none"
          onPointerLeave={() => point(undefined)}
          onPointerMove={(e) => {
            const b = e.currentTarget.getBoundingClientRect();
            point(
              Math.max(
                0,
                Math.min(
                  s.bins.length - 1,
                  Math.round(
                    ((e.clientX - b.left) / b.width) * (s.bins.length - 1),
                  ),
                ),
              ),
            );
          }}
        >
          {[0, 60, 120, 180].map((v) => (
            <path key={v} d={"M0 " + v + "h1000"} stroke="#d2d6d2" />
          ))}
          <polygon points={"0,180 " + path + " 1000,180"} fill="#e0e7e5" />
          <polyline
            points={path}
            stroke="#36454f"
            strokeWidth="1.5"
            vectorEffect="non-scaling-stroke"
            fill="none"
          />
          <path
            d={"M" + x(index) + " 0v180"}
            stroke="#141413"
            strokeDasharray="4 4"
            vectorEffect="non-scaling-stroke"
          />
        </svg>
        <div className="ticks">
          {[0, 0.25, 0.5, 0.75, 1].map((i) => (
            <span key={i}>
              {fmt(s.start_mhz + (s.end_mhz - s.start_mhz) * i, 1)}
            </span>
          ))}
        </div>
      </div>
      <div className="heading">
        <Classification data={ml} />
        <button
          disabled={busy}
          onClick={() =>
            run(async () =>
              set({
                at,
                result: await api.predict({
                  channel: s.channel,
                  bandwidth_mhz: s.bandwidth_mhz,
                  noise_floor_dbm: s.noise_floor_dbm,
                  bins: s.bins,
                }),
              }),
            )
          }
        >
          Inspect prediction
        </button>
      </div>
      {prediction && (
        <p>
          Inspected at {time(prediction.at)} UTC ·{" "}
          {Object.entries(prediction.result.probabilities)
            .map(([k, v]) => k + " " + pct(v))
            .join(" · ")}
        </p>
      )}
      <Notice error={error} />
    </Section>
  );
}
function Trends() {
  const { rows } = useWorkspace();
  const [cursor, point] = useState<number>();
  const selected = Math.min(cursor ?? rows.length - 1, rows.length - 1);
  return (
    <Section
      title="Signal history"
      aside={
        <code>
          {time(rows[selected]?.timestamp)} UTC · {rows.length} samples
        </code>
      }
    >
      {(
        [
          ["rssi", "RSSI", "dBm"],
          ["noise_floor", "Noise", "dBm"],
          ["snr", "SNR", "dB"],
          ["uplink_per", "PER", "%"],
          ["qoe_score", "QoE", ""],
        ] as const
      ).map(([key, name, unit]) => {
        const values = rows.map((t) => t[key]),
          valid = values.filter((v) => v != null);
        const min = Math.min(...valid),
          range = Math.max(0.001, Math.max(...valid) - min);
        const x = (i: number) => (i * 1000) / Math.max(1, rows.length - 1),
          y = (v: number) => 34 - (30 * (v - min)) / range;
        const v = values[selected];
        return (
          <div className="trend" key={name}>
            <b>{name}</b>
            <svg
              aria-label={name + " history"}
              viewBox="0 0 1000 38"
              preserveAspectRatio="none"
              onPointerMove={(e) => {
                const b = e.currentTarget.getBoundingClientRect();
                point(
                  Math.round(
                    ((e.clientX - b.left) / b.width) * (rows.length - 1),
                  ),
                );
              }}
              onPointerLeave={() => point(undefined)}
            >
              <path d="M0 19h1000" stroke="#e5e5e0" />
              <path
                fill="none"
                stroke="#36454f"
                strokeWidth="1.6"
                vectorEffect="non-scaling-stroke"
                d={values
                  .map((n, i) =>
                    n == null
                      ? ""
                      : (values[i - 1] == null ? "M" : "L") + x(i) + " " + y(n),
                  )
                  .join(" ")}
              />
              {v != null && (
                <path
                  d={"M" + x(selected) + " 0v38"}
                  stroke="#626861"
                  vectorEffect="non-scaling-stroke"
                />
              )}
            </svg>
            <code>{unit === "%" ? pct(v) : fmt(v) + " " + unit}</code>
          </div>
        );
      })}
      <div className="ticks">
        <span>{time(rows[0]?.timestamp)}</span>
        <span>{time(rows.at(-1)?.timestamp)}</span>
      </div>
    </Section>
  );
}
export default function Overview() {
  const { ap, rows, tick, explain, proposals } = useWorkspace();
  const { data, error } = useRead(
    () => Promise.all([api.metrics(ap.ap_id), api.alerts(ap.ap_id)]),
    ap.ap_id,
    tick,
  );
  const t = rows.at(-1);
  if (!t) return <p>Waiting for a radio sample…</p>;
  const values = [
    ["QoE", fmt(t.qoe_score)],
    ["P95 retry", pct(data?.[0].fleet.p95_retry_rate)],
    ["Noise floor", fmt(t.noise_floor) + " dBm"],
    ["Active alerts", ap.active_alert_count],
    ["Sensing airtime", fmt(t.sensing_airtime_percent, 3) + "%"],
  ];
  return (
    <>
      <div className="heading">
        <span>
          {t.scenario_name} · {t.client_count} clients
        </span>
        <button onClick={explain}>
          <ListTree />
          Explain Chain
        </button>
      </div>
      <div className="kpis">
        {values.map(([k, v]) => (
          <div key={k}>
            <small>
              {k}
              {k === "P95 retry" ? " · " + rows.length + " samples" : ""}
            </small>
            <strong>{v}</strong>
          </div>
        ))}
      </div>
      <Notice error={error} />
      <SpectrumSnapshotPanel
        at={t.timestamp}
        snapshot={parse(t.spectrum_snapshot)}
      />
      <Trends />
      <Section
        title="Active alerts"
        aside={<small>Last 30 min · latest five</small>}
      >
        <Table
          headers={["UTC", "Metric", "Reading", "Threshold"]}
          rows={(data?.[1] ?? []).map((a) => [
            time(a.timestamp),
            a.metric,
            fmt(a.value),
            fmt(a.threshold),
          ])}
        />
      </Section>
      <Section title="Recommendations">
        <Table
          headers={["Action", "Reason", "Confidence"]}
          rows={proposals.map((p) => [p.action, p.reason, pct(p.confidence)])}
        />
      </Section>
    </>
  );
}
