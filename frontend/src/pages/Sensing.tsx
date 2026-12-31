import { ComposedChart, Line, Bar, XAxis, YAxis, Tooltip } from "recharts";
import { useRead } from "../hooks";
import { api } from "../services/api";
import {
  useWorkspace,
  Section,
  Table,
  Status,
  Notice,
  fmt,
  pct,
} from "../shared";
export default function Sensing() {
  const { tick } = useWorkspace();
  const { data, error } = useRead(
    () => Promise.all([api.schedule(), api.classifier()]),
    "sensing",
    tick,
  );
  if (!data) return <Notice error={error} />;
  const [s, m] = data;
  const labels = m.labels;
  const tests = m.stress_test_summary ?? [];
  const cost = s.sensing_airtime_budget_percent;
  return (
    <>
      <Notice error={error} />
      <Section
        title="D-UCB1 scheduling"
        aside={
          <code>
            Next · Ch {s.selected_channel} · {s.dwell_ms} ms
          </code>
        }
      >
        <div className="line">
          <b>Observed dwell (ms)</b>
          <span>— Mean reward</span>
        </div>
        <ComposedChart
          responsive
          style={{ width: "100%", height: 212 }}
          data={s.arm_stats}
          margin={{ top: 15, left: 0, right: 0 }}
        >
          <XAxis dataKey="channel" interval="preserveStartEnd" />
          <YAxis width={38} />
          <YAxis yAxisId="r" orientation="right" width={34} />
          <Tooltip />
          <Bar
            name="Dwell (ms)"
            dataKey="last_dwell_ms"
            fill="#626861"
            maxBarSize={28}
          />
          <Line
            name="Reward"
            yAxisId="r"
            dataKey="mean_reward"
            stroke="#141413"
            strokeWidth={2}
          />
        </ComposedChart>
        <div className="heading">
          <span>
            Sensing airtime ·{" "}
            {s.arm_stats?.some((a) => Number(a.pulls) > 0)
              ? "measured"
              : "projected"}
          </span>
          <code>{fmt(cost, 3)}% · SLA &lt;2.0%</code>
        </div>
        <div className="meter">
          <span style={{ width: Math.min(100, cost * 40) + "%" }} />
        </div>
      </Section>
      <Section
        title={"Classifier v" + m.model_version}
        aside={<small>Held-out synthetic data</small>}
      >
        <div className="line">
          <code>Clean FPR {pct(m.clean_fpr)}</code>
          <code>ECE {fmt(m.ece, 4)}</code>
          <code>Macro F1 {fmt(m.macro_f1, 4)}</code>
        </div>
        <Table
          headers={["Class", "Precision", "Recall", "F1", "Threshold", "Temp"]}
          rows={labels.map((k, i) => {
            const c = m.per_class[k] as Record<string, number>;
            return [
              k,
              fmt(c.precision, 3),
              fmt(c.recall, 3),
              fmt(c.f1, 3),
              fmt(c.threshold, 3),
              fmt(m.temperature?.[i], 2),
            ];
          })}
        />
      </Section>
      <Section
        title="Confusion matrix"
        aside={<small>Single emitters · actual ↓ predicted →</small>}
      >
        <table className="matrix">
          <thead>
            <tr>
              <th>Class</th>
              {labels.map((l) => (
                <th key={l}>{l}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {m.confusion_matrix.map((r, i) => (
              <tr key={i}>
                <th>{labels[i]}</th>
                {r.map((v, j) => (
                  <td
                    key={j}
                    style={{
                      backgroundColor:
                        "rgba(72,100,82," +
                        (v / Math.max(1, ...r)) * 0.29 +
                        ")",
                    }}
                  >
                    {v}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </Section>
      <Section
        title="Multi-emitter & OOD stress tests"
        aside={
          <b>
            {tests.filter((t) => t.passed).length}/{tests.length} passed
          </b>
        }
      >
        <Table
          headers={[
            "Scenario",
            "Expected",
            "Top prediction",
            "Hit rate",
            "Result",
          ]}
          rows={tests.map((t) => [
            String(t.scenario),
            String(t.expected),
            String(t.top_prediction),
            pct(t.pass_rate),
            <Status ok={t.passed === true} />,
          ])}
        />
      </Section>
    </>
  );
}
