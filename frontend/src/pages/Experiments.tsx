import { useState, useEffect } from "react";
import { parse, stringify } from "yaml";
import { api, type Model } from "../services/api";
import { useRead, useAction } from "../hooks";
import {
  Section,
  Table,
  Status,
  Notice,
  useWorkspace,
  pct,
  fmt,
} from "../shared";
type Report = {
  baseline: Record<string, number>;
  with_policy: Record<string, number>;
  slo_attainment: Record<string, boolean>;
  operations: Record<string, number>;
  steps: number;
};
type Stats = {
  sample_adequate: boolean;
  qoe_diff_ci95?: number[];
  welch_t_test?: { t_stat: number; p_value: number };
};
function Comparison({ report: r }: { report: Report }) {
  const metrics = [
    ["avg_qoe", "QoE"],
    ["p95_retry_rate", "P95 retry", "p95_retries_below_8_percent"],
    ["p95_uplink_per", "P95 PER", "p95_uplink_per_below_12_percent"],
    ["avg_throughput_mbps", "Throughput (Mbps)"],
    ["p95_latency_ms", "P95 latency (ms)"],
    ["edge_client_median_throughput_mbps", "Edge median (Mbps)"],
  ];
  return (
    <>
      <h3>Baseline vs policy</h3>
      <p>
        {r.steps} paired steps · Twin replay · Bars scaled independently per
        metric
      </p>
      <Table
        headers={[
          "Metric",
          "Baseline",
          "Policy",
          "Baseline / policy",
          "Policy SLO",
        ]}
        rows={metrics.map(([k, name, flag]) => {
          const a = r.baseline[k],
            b = r.with_policy[k],
            max = Math.max(a, b, 0.0001);
          const display =
            k.startsWith("p95_") && !k.includes("latency") ? pct : fmt;
          return [
            name,
            display(a),
            display(b),
            <div className="bars">
              <span style={{ width: (a / max) * 100 + "%" }} />
              <span style={{ width: (b / max) * 100 + "%" }} />
            </div>,
            flag && flag in r.slo_attainment ? (
              <Status ok={r.slo_attainment[flag]} />
            ) : (
              "—"
            ),
          ];
        })}
      />
      <div className="line">
        Changes/AP/day {fmt(r.operations.config_churn_per_ap_day, 3)}{" "}
        <Status ok={r.slo_attainment.config_churn_lte_0_2_per_ap_day} /> Sensing{" "}
        {fmt(r.operations.measured_sensing_airtime_percent, 3)}%{" "}
        <Status ok={r.slo_attainment.sensing_airtime_below_2_percent} />
      </div>
    </>
  );
}
function Replay() {
  const { loops, refresh } = useWorkspace();
  const [hours, setHours] = useState(1),
    [id, setId] = useState("");
  const [job, setJob] = useState<Model["JobResponse"]>(),
    [error, fail] = useState("");
  const { busy, run, error: submitError } = useAction();
  useEffect(() => {
    if (!id) return;
    let stop = false,
      timer: number;
    async function check() {
      try {
        const row = await api.job(id);
        if (stop) return;
        setJob(row);
        fail("");
        if (["completed", "failed"].includes(row.status)) {
          refresh();
          return;
        }
      } catch (e) {
        if (stop) return;
        fail(String(e));
      }
      timer = window.setTimeout(check, 1000);
    }
    void check();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [id, refresh]);
  const state = job?.status ?? "queued";
  const report = job?.result?.summary as Report | undefined;
  return (
    <Section
      title="Counterfactual replay"
      aside={<small>Dual digital twin</small>}
    >
      <form
        className="line"
        onSubmit={(e) => {
          e.preventDefault();
          void run(async () => {
            const r = await api.replay(hours);
            setJob(undefined);
            setId(r.job_id ?? "");
          });
        }}
      >
        <label>
          Hours{" "}
          <input
            type="number"
            required
            min=".25"
            step=".25"
            max="168"
            value={hours}
            onChange={(e) => setHours(+e.target.value)}
          />
        </label>
        <button
          disabled={
            busy ||
            loops.role === "viewer" ||
            (!!id && !["completed", "failed"].includes(state))
          }
          className="primary"
        >
          Launch replay
        </button>
      </form>
      <Notice error={submitError || error || job?.error} />
      {id && (
        <div className="line" role="status">
          <code>{id}</code>
          {[
            "queued",
            "running",
            state === "failed" ? "failed" : "completed",
          ].map((step, i) => (
            <span key={step}>
              {i > 0 ? " → " : ""}
              {step === state ? <b>{step}</b> : step}
            </span>
          ))}
        </div>
      )}
      {report && <Comparison report={report} />}
    </Section>
  );
}
function Policy({ name, admin }: { name: string; admin: boolean }) {
  const { data, error } = useRead(() => api.policy(name), name);
  const [edit, setEdit] = useState(false),
    [draft, setDraft] = useState<string>(),
    [saved, setSaved] = useState(false);
  const action = useAction();
  const value = draft ?? stringify(data?.content) ?? "";
  return (
    <>
      <Notice error={error || action.error} />
      {edit ? (
        <textarea
          aria-label="Policy YAML"
          rows={Math.max(10, value.split("\n").length)}
          value={value}
          onChange={(e) => setDraft(e.target.value)}
        />
      ) : (
        <pre>
          {value.split("\n").map((line, i) => {
            const cut = line.indexOf(":") + 1;
            return (
              <div key={i}>
                <b>{line.slice(0, cut)}</b>
                {line.slice(cut)}
              </div>
            );
          })}
        </pre>
      )}
      {admin && data && (
        <div className="line">
          {edit ? (
            <>
              <button
                disabled={action.busy}
                className="primary"
                onClick={() =>
                  action.run(async () => {
                    const r = await api.save(name, parse(value));
                    setDraft(stringify(r.content));
                    setSaved(true);
                    setEdit(false);
                  })
                }
              >
                Save policy
              </button>
              <button
                onClick={() => {
                  setEdit(false);
                  setDraft(undefined);
                }}
              >
                Cancel
              </button>
            </>
          ) : (
            <button
              onClick={() => {
                setEdit(true);
                setSaved(false);
              }}
            >
              Edit YAML
            </button>
          )}
          {saved && "Policy saved"}
        </div>
      )}
    </>
  );
}
export default function Experiments() {
  const { tick, loops, refresh } = useWorkspace();
  const { data, error } = useRead(
    () => Promise.all([api.ab(), api.policies()]),
    "ab",
    tick,
  );
  const [name, set] = useState("change_guardrails");
  const action = useAction(refresh);
  const ab = data?.[0],
    stats = ab?.metrics_comparison?.statistics as Stats | undefined;
  return (
    <>
      <Notice error={error || action.error} />
      <Section
        title="A/B holdout"
        aside={
          ab && (
            <label>
              <input
                type="checkbox"
                role="switch"
                disabled={action.busy || loops.role === "viewer"}
                checked={ab.enabled}
                onChange={() =>
                  action.run(() =>
                    api.toggle(!ab.enabled, ab.treatment_fraction),
                  )
                }
              />{" "}
              {ab.enabled ? "Enabled" : "Disabled"}
            </label>
          )
        }
      >
        {ab && (
          <>
            <div className="line">
              {Object.entries(ab.arms).map(([k, v]) => (
                <span key={k}>
                  {k} · {(v as { count: number }).count} APs
                </span>
              ))}
              <span>Treatment target {pct(ab.treatment_fraction, 0)}</span>
            </div>
            {ab.enabled && stats?.sample_adequate ? (
              <div className="line">
                <code>Welch t {fmt(stats.welch_t_test?.t_stat, 3)}</code>
                <code>p {fmt(stats.welch_t_test?.p_value, 4)}</code>
                <code>
                  95% bootstrap CI {stats.qoe_diff_ci95?.join(" to ") ?? "—"}
                </code>
              </div>
            ) : (
              <p>
                Welch test and 95% bootstrap CI ·{" "}
                {ab.enabled
                  ? "Insufficient samples in one or both arms"
                  : "Experiment disabled"}
              </p>
            )}
          </>
        )}
      </Section>
      <Replay />
      <Section
        title="YAML policies"
        aside={
          <select
            aria-label="Policy"
            value={name}
            onChange={(e) => set(e.target.value)}
          >
            {data?.[1].policies.map((p) => (
              <option key={p.name}>{p.name}</option>
            ))}
          </select>
        }
      >
        <Policy key={name} name={name} admin={loops.role === "admin"} />
      </Section>
    </>
  );
}
