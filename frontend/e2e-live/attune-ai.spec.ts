import { expect, test } from "@playwright/test";

test("public research chat saves only after opt-in and restores account history", async ({ page }) => {
  const host = process.env.FIREBASE_AUTH_EMULATOR_HOST ?? "127.0.0.1:9699";
  const email = `chat-${Date.now()}@example.test`;
  const password = "synthetic-password-123";
  const signup = await fetch(`http://${host}/identitytoolkit.googleapis.com/v1/accounts:signUp?key=fake-api-key`, {
    method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify({email,password,returnSecureToken:true})
  });
  expect(signup.ok).toBe(true);
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name:"Sign in", exact:true }).click();
  await expect(page).toHaveURL(/\/participant/, {timeout:30000});
  await page.goto("/participant/ai-buddy");
  await page.getByLabel("Save new chats to my account").check();
  await expect(page.getByLabel("Save new chats to my account")).toBeChecked();
  await page.getByLabel("Message Attune AI").fill("Do I have ADHD?");
  await page.getByRole("button",{name:"Send message"}).click();
  await expect(page.getByRole("article").getByText(/qualified professional/)).toBeVisible();
  await page.reload();
  await page.getByRole("button",{name:"Do I have ADHD?",exact:true}).click();
  await expect(page.getByRole("article").getByText(/qualified professional/)).toBeVisible();
  await page.getByRole("button",{name:"Rename conversation"}).click();
  await page.getByLabel("Conversation title").fill("Assessment questions");
  await page.getByRole("button",{name:"Save title"}).click();
  await expect(page.getByRole("button",{name:"Assessment questions",exact:true})).toBeVisible();
  await page.getByRole("button",{name:"Delete conversation"}).click();
  await page.getByRole("button",{name:"Delete chat",exact:true}).click();
  await expect(page.getByRole("button",{name:"Assessment questions",exact:true})).toHaveCount(0);
});

test("shows a cited answer to the adult assessment question while cloud history is unavailable", async ({ page }) => {
  test.setTimeout(120000);
  const host = process.env.FIREBASE_AUTH_EMULATOR_HOST ?? "127.0.0.1:9699";
  const email = `chat-answer-${Date.now()}@example.test`;
  const password = "synthetic-password-123";
  const signup = await fetch(`http://${host}/identitytoolkit.googleapis.com/v1/accounts:signUp?key=fake-api-key`, {
    method: "POST", headers: {"Content-Type":"application/json"},
    body: JSON.stringify({ email, password, returnSecureToken: true })
  });
  expect(signup.ok).toBe(true);
  // Only simulate the unavailable optional history service. Generation uses the live API and Groq.
  await page.route("**/api/v1/chat/preferences", route => route.fulfill({
    json: { enabled: false, available: false }
  }));
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", {exact: true}).fill(password);
  await page.getByRole("button", {name:"Sign in", exact:true}).click();
  await expect(page).toHaveURL(/\/participant/, {timeout:30000});
  await page.goto("/participant/ai-buddy");
  await page.getByLabel("Message Attune AI").fill("How is ADHD assessed in adults?");
  const responsePromise = page.waitForResponse(response => response.url().endsWith("/api/v1/chat/stream"));
  await page.getByRole("button", {name:"Send message"}).click();
  await expect(page.getByRole("button", {name:"Stop generation"})).toBeVisible();
  await expect(page.getByRole("article")).toContainText(/assessment|diagnos|interview/i, {timeout:70000});
  await expect(page.getByRole("article").locator("details")).not.toHaveCount(0);
  await expect(page.getByRole("button", {name:"Send message"})).toBeVisible();
  const response = await responsePromise;
  const completedEvent = (await response.text()).split(/\r?\n\r?\n/).find(event => event.startsWith("event: done"));
  expect(completedEvent).toBeDefined();
  const result = JSON.parse(completedEvent!.split(/\r?\n/).find(line => line.startsWith("data: "))!.slice(6));
  expect(result.generation_status).toBe("completed");
});
