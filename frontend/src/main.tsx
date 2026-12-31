import {
  Component,
  lazy,
  StrictMode,
  Suspense,
  useState,
  type ReactNode,
} from "react";
import { createRoot } from "react-dom/client";
import {
  BrowserRouter,
  Routes,
  Route,
  NavLink,
  Outlet,
  Navigate,
  useLocation,
} from "react-router-dom";
import { Drawer, Dialog, useMediaQuery } from "@mui/material";
import {
  Activity,
  AudioLines,
  GitPullRequest,
  Waypoints,
  FlaskConical,
  Network,
  Menu,
  PanelRight,
  X,
  ExternalLink,
  StepForward,
  ListTree,
  RadioTower,
  KeyRound,
  RefreshCw,
} from "lucide-react";
import {
  api,
  authenticate,
  ApiError,
  type AP,
  type Proposal,
  type Telemetry,
} from "./services/api";
import { useLive, useRead, useAction } from "./hooks";
import { Notice, time, fmt, type Workspace } from "./shared";
import "./style.css";
const routes = [
  ["/", "Overview", Activity, lazy(() => import("./pages/Overview"))],
  [
    "/sensing",
    "Sensing & ML",
    AudioLines,
    lazy(() => import("./pages/Sensing")),
  ],
  [
    "/planner",
    "Planner & Audit",
    GitPullRequest,
    lazy(() => import("./pages/Planner")),
  ],
  [
    "/optimization",
    "BO & Graph",
    Waypoints,
    lazy(() => import("./pages/Optimization")),
  ],
  [
    "/experiments",
    "A/B & Replay",
    FlaskConical,
    lazy(() => import("./pages/Experiments")),
  ],
  [
    "/system-status",
    "Client View & Fleet",
    Network,
    lazy(() => import("./pages/Fleet")),
  ],
] as const;
class ErrorBoundary extends Component<{ children: ReactNode }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? (
      <main>
        <h1>View unavailable</h1>
        <button onClick={() => location.reload()}>Reload</button>
      </main>
    ) : (
      this.props.children
    );
  }
}
function Inspector({
  ap,
  proposal,
  audit,
  close,
  explain,
  step,
  busy,
  operator,
}: {
  ap: AP;
  proposal?: Proposal;
  audit: Workspace["audit"];
  close: () => void;
  explain: () => void;
  step: () => void;
  busy: boolean;
  operator: boolean;
}) {
  const rows = [
    ["Channel", ap.channel, "CHANNEL_CHANGE"],
    [
      "Width",
      ap.channel_width != null ? ap.channel_width + " MHz" : "—",
      "WIDTH_ADJUST",
    ],
    ["Power", ap.tx_power != null ? ap.tx_power + " dBm" : "—", "POWER"],
    [
      "OBSS-PD",
      ap.obss_pd_dbm != null ? ap.obss_pd_dbm + " dBm" : "—",
      "OBSS_PD_ADJUST",
    ],
  ] as const;
  const head = audit?.entries?.[0]?.entry_hash;
  return (
    <aside>
      <div className="heading">
        <h2>Radio inspector</h2>
        <button aria-label="Close inspector" className="icon" onClick={close}>
          <X />
        </button>
      </div>
      <div className="line">
        <RadioTower />
        <code>{ap.ap_id}</code>
      </div>
      <div className="radio">
        <small>Field</small>
        <small>Current</small>
        <small>Proposed</small>
        {rows.map(([name, value, action]) => (
          <div key={name}>
            <span>{name}</span>
            <code>{value}</code>
            <code>
              {proposal?.action.startsWith(action)
                ? proposal.recommended_value
                : "—"}
            </code>
          </div>
        ))}
      </div>
      <h3>Guardrail budget</h3>
      <dl>
        <dt>Role</dt>
        <dd>{ap.ssid_role}</dd>
        <dt>Width cap</dt>
        <dd>
          {ap.changes_allowed ? "≤ " + ap.max_width_mhz + " MHz" : "Read only"}
        </dd>
        <dt>A/B arm</dt>
        <dd>{ap.ab_enabled ? ap.ab_arm : "Disabled"}</dd>
        <dt>Changes left</dt>
        <dd>
          {ap.remaining_changes} / {ap.window_hours}h
        </dd>
      </dl>
      <h3>Audit chain</h3>
      <p className={audit?.chain_valid ? "pass" : "fail"}>
        {audit ? (audit.chain_valid ? "Verified" : "Broken") : "Unavailable"}
      </p>
      <code title={head ?? ""}>
        SHA-256 · {head ? head.slice(0, 14) + "…" : "No entries"}
      </code>
      <div className="actions">
        <button className="primary" disabled={busy || !operator} onClick={step}>
          <StepForward />
          Trigger Step
        </button>
        <button onClick={explain}>
          <ListTree />
          Explain Chain
        </button>
      </div>
    </aside>
  );
}
function Chain({ t, close }: { t: Telemetry; close: () => void }) {
  const steps = [
    [
      "Propagation",
      fmt(t.distance) + " m · " + fmt(t.path_loss_db) + " dB path loss",
    ],
    [
      "Received signal",
      fmt(t.rssi) + " dBm RSSI · " + fmt(t.noise_floor) + " dBm noise",
    ],
    ["Link margin", fmt(t.snr) + " dB SNR · " + fmt(t.sinr_db) + " dB SINR"],
    [
      "Delivery",
      fmt(t.throughput_mbps) + " Mbps · " + fmt(t.retry_rate * 100) + "% retry",
    ],
    [
      "Client experience",
      fmt(t.qoe_score) + " QoE · " + (t.qoe_category ?? "Unrated"),
    ],
  ];
  return (
    <aside className="chain">
      <div className="heading">
        <h2>Causal metric chain</h2>
        <button aria-label="Close chain" className="icon" onClick={close}>
          <X />
        </button>
      </div>
      <code>
        {t.ap_id} · {time(t.timestamp)} UTC
      </code>
      <p>Digital twin · {t.scenario_name}</p>
      <ol>
        {steps.map(([title, value]) => (
          <li key={title}>
            <h3>{title}</h3>
            <code>{value}</code>
          </li>
        ))}
      </ol>
      <p>
        Model dependencies for one sample. Field causality has not been
        established.
      </p>
    </aside>
  );
}
function Shell() {
  const [session, reset] = useState(0),
    [selected, select] = useState(""),
    [menu, openMenu] = useState(false),
    [login, signIn] = useState(false),
    [chain, setChain] = useState<Telemetry>(),
    [drawer, toggle] = useState<boolean>();
  const narrow = useMediaQuery("(max-width:899px)"),
    wide = useMediaQuery("(min-width:1280px)");
  const inspector = drawer ?? wide;
  const { pathname } = useLocation();
  const { tick, status, refresh } = useLive(session);
  const fleet = useRead(api.aps, session, tick);
  const ap = fleet.data?.find((a) => a.ap_id === selected) ?? fleet.data?.[0];
  const id = ap?.ap_id;
  const loops = useRead(api.loops, session, tick);
  const snapshot = useRead(
    async (s) =>
      id
        ? Promise.all([api.telemetry(id, s), api.proposals(id), api.audit()])
        : undefined,
    session + "-" + id,
    tick,
  );
  const [rows = [], proposals = [], audit] = snapshot.data ?? [];
  const t = rows.at(-1);
  const { busy, error, run } = useAction(refresh);
  const operator = loops.data?.role !== "viewer";
  const explain = () => {
    if (!wide) toggle(false);
    setChain(t);
  };
  const nav = (
    <nav>
      <div className="logo">
        <svg
          width="30"
          height="30"
          viewBox="0 0 32 32"
          fill="none"
          stroke="currentColor"
          strokeWidth="3"
          strokeLinecap="round"
        >
          <path d="M3 26 15 5h2l12 21M11 26l5-9 5 9" />
        </svg>
        AetherRRM
      </div>
      {routes.map(([path, name, Icon]) => (
        <NavLink key={path} to={path} end onClick={() => openMenu(false)}>
          <Icon />
          {name}
        </NavLink>
      ))}
      <footer>
        <span className={status === "SSE Live" ? "pass" : ""}>
          <i />
          {status}
        </span>
        <span>
          {loops.data?.environment ?? "Connecting"} ·{" "}
          {fleet.data?.length ?? "—"} APs
        </span>
        <a href="/docs" target="_blank" rel="noreferrer">
          API docs <ExternalLink />
        </a>
        <button
          className="text"
          onClick={() => {
            openMenu(false);
            signIn(true);
          }}
        >
          <KeyRound />
          {loops.data?.role ?? "Sign in"}
        </button>
      </footer>
    </nav>
  );
  const panel = ap && (
    <Inspector
      {...{ ap, audit, busy, operator, explain }}
      proposal={proposals[0]}
      close={() => toggle(false)}
      step={() => run(api.step)}
    />
  );
  const issue = fleet.error ?? loops.error ?? snapshot.error;
  const current = routes.find((r) => r[0] === pathname);
  return (
    <div className={"shell " + (wide && inspector && ap ? "inspected" : "")}>
      {narrow ? (
        <Drawer open={menu} onClose={() => openMenu(false)}>
          {nav}
        </Drawer>
      ) : (
        nav
      )}
      <div className="center">
        <header>
          {narrow && (
            <button
              className="icon"
              aria-label="Navigation"
              onClick={() => openMenu(true)}
            >
              <Menu />
            </button>
          )}
          <select
            aria-label="Access point"
            value={id ?? ""}
            onChange={(e) => select(e.target.value)}
          >
            {fleet.data?.map((a) => (
              <option key={a.ap_id}>{a.ap_id}</option>
            ))}
          </select>
          <code className="tuple">
            {ap &&
              `Ch ${ap.channel} · ${ap.channel_width ?? "—"} MHz · ${ap.tx_power ?? "—"} dBm · OBSS-PD ${ap.obss_pd_dbm ?? "—"}`}
          </code>
          <select
            className="scenario"
            aria-label="Trigger scenario"
            value=""
            disabled={!id || busy || !operator}
            onChange={(e) => {
              const value = e.target.value;
              if (id && value) void run(() => api.scenario(id, value));
            }}
          >
            <option value="">Scenario</option>
            {loops.data?.scenarios.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
          <button
            className="icon"
            aria-label="Radio inspector"
            aria-expanded={inspector}
            onClick={() => toggle(!inspector)}
          >
            <PanelRight />
          </button>
        </header>
        <main>
          <div className="heading title">
            <h1>{current?.[1]}</h1>
            <div className="line">
              <small>Digital twin</small>
              <code>{time(t?.timestamp)} UTC</code>
              <button aria-label="Refresh" className="icon" onClick={refresh}>
                <RefreshCw />
              </button>
            </div>
          </div>
          {status === "Polling" && (
            <p role="status">
              Stream disconnected · Polling while reconnecting
            </p>
          )}
          {issue && (
            <div className="line">
              <Notice
                error={
                  issue instanceof ApiError
                    ? issue
                    : "Backend unavailable. Last sample may be stale."
                }
              />
              {issue instanceof ApiError && issue.status === 401 ? (
                <button onClick={() => signIn(true)}>Sign in</button>
              ) : (
                <button onClick={refresh}>Retry</button>
              )}
            </div>
          )}
          <Notice error={error} />
          {ap && fleet.data && loops.data && snapshot.data ? (
            <Suspense fallback={<p>Loading view…</p>}>
              <Outlet
                key={ap.ap_id}
                context={
                  {
                    ap,
                    aps: fleet.data,
                    rows,
                    proposals,
                    audit,
                    loops: loops.data,
                    tick,
                    refresh,
                    explain,
                  } satisfies Workspace
                }
              />
            </Suspense>
          ) : (
            !issue && <p>Waiting for simulator samples…</p>
          )}
        </main>
      </div>
      {wide ? (
        inspector && panel
      ) : (
        <Drawer anchor="right" open={inspector} onClose={() => toggle(false)}>
          {panel}
        </Drawer>
      )}
      <Drawer anchor="right" open={!!chain} onClose={() => setChain(undefined)}>
        {chain && <Chain t={chain} close={() => setChain(undefined)} />}
      </Drawer>
      <Dialog open={login} onClose={() => signIn(false)}>
        <form
          className="modal"
          onSubmit={(e) => {
            e.preventDefault();
            const fields = new FormData(e.currentTarget);
            authenticate(
              String(fields.get("token")).trim(),
              fields.get("kind") === "key",
            );
            signIn(false);
            reset((n) => n + 1);
          }}
        >
          <h2>API credentials</h2>
          <p>Held in memory for this tab. Submit blank to clear.</p>
          <select name="kind" aria-label="Credential type">
            <option value="bearer">Bearer JWT</option>
            <option value="key">X-API-Key</option>
          </select>
          <input
            type="password"
            name="token"
            autoComplete="off"
            aria-label="Credential"
          />
          <button className="primary">Connect</button>
        </form>
      </Dialog>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ErrorBoundary>
      <BrowserRouter>
        <Routes>
          <Route element={<Shell />}>
            {routes.map(([path, , , Page]) => (
              <Route key={path} path={path} element={<Page />} />
            ))}
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </ErrorBoundary>
  </StrictMode>,
);
