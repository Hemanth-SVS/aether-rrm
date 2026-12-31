import { useState } from "react";
import { api, type Prediction } from "../services/api";
import {
  Section,
  Classification,
  Table,
  Notice,
  useWorkspace,
  pct,
  fmt,
  time,
} from "../shared";
import { useRead } from "../hooks";
export default function Fleet() {
  const { ap, aps, loops, tick } = useWorkspace();
  const [selected, set] = useState(ap.ap_id);
  const { data, error } = useRead(
    () => Promise.all([api.clients(), api.jobs()]),
    "fleet",
    tick,
  );
  const [clients = [], jobs = []] = data ?? [];
  const c = clients.find((r) => r.ap_id === selected);
  return (
    <>
      <Notice error={error} />
      <Section title="Fleet health" aside={<small>Simulated 802.11k/v</small>}>
        <div className="fleet">
          <Table
            headers={[
              "Access point",
              "State",
              "Channel",
              "Clients",
              "RSSI",
              "Retry",
              "Uplink PER",
              "Throughput",
            ]}
            rows={aps.map((a) => {
              const r = clients.find((x) => x.ap_id === a.ap_id);
              return [
                <button
                  className="text"
                  aria-pressed={a.ap_id === selected}
                  onClick={() => set(a.ap_id)}
                >
                  {a.ap_id}
                </button>,
                a.status,
                a.channel,
                a.client_count,
                fmt(r?.avg_rssi) + " dBm",
                pct(r?.retry_rate),
                pct(r?.uplink_per),
                fmt(r?.throughput_mbps) + " Mbps",
              ];
            })}
          />
        </div>
      </Section>
      {c && (
        <Section
          title="Client inspector"
          aside={
            <code>
              {c.ap_id} · {time(c.timestamp)} UTC
            </code>
          }
        >
          <Classification data={c.ml_classification as Prediction} />
          <dl>
            <dt>BSS-TM acceptance</dt>
            <dd>{pct(c.steering.bss_tm_acceptance_rate)}</dd>
            <dt>802.11mc distance bin</dt>
            <dd>{c.rtt_bin_m}</dd>
            <dt>Passive TCP/QUIC RTT proxy</dt>
            <dd>{fmt(c.passive_inference.estimated_tcp_quic_rtt_ms)} ms</dd>
            <dt>QUIC loss variance proxy</dt>
            <dd>{fmt(c.passive_inference.quic_loss_variance, 4)}</dd>
          </dl>
          <p>
            {c.privacy.pii === false &&
            String(c.privacy.client_ids).includes("hmac")
              ? "No PII / HMAC pseudonyms"
              : "Privacy attestation unavailable"}{" "}
            · {String(c.privacy.retention_days)} days retention
          </p>
          <h3>Neighbor ranking</h3>
          <Table
            headers={["Neighbor", "Channel", "Score", "Reason"]}
            rows={(c.neighbor_rankings ?? []).map((n) => [
              String(n.ap_id),
              String(n.channel),
              fmt(n.score),
              String(n.reason),
            ])}
          />
        </Section>
      )}
      <Section title="Control loops" aside={<code>Tick {loops.sim_tick}</code>}>
        <Table
          headers={["Fast · UTC", "Slow · UTC", "Event · UTC"]}
          rows={[
            [
              time(loops.fast_loop_last_run),
              time(loops.slow_loop_last_run),
              time(loops.event_loop_last_run),
            ],
          ]}
        />
      </Section>
      <Section title="Background jobs">
        <Table
          headers={[
            "Job",
            "Type",
            "Status",
            "Started · UTC",
            "Finished · UTC",
            "Error",
          ]}
          rows={jobs.map((j) => [
            j.job_id,
            j.job_type,
            j.status,
            time(j.created_at),
            time(j.finished_at),
            j.error,
          ])}
        />
      </Section>
    </>
  );
}
