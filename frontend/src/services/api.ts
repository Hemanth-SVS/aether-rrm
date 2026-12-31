import type { components } from "../api.generated";
export type Model = components["schemas"];
export type AP = Model["APSummary"];
export type Telemetry = Model["TelemetryResponse"];
export type Prediction = Model["PredictionResult"];
export type Proposal = Model["PlannerProposalResponse"];
export type Gate = { name: string; passed: boolean; detail: string };
export type Loops = {
  environment: string;
  role: string;
  scenarios: string[];
  sim_tick: number;
  fast_loop_last_run: string | null;
  slow_loop_last_run: string | null;
  event_loop_last_run: string | null;
};
const base = import.meta.env.VITE_API_BASE_URL || "/api/v1";
let credentials: Record<string, string> = {};
export function authenticate(value = "", key = false) {
  credentials = value
    ? key
      ? { "X-API-Key": value }
      : { Authorization: "Bearer " + value }
    : {};
}
export class ApiError extends Error {
  constructor(
    public status: number,
    detail: string,
  ) {
    super(
      (
        {
          401: "Sign in to access telemetry.",
          403: "Your role cannot perform this action.",
          409: "Conflict. " + detail + " Refresh before retrying.",
          503: "Backend unavailable. Retrying reads…",
        } as Record<number, string>
      )[status] ?? detail,
    );
  }
}
type Params = Record<string, string | number | boolean>;
async function request(
  method: string,
  path: string,
  data?: unknown,
  params?: Params,
  signal?: AbortSignal,
) {
  const query = new URLSearchParams(
    Object.entries(params ?? {}).map(([k, v]) => [k, String(v)]),
  );
  const response = await fetch(base + path + (query.size ? "?" + query : ""), {
    method,
    signal: signal
      ? AbortSignal.any([signal, AbortSignal.timeout(30000)])
      : AbortSignal.timeout(30000),
    headers: {
      ...credentials,
      ...(data ? { "Content-Type": "application/json" } : {}),
    },
    body: data ? JSON.stringify(data) : undefined,
  });
  const body = await response.json().catch(() => null);
  if (!response.ok)
    throw new ApiError(
      response.status,
      typeof body?.detail === "string"
        ? body.detail
        : "Request failed (" + response.status + ")",
    );
  if (body === null) throw new ApiError(503, "Invalid response");
  return body as unknown;
}
const apiClient = {
  get: (path: string, params?: Params, signal?: AbortSignal) =>
    request("GET", path, undefined, params, signal),
  post: (path: string, body?: unknown, params?: Params) =>
    request("POST", path, body, params),
  put: (path: string, body: unknown) => request("PUT", path, body),
};
export const api = {
  aps: (s?: AbortSignal) => apiClient.get("/ap-status", {}, s) as Promise<AP[]>,
  telemetry: (ap_id: string, s?: AbortSignal) =>
    apiClient.get("/telemetry", { ap_id, limit: 60 }, s) as Promise<
      Telemetry[]
    >,
  alerts: (ap_id: string) =>
    apiClient.get("/alerts", { ap_id, active_only: true, limit: 5 }) as Promise<
      Model["AlertResponse"][]
    >,
  metrics: (ap_id: string) =>
    apiClient.get("/metrics", { ap_id, limit: 60 }) as Promise<
      Model["MetricsResponse"]
    >,
  loops: () => apiClient.get("/simulator/loops") as Promise<Loops>,
  schedule: () =>
    apiClient.get("/sensing/schedule") as Promise<
      Model["SensingScheduleResponse"]
    >,
  classifier: () =>
    apiClient.get("/classifier/metrics") as Promise<
      Model["ClassifierMetricsResponse"]
    >,
  predict: (data: Model["FFTRequest"]) =>
    apiClient.post("/classifier/predict", data) as Promise<Prediction>,
  proposals: (ap_id: string) =>
    apiClient.get("/planner/propose", { ap_id, limit: 5 }) as Promise<
      Proposal[]
    >,
  audit: () =>
    apiClient.get("/planner/audit") as Promise<Model["AuditHistoryResponse"]>,
  commit: (data: Model["PlannerCommitRequest"]) =>
    apiClient.post("/planner/commit", data) as Promise<
      Model["PlannerCommitResponse"]
    >,
  rollback: (rollback_token: string) =>
    apiClient.post("/planner/rollback", { rollback_token }) as Promise<
      Model["RollbackResponse"]
    >,
  graph: () =>
    apiClient.get("/planner/global") as Promise<Model["GlobalPlanResponse"]>,
  optimize: (data: Model["BayesianOptimizationRequest"]) =>
    apiClient.post("/optimizer/bo", data) as Promise<
      Model["BayesianOptimizationResponse"]
    >,
  ab: () =>
    apiClient.get("/experiments/ab") as Promise<Model["ABExperimentResponse"]>,
  toggle: (enabled: boolean, treatment_fraction: number) =>
    apiClient.post("/experiments/ab/toggle", null, {
      enabled,
      treatment_fraction,
    }),
  policies: () =>
    apiClient.get("/policies") as Promise<Model["PolicyListResponse"]>,
  policy: (name: string) =>
    apiClient.get(`/policies/${encodeURIComponent(name)}`) as Promise<
      Model["PolicyDetailResponse"]
    >,
  save: (name: string, content: unknown) =>
    apiClient.put(`/policies/${encodeURIComponent(name)}`, {
      content,
    }) as Promise<Model["PolicyDetailResponse"]>,
  replay: (hours: number) =>
    apiClient.post("/replay/run", { hours, async_job: true }) as Promise<
      Model["ReplayReportResponse"]
    >,
  jobs: () => apiClient.get("/jobs") as Promise<Model["JobResponse"][]>,
  job: (id: string) =>
    apiClient.get(`/jobs/${encodeURIComponent(id)}`) as Promise<
      Model["JobResponse"]
    >,
  clients: () =>
    apiClient.get("/client_view") as Promise<Model["ClientViewResponse"][]>,
  step: () => apiClient.post("/simulator/trigger"),
  scenario: (ap_id: string, scenario_name: string) =>
    apiClient.post("/scenario/set", null, { ap_id, scenario_name }),
};
export async function stream(
  signal: AbortSignal,
  receive: (event: string) => void,
) {
  const response = await fetch(base + "/stream", {
    headers: { ...credentials, Accept: "text/event-stream" },
    signal,
  });
  if (!response.ok || !response.body)
    throw new ApiError(response.status, "Stream offline");
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    while (!signal.aborted) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer = (buffer + value).replaceAll("\r\n", "\n");
      const frames = buffer.split("\n\n");
      buffer = frames.pop() ?? "";
      for (const frame of frames) {
        const event = /^event: *(\w+)/m.exec(frame)?.[1];
        if (event) receive(event);
      }
    }
  } finally {
    await reader.cancel();
  }
}
