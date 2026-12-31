import { it, expect, vi, afterEach } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { api, authenticate } from "./services/api";
import { Classification, Diff, Status } from "./shared";
afterEach(() => {
  vi.unstubAllGlobals();
  authenticate();
});
it("uses header credentials and safely encodes query values", async () => {
  const call = vi.fn().mockResolvedValue(Response.json([]));
  vi.stubGlobal("fetch", call);
  authenticate("sample", true);
  await api.telemetry("AP + 2");
  expect(call.mock.calls[0][0]).toBe(
    "/api/v1/telemetry?ap_id=AP+%2B+2&limit=60",
  );
  expect(call.mock.calls[0][1].headers["X-API-Key"]).toBe("sample");
});
it.each([401, 403, 409, 503])(
  "propagates %s without retrying the mutation",
  async (status) => {
    const call = vi
      .fn()
      .mockResolvedValue(Response.json({ detail: "problem" }, { status }));
    vi.stubGlobal("fetch", call);
    await expect(api.rollback("test")).rejects.toMatchObject({ status });
    expect(call).toHaveBeenCalledOnce();
  },
);
it("keeps failed status, old and new values and missing data explicit", () => {
  const html = renderToStaticMarkup(
    <>
      <Status ok={false} />
      <Diff from="40MHz" to="20MHz" />
      <Classification />
    </>,
  );
  expect(html).toContain("FAIL");
  expect(html).toContain("− 40MHz");
  expect(html).toContain("+ 20MHz");
  expect(html).toContain("unavailable");
});
