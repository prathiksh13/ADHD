import { expect, test } from "@playwright/test";

const routes = [
  "/participant/activities",
  "/participant/activities/history",
  "/participant/progress",
  "/participant/sessions",
  "/participant/upload",
  "/participant/ai-buddy",
  "/participant/data",
  "/participant/settings",
  "/participant",
];

test("navigation timing audit", async ({ page }) => {
  test.setTimeout(180_000);
  const host = process.env.FIREBASE_AUTH_EMULATOR_HOST ?? "127.0.0.1:9699";
  const email = `perf-${Date.now()}@example.test`;
  const password = "synthetic-password-123";
  const signup = await fetch(
    `http://${host}/identitytoolkit.googleapis.com/v1/accounts:signUp?key=fake-api-key`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password, returnSecureToken: true }),
    },
  );
  expect(signup.ok).toBe(true);

  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL(/\/participant/, { timeout: 30_000 });
  await page.waitForTimeout(2_000);

  const timings: unknown[] = [];

  for (const route of routes) {
    const requests: Array<{ url: string; type: string; ms: number }> = [];
    const requestStarted = new Map<string, number>();
    const onRequest = (request: import("@playwright/test").Request) => {
      if (request.resourceType() === "script" || request.url().includes("_rsc=")) {
        requestStarted.set(request.url(), Date.now());
        requests.push({ url: request.url(), type: request.resourceType(), ms: -1 });
      }
    };
    const onFinished = (request: import("@playwright/test").Request) => {
      const started = requestStarted.get(request.url());
      if (started === undefined) return;
      const entry = requests.find((item) => item.url === request.url() && item.ms === -1);
      if (entry) entry.ms = Date.now() - started;
    };
    page.on("request", onRequest);
    page.on("requestfinished", onFinished);
    page.on("requestfailed", onFinished);

    const link = page.locator(`a[href="${route}"]`).first();
    await link.hover();
    await page.waitForTimeout(250);
    const start = Date.now();
    await link.click();
    await page.waitForURL(`**${route}`, { timeout: 30_000 });
    const urlMs = Date.now() - start;
    await page
      .waitForFunction(
        () => {
          const main = document.querySelector("main");
          return Boolean(main && main.textContent && main.textContent.trim().length > 40);
        },
        undefined,
        { timeout: 30_000 },
      )
      .catch(() => undefined);
    const contentMs = Date.now() - start;

    page.off("request", onRequest);
    page.off("requestfinished", onFinished);
    page.off("requestfailed", onFinished);

    timings.push({
      route,
      urlMs,
      contentMs,
      scripts: requests.filter((item) => item.type === "script").length,
      rsc: requests.filter((item) => item.url.includes("_rsc=")).length,
      slowest: requests
        .filter((item) => item.ms >= 0)
        .sort((left, right) => right.ms - left.ms)
        .slice(0, 4),
    });
  }

  console.log(`NAV_TIMINGS ${JSON.stringify(timings)}`);
});
