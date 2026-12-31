import { useCallback, useEffect, useEffectEvent, useState } from "react";
import { ApiError, stream } from "./services/api";
export function useRead<T>(
  load: (signal: AbortSignal) => Promise<T>,
  key: string | number,
  tick = 0,
) {
  const read = useEffectEvent(load);
  const [state, set] = useState<{
    key: string | number;
    data?: T;
    error?: Error;
  }>({ key });
  useEffect(() => {
    const ctl = new AbortController();
    read(ctl.signal).then(
      (data) => {
        if (!ctl.signal.aborted) set({ key, data });
      },
      (error) => {
        if (!ctl.signal.aborted)
          set((old) => ({
            key,
            data: old.key === key ? old.data : undefined,
            error,
          }));
      },
    );
    return () => ctl.abort();
  }, [key, tick]);
  return state.key === key ? state : { key };
}
export function useLive(session: number) {
  const [tick, bump] = useState(0),
    [status, set] = useState("Connecting");
  const refresh = useCallback(() => bump((t) => t + 1), []);
  useEffect(() => {
    const ctrl = new AbortController();
    let retry: number,
      poll: number,
      delay = 1000,
      coalesced: number;
    async function connect() {
      try {
        await stream(ctrl.signal, (event) => {
          if (ctrl.signal.aborted) return;
          clearInterval(poll);
          set("SSE Live");
          delay = 1000;
          if (event !== "connected") {
            clearTimeout(coalesced);
            coalesced = window.setTimeout(refresh, 150);
          } else refresh();
        });
      } catch (error) {
        if (ctrl.signal.aborted) return;
        if (error instanceof ApiError && [401, 403].includes(error.status)) {
          set("Sign in required");
          return;
        }
      }
      if (ctrl.signal.aborted) return;
      set("Polling");
      clearInterval(poll);
      poll = window.setInterval(refresh, 5000);
      retry = window.setTimeout(connect, delay);
      delay = Math.min(delay * 2, 30000);
    }
    void connect();
    return () => {
      ctrl.abort();
      clearTimeout(retry);
      clearTimeout(coalesced);
      clearInterval(poll);
    };
  }, [session, refresh]);
  return { status, tick, refresh };
}
export function useAction(refresh?: () => void) {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function run(fn: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await fn();
      refresh?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Request failed");
      if (e instanceof ApiError && e.status === 409) refresh?.();
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}
