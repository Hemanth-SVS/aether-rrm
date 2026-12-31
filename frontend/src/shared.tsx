import { useOutletContext } from "react-router-dom";
import type {
  AP,
  Loops,
  Model,
  Proposal,
  Telemetry,
  Prediction,
} from "./services/api";
import type { ReactNode } from "react";
export type Workspace = {
  ap: AP;
  aps: AP[];
  rows: Telemetry[];
  loops: Loops;
  proposals: Proposal[];
  audit?: Model["AuditHistoryResponse"];
  tick: number;
  refresh: () => void;
  explain: () => void;
};
export const useWorkspace = () => useOutletContext<Workspace>();
export const fmt = (n: unknown, d = 1) =>
  typeof n === "number" && Number.isFinite(n) ? n.toFixed(d) : "—";
export const pct = (n: unknown, d = 1) =>
  typeof n === "number" ? fmt(n * 100, d) + "%" : "—";
export const time = (s?: string | null) => (s ? s.slice(11, 19) : "—");
export function Section({
  title,
  aside,
  children,
}: {
  title: string;
  aside?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section>
      <div className="heading">
        <h2>{title}</h2>
        {aside}
      </div>
      {children}
    </section>
  );
}
export function Notice({ error }: { error?: Error | string | null }) {
  return error ? (
    <div className="notice" role="alert">
      {typeof error === "string" ? error : error.message}
    </div>
  ) : null;
}
export function Status({ ok }: { ok: boolean }) {
  return (
    <span className={ok ? "pass" : "fail"}>
      <i />
      {ok ? "PASS" : "FAIL"}
    </span>
  );
}
export function Diff({ from, to }: { from?: ReactNode; to?: ReactNode }) {
  return (
    <span className="diff">
      <del>− {from ?? "—"}</del> <ins>+ {to ?? "—"}</ins>
    </span>
  );
}
export function Table({
  headers,
  rows,
}: {
  headers: string[];
  rows: ReactNode[][];
}) {
  return rows.length ? (
    <table>
      <thead>
        <tr>
          {headers.map((h) => (
            <th key={h}>{h}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={i}>
            {r.map((v, j) => (
              <td key={j} data-label={headers[j]}>
                {v ?? "—"}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  ) : (
    <p>No records in this window.</p>
  );
}
export function Classification({ data }: { data?: Prediction }) {
  return data ? (
    <div className="line">
      <b>Classifier v{data.model_version}</b>
      <span>
        {data.abstained
          ? "Abstained"
          : data.is_clean
            ? "Clean"
            : data.active_labels.join(" + ") || "Uncertain"}
      </span>
      <code>OOD {fmt(data.ood_score, 3)}</code>
    </div>
  ) : (
    <p>Classification unavailable for this sample.</p>
  );
}
