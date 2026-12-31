import { useState } from "react";
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from "recharts";
import { api, type Model } from "../services/api";
import { Section, Notice, Table, fmt, Diff, useWorkspace } from "../shared";
import { useRead, useAction } from "../hooks";
export default function Optimization() {
  const { ap, aps, loops, tick } = useWorkspace();
  const [scenario, choose] = useState("Neighbor AP Congestion"),
    [width, cap] = useState(Math.min(80, ap.max_width_mhz)),
    [iterations, count] = useState(12);
  const [best, set] = useState<Model["BayesianOptimizationResponse"]>();
  const { data: g, error } = useRead(api.graph, "graph", tick);
  const [selected, select] = useState(ap.ap_id);
  const action = useAction();
  const positions = Object.fromEntries(
    aps.map(({ ap_id }, i) => {
      const angle = (2 * Math.PI * i) / aps.length - Math.PI / 2;
      return [
        ap_id,
        { x: 180 + 120 * Math.cos(angle), y: 144 + 99 * Math.sin(angle) },
      ];
    }),
  );
  const edges = (g?.edges ?? []) as {
    source: string;
    target: string;
    coupling: number;
  }[];
  const neighbors = edges.filter(
    (e) => e.source === selected || e.target === selected,
  );
  const params = best?.best_parameters;
  let max = -Infinity;
  const curve = best?.history.map(({ objective }, i) => ({
    step: i + 1,
    best: (max = Math.max(max, Number(objective))),
  }));
  return (
    <div className="split">
      <Section title="Bayesian optimization">
        <form
          className="controls"
          onSubmit={(e) => {
            e.preventDefault();
            void action.run(async () =>
              set(
                await api.optimize({
                  scenario_name: scenario,
                  channel: ap.channel,
                  max_width_mhz: width,
                  iterations,
                  use_simulator: true,
                  seed: 42,
                }),
              ),
            );
          }}
        >
          <label>
            Scenario
            <select value={scenario} onChange={(e) => choose(e.target.value)}>
              {loops.scenarios.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
          <label>
            Role max width
            <select value={width} onChange={(e) => cap(+e.target.value)}>
              {[20, 40, 80]
                .filter((v) => v <= ap.max_width_mhz)
                .map((v) => (
                  <option key={v} value={v}>
                    {v} MHz
                  </option>
                ))}
            </select>
          </label>
          <label>
            Iterations
            <input
              type="number"
              required
              min="4"
              max="40"
              value={iterations}
              onChange={(e) => count(+e.target.value)}
            />
          </label>
          <button
            className="primary"
            disabled={action.busy || loops.role === "viewer"}
          >
            {action.busy ? "Optimizing…" : "Run optimization"}
          </button>
        </form>
        <Notice error={action.error} />
        {best && params ? (
          <>
            <h3>Convergence</h3>
            <p>Best objective · {fmt(best.best_objective, 3)}</p>
            <LineChart
              responsive
              style={{ width: "100%", height: 195 }}
              data={curve}
            >
              <CartesianGrid vertical={false} />
              <XAxis dataKey="step" />
              <YAxis
                domain={["auto", "auto"]}
                width={54}
                tickFormatter={(v) => fmt(v)}
              />
              <Tooltip />
              <Line
                name="Best"
                type="stepAfter"
                dataKey="best"
                stroke="#36454f"
                strokeWidth={2}
              />
            </LineChart>
            <h3>Optimal radio tuple</h3>
            <Table
              headers={["Parameter", "Current / best"]}
              rows={[
                [
                  "Width (MHz)",
                  <Diff
                    from={ap.channel_width}
                    to={Number(params.channel_width_mhz)}
                  />,
                ],
                [
                  "Power (dBm)",
                  <Diff from={ap.tx_power} to={fmt(params.tx_power_dbm)} />,
                ],
                [
                  "OBSS-PD",
                  <Diff from={ap.obss_pd_dbm} to={fmt(params.obss_pd_dbm)} />,
                ],
              ]}
            />
          </>
        ) : (
          <p>
            Evaluate candidate settings in the simulator. The running AP stays
            unchanged.
          </p>
        )}
      </Section>
      <Section title="Spatial coupling">
        <Notice error={error} />
        {g && (
          <>
            <p>
              Conflicts · {g.conflicts_before} → {g.conflicts_after}
            </p>
            <svg
              className="graph"
              viewBox="0 0 360 282"
              aria-label="AP coupling graph"
            >
              {edges.map((e) => {
                const a = positions[e.source],
                  b = positions[e.target];
                return (
                  a &&
                  b && (
                    <line
                      key={e.source + e.target}
                      x1={a.x}
                      y1={a.y}
                      x2={b.x}
                      y2={b.y}
                      stroke={neighbors.includes(e) ? "#36454f" : "#a5aaa6"}
                      strokeWidth={1 + 4 * e.coupling}
                    />
                  )
                );
              })}
              {aps.map((a) => {
                const id = a.ap_id,
                  { x, y } = positions[id];
                return (
                  <g
                    key={id}
                    role="button"
                    tabIndex={0}
                    aria-label={"Select " + id}
                    aria-pressed={selected === id}
                    onClick={() => select(id)}
                    onKeyDown={(e) => {
                      if (["Enter", " "].includes(e.key)) {
                        e.preventDefault();
                        select(id);
                      }
                    }}
                  >
                    <circle
                      cx={x}
                      cy={y}
                      r="24"
                      fill={selected === id ? "#141413" : "white"}
                      stroke="#36454f"
                      strokeWidth={2}
                    />
                    <text
                      x={x}
                      y={y + 5}
                      fill={selected === id ? "white" : "#141413"}
                      textAnchor="middle"
                    >
                      {a.channel}
                    </text>
                    <text
                      x={x}
                      y={y < 120 ? y - 31 : y + 42}
                      textAnchor="middle"
                    >
                      {id}
                    </text>
                  </g>
                );
              })}
            </svg>
            <p>
              <code>{selected}</code> ·{" "}
              {neighbors
                .map(
                  (e) =>
                    (e.source === selected ? e.target : e.source) +
                    " " +
                    fmt(e.coupling, 3),
                )
                .join(", ") || "No coupled neighbors"}
            </p>
            <Table
              headers={["AP", "Channel plan", "Reason"]}
              rows={aps.map((a) => [
                a.ap_id,
                a.channel + " → " + g.assignments[a.ap_id],
                g.reason_codes[a.ap_id],
              ])}
            />
          </>
        )}
      </Section>
    </div>
  );
}
