import { test, expect } from "@playwright/test";
import { mkdirSync } from "node:fs";
for (const [width, height] of [
  [1440, 900],
  [1280, 800],
  [375, 812],
]) {
  test("Control plane at " + width, async ({ page }) => {
    await page.setViewportSize({ width, height });
    const issues: string[] = [];
    page.on("pageerror", (e) => issues.push(e.message));
    page.on("console", (m) => {
      if (m.type() === "error" || m.type() === "warning") issues.push(m.text());
    });
    const dir = "captures/" + width;
    mkdirSync(dir, { recursive: true });
    const button = (name: string) =>
      page.getByRole("button", { name, exact: true }).first();
    async function go(name: string) {
      if (width < 900) await button("Navigation").click();
      await page.getByRole("link", { name, exact: true }).click();
      await expect(
        page.getByRole("heading", { name, exact: true }),
      ).toBeVisible();
    }
    async function snap(name: string, fullPage = true) {
      await page.evaluate(() => document.fonts.ready);
      await page.evaluate(() => window.scrollTo(0, 0));
      await expect
        .poll(() =>
          page.evaluate(
            () => document.documentElement.scrollWidth - innerWidth,
          ),
        )
        .toBeLessThanOrEqual(0);
      const lowContrast = await page.evaluate(() => {
        const rgb = (color: string) =>
          color.match(/[\d.]+/g)?.map(Number) ?? [];
        const luminance = (color: number[]) =>
          color.slice(0, 3).reduce((total, value, i) => {
            const v = value / 255;
            return (
              total +
              [0.2126, 0.7152, 0.0722][i] *
                (v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4))
            );
          }, 0);
        const violations: string[] = [];
        for (const node of document.querySelectorAll<HTMLElement>("body *")) {
          if (
            !(node instanceof HTMLElement) ||
            !node.getClientRects().length ||
            !Array.from(node.childNodes).some(
              (n) => n.nodeType === 3 && n.textContent?.trim(),
            )
          )
            continue;
          const fg = luminance(rgb(getComputedStyle(node).color));
          let bg = [255, 255, 255];
          const layers = [];
          for (let el: HTMLElement | null = node; el; el = el.parentElement)
            layers.unshift(rgb(getComputedStyle(el).backgroundColor));
          for (const layer of layers) {
            const a = layer[3] ?? 1;
            bg = bg.map((v, i) => v * (1 - a) + layer[i] * a);
          }
          const b = luminance(bg);
          if ((Math.max(fg, b) + 0.05) / (Math.min(fg, b) + 0.05) < 4.5)
            violations.push(node.textContent?.slice(0, 40) ?? "");
        }
        return violations;
      });
      expect(lowContrast).toEqual([]);
      await page.screenshot({
        path: dir + "/" + name + ".png",
        fullPage,
        animations: "disabled",
      });
    }
    await page.goto("/");
    await expect(page.getByText("Spectrum snapshot")).toBeVisible();
    await page
      .getByLabel("Trigger scenario")
      .selectOption("Neighbor AP Congestion");
    await expect(
      page.getByText(/Neighbor AP Congestion ·/).first(),
    ).toBeVisible();
    await button("Inspect prediction").click();
    await expect(page.getByText(/bluetooth .*%/).first()).toBeVisible();
    await snap("overview");
    await button("Explain Chain").click();
    await expect(page.getByText("Causal metric chain")).toBeVisible();
    await snap("chain", false);
    await button("Close chain").click();
    await go("Sensing & ML");
    await expect(page.getByText("9/9 passed")).toBeVisible();
    await snap("sensing");
    await go("A/B & Replay");
    const toggle = page.getByRole("switch");
    if (await toggle.isChecked()) await toggle.click();
    await expect(toggle).not.toBeChecked();
    await go("Planner & Audit");
    await page.getByLabel("Emergency change").check();
    await button("Dry Run").click();
    await expect(button("Commit (Twin)")).toBeEnabled();
    await page.locator("summary").first().click();
    await snap("dry-run");
    await button("Commit (Twin)").click();
    await button("Confirm commit").click();
    await expect(button("Rollback")).toBeEnabled();
    await snap("commit");
    await button("Rollback").click();
    await button("Confirm rollback").click();
    await expect(
      page.getByText("Rollback executed and audited."),
    ).toBeVisible();
    await expect(page.getByText("SHA-256 · Verified")).toBeVisible();
    await expect(button("Rollback")).toHaveCount(0);
    await expect(
      page.getByText("rolled_back", { exact: true }).first(),
    ).toBeVisible();
    await snap("rollback");
    await go("BO & Graph");
    await button("Run optimization").click();
    await expect(page.getByText("Convergence")).toBeVisible();
    await button("Select AP_002_Floor1").click();
    await expect(button("Select AP_002_Floor1")).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await snap("optimization");
    await go("A/B & Replay");
    await toggle.click();
    await expect(toggle).toBeChecked();
    await page.getByLabel("Hours").fill("2");
    const accepted = page.waitForResponse((r) =>
      r.url().endsWith("/replay/run"),
    );
    await button("Launch replay").click();
    expect((await accepted).status()).toBe(202);
    await expect(page.getByText("Baseline vs policy")).toBeVisible({
      timeout: 30000,
    });
    await button("Edit YAML").click();
    await expect(page.getByLabel("Policy YAML")).toBeVisible();
    await button("Cancel").click();
    await snap("experiments");
    await go("Client View & Fleet");
    await button("AP_002_Floor1").click();
    await expect(page.getByText(/No PII/)).toBeVisible();
    await snap("fleet");
    if (width < 900) {
      await button("Radio inspector").click();
      await expect(button("Trigger Step")).toBeVisible();
      await snap("inspector", false);
    }
    expect(issues).toEqual([]);
  });
}
