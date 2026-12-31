import { useState } from "react";
import Dialog from "@mui/material/Dialog";
import { api, type Proposal, type Gate, type Model } from "../services/api";
import {
  Diff,
  Section,
  Table,
  Notice,
  Status,
  useWorkspace,
  pct,
  time,
} from "../shared";
import { useAction } from "../hooks";

function Checks({ gates }: { gates: Gate[] }) {
  const groups = [
    "confidence_floor",
    "change_budget",
    "blast_radius",
    "time_window",
    "role_slo_policy",
    "action constraints",
    "no_empty_change",
    "ab_experiment_gate",
  ];
  return (
    <ol className="checks">
      {groups.map((name) => {
        const checks = gates.filter((g) =>
          name === "action constraints"
            ? !groups.includes(g.name)
            : name === g.name,
        );
        return (
          <li key={name}>
            <b>{name.replaceAll("_", " ")}</b>
            {checks.length ? (
              checks.map((g) => (
                <div key={g.name}>
                  <Status ok={g.passed} /> {g.detail}
                </div>
              ))
            ) : (
              <small>Pending dry run</small>
            )}
          </li>
        );
      })}
    </ol>
  );
}
export default function Planner() {
  const { ap, proposals, audit, refresh, loops } = useWorkspace();
  const [channel, setChannel] = useState(ap.channel === 149 ? 36 : 149);
  const [incident, setIncident] = useState(false);
  const [results, set] = useState<
    Record<string, Model["PlannerCommitResponse"]>
  >({});
  const [confirm, ask] = useState<Proposal | string>();
  const [message, notify] = useState("");
  const { busy, error, run } = useAction(refresh);
  const manual: Proposal = {
    ap_id: ap.ap_id,
    proposal_id: "manual-" + ap.channel + "-" + channel,
    action: "CHANNEL_CHANGE",
    confidence: 0.75,
    reason: "Operator channel review",
    current_value: String(ap.channel),
    recommended_value: String(channel),
    generated_at: "",
    status: "review",
  };
  const entries = audit?.entries ?? [];
  const enabled = loops.role !== "viewer";
  const key = (p: Proposal) =>
    [p.proposal_id, p.current_value, p.recommended_value, incident].join("/");
  function submit(p: Proposal, dry_run: boolean) {
    return run(async () => {
      const result = await api.commit({
        ap_id: p.ap_id,
        recommendation_id: p.source_recommendation_id,
        action: p.action,
        recommended_value: p.recommended_value,
        expected_current: p.current_value,
        dry_run,
        is_emergency: incident,
        operator: loops.role,
        bypass_ab_gate: false,
      });
      set((old) => ({ ...old, [key(p)]: result }));
      notify(result.message);
    });
  }
  function accept() {
    ask(undefined);
    if (typeof confirm === "string")
      void run(async () => {
        const r = await api.rollback(confirm);
        notify(r.message);
        set({});
      });
    else if (confirm) void submit(confirm, false);
  }
  return (
    <>
      <div className="heading">
        <b className={audit?.chain_valid ? "pass" : "fail"}>
          <i />
          SHA-256 · {audit?.chain_valid ? "Verified" : "Check failed"}
        </b>
        <small>{audit?.detail}</small>
      </div>
      <Section title="Change review" aside={<code>{ap.ap_id}</code>}>
        <div className="line">
          <label>
            Target channel{" "}
            <input
              aria-label="Target channel"
              type="number"
              min="1"
              max="165"
              value={channel}
              onChange={(e) => setChannel(Number(e.target.value))}
            />
          </label>
          <label>
            <input
              type="checkbox"
              checked={incident}
              onChange={(e) => setIncident(e.target.checked)}
            />{" "}
            Emergency change
          </label>
        </div>
        {incident && (
          <p className="fail">
            Emergency mode can bypass window and budget limits. The audit
            records this override.
          </p>
        )}
        <Notice error={error} />
        {!error && message && <p role="status">{message}</p>}
        {[manual, ...proposals].map((p) => {
          const r = results[key(p)];
          return (
            <article key={p.proposal_id}>
              <div className="heading">
                <div className="line">
                  <code>{p.ap_id}</code>
                  <b>{p.action.replaceAll("_", " ")}</b>
                </div>
                <Diff from={p.current_value} to={p.recommended_value} />
              </div>
              <p>
                {p.reason} · {pct(p.confidence, 0)} confidence
              </p>
              <div className="line">
                <button
                  disabled={busy || !enabled}
                  onClick={() => submit(p, true)}
                >
                  Dry Run
                </button>
                <button
                  className="primary"
                  disabled={busy || !enabled || r?.status !== "dry_run_passed"}
                  onClick={() => ask(p)}
                >
                  Commit (Twin)
                </button>
                {r && <code>{r.status}</code>}
              </div>
              <details open={r?.status === "dry_run_blocked"}>
                <summary>8 guardrail groups</summary>
                <Checks
                  gates={(r?.guardrails ?? p.guardrails ?? []) as Gate[]}
                />
              </details>
            </article>
          );
        })}
      </Section>
      <Section title="Audit ledger" aside={<small>Latest first · UTC</small>}>
        <Table
          headers={[
            "Time / AP",
            "Action",
            "Status",
            "SHA-256 / Token",
            "Recovery",
          ]}
          rows={entries.map((e) => [
            <>
              {time(e.timestamp)}
              <br />
              {e.ap_id}
            </>,
            <>
              {e.action}
              <br />
              <Diff from={e.current_value} to={e.recommended_value} />
            </>,
            e.rolled_back_by_token ? "reverted" : e.status,
            <code title={e.entry_hash ?? ""}>
              {e.entry_hash?.slice(0, 12)}…<br />
              {e.rollback_token}
            </code>,
            e.status === "committed" && !e.rolled_back_by_token ? (
              <button
                disabled={!enabled || busy}
                onClick={() => ask(e.rollback_token)}
              >
                Rollback
              </button>
            ) : (
              "—"
            ),
          ])}
        />
      </Section>
      <Dialog open={!!confirm} onClose={() => ask(undefined)}>
        <div className="modal">
          <h2>
            {typeof confirm === "string"
              ? "Rollback change"
              : "Commit to digital twin"}
          </h2>
          {typeof confirm === "string" ? (
            <p>
              Restore the previous radio settings for{" "}
              {entries.find((e) => e.rollback_token === confirm)?.ap_id} using{" "}
              <code>{confirm}</code>?
            </p>
          ) : (
            confirm && (
              <>
                <code>
                  {confirm.ap_id} · {confirm.action}
                </code>
                <Diff
                  from={confirm.current_value}
                  to={confirm.recommended_value}
                />
                {incident && <strong>Emergency override</strong>}
              </>
            )
          )}
          <div className="line">
            <button onClick={() => ask(undefined)}>Cancel</button>
            <button className="primary" onClick={accept}>
              Confirm {typeof confirm === "string" ? "rollback" : "commit"}
            </button>
          </div>
        </div>
      </Dialog>
    </>
  );
}
