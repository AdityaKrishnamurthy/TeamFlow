import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Locator, type Page } from "@playwright/test";

const MAILPIT_API = process.env.MAILPIT_API_URL ?? "http://localhost:8025/api/v1";

async function assertNoSeriousAxeViolations(page: Page, contextLabel: string) {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa"])
    .analyze();
  const serious = results.violations.filter(
    (v) => v.impact === "serious" || v.impact === "critical",
  );
  expect(
    serious,
    `Axe serious/critical violations on ${contextLabel}: ${JSON.stringify(serious, null, 2)}`,
  ).toEqual([]);
}

async function pollInviteLinkFromMailpit(recipientEmail: string): Promise<string> {
  let invitePath: string | null = null;

  await expect
    .poll(
      async () => {
        const listRes = await fetch(`${MAILPIT_API}/messages`);
        if (!listRes.ok) return null;
        const listJson = (await listRes.json()) as {
          messages?: Array<{ ID: string; To?: Array<{ Address: string }> }>;
        };
        const match = listJson.messages?.find((m) =>
          m.To?.some((addr) => addr.Address.toLowerCase() === recipientEmail.toLowerCase()),
        );
        if (!match) return null;

        const detailRes = await fetch(`${MAILPIT_API}/message/${match.ID}`);
        if (!detailRes.ok) return null;
        const detail = (await detailRes.json()) as { Text?: string; HTML?: string };
        const body = `${detail.Text ?? ""}\n${detail.HTML ?? ""}`;
        const urlMatch = body.match(/https?:\/\/[^\s"<]+\/invite\/[A-Za-z0-9_-]+/);
        if (!urlMatch) return null;
        invitePath = new URL(urlMatch[0]).pathname;
        return invitePath;
      },
      { timeout: 15_000, intervals: [250, 500, 1000] },
    )
    .not.toBeNull();

  if (!invitePath) {
    throw new Error(`Did not find invitation link for ${recipientEmail} in Mailpit`);
  }
  return invitePath;
}

async function dragCardToColumn(page: Page, card: Locator, targetColumn: Locator) {
  const cardBox = await card.boundingBox();
  const colBox = await targetColumn.boundingBox();
  if (!cardBox || !colBox) {
    throw new Error("Missing bounding box for drag operation");
  }
  const startX = cardBox.x + cardBox.width / 2;
  const startY = cardBox.y + cardBox.height / 2;
  const endX = colBox.x + colBox.width / 2;
  const endY = colBox.y + Math.min(colBox.height - 24, 140);

  await page.mouse.move(startX, startY);
  await page.mouse.down();
  await page.mouse.move(startX + 12, startY + 8, { steps: 4 });
  await page.mouse.move(endX, endY, { steps: 12 });
  await page.mouse.up();
}

test("two browser contexts collaborate across invite email, live WS moves, drawer comments, and pass axe checks", async ({
  browser,
}) => {
  const uid = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
  const ownerEmail = `e2e-owner-${uid}@example.com`;
  const memberEmail = `e2e-member-${uid}@example.com`;
  const password = "StrongPassword123!";

  const ownerCtx = await browser.newContext();
  const memberCtx = await browser.newContext();
  const ownerPage = await ownerCtx.newPage();
  const memberPage = await memberCtx.newPage();

  try {
    // 1. Accessibility audit on public landing & login routes
    await ownerPage.goto("/");
    await expect(ownerPage.getByRole("heading", { level: 1 })).toBeVisible();
    await assertNoSeriousAxeViolations(ownerPage, "/");

    await ownerPage.goto("/login");
    await expect(ownerPage.getByLabel("Email")).toBeVisible();
    await assertNoSeriousAxeViolations(ownerPage, "/login");

    // 2. Owner registers, creates project, invites member via real outbox + Mailpit
    await ownerPage.goto("/register");
    await ownerPage.getByLabel("Full name").fill("Owner E2E");
    await ownerPage.getByLabel("Email").fill(ownerEmail);
    await ownerPage.getByLabel("Password").fill(password);
    await ownerPage.getByRole("button", { name: "Create account" }).click();
    await ownerPage.waitForURL("**/projects");
    await assertNoSeriousAxeViolations(ownerPage, "/projects");

    await ownerPage.getByRole("button", { name: "New project" }).click();
    await ownerPage.getByLabel("Project name").fill(`E2E Board ${uid}`);
    await ownerPage.getByRole("button", { name: "Create project" }).click();
    await ownerPage.waitForURL("**/projects/*/board");

    const boardUrl = new URL(ownerPage.url());
    const projectId = boardUrl.pathname.split("/")[2];

    await ownerPage.goto(`/projects/${projectId}/settings`);
    await ownerPage.getByLabel("Teammate email").fill(memberEmail);
    await ownerPage.getByRole("button", { name: "Send invite" }).click();
    await expect(ownerPage.getByText("Invitation created")).toBeVisible();

    const invitePath = await pollInviteLinkFromMailpit(memberEmail);

    await ownerPage.goto(`/projects/${projectId}/board`);
    await expect(ownerPage.getByText("Live", { exact: true })).toBeVisible();
    await assertNoSeriousAxeViolations(ownerPage, "/projects/[id]/board");

    // 3. Member context registers via invite redirect and joins live board
    await memberPage.goto(invitePath);
    await expect(memberPage.getByText(`E2E Board ${uid}`)).toBeVisible();
    await memberPage.getByRole("link", { name: "Create account to accept" }).click();
    await memberPage.getByLabel("Full name").fill("Member E2E");
    await memberPage.getByLabel("Email").fill(memberEmail);
    await memberPage.getByLabel("Password").fill(password);
    await memberPage.getByRole("button", { name: "Create account" }).click();

    await memberPage.waitForURL(`**${invitePath}`);
    await memberPage.getByRole("button", { name: /Accept invitation/i }).click();
    await memberPage.waitForURL(`**/projects/${projectId}/board`);
    await expect(memberPage.getByText("Live", { exact: true })).toBeVisible();

    // 4. Owner creates a task; Member context receives it in real time via WebSocket
    const taskTitle = `Sync card ${uid}`;
    await ownerPage.getByRole("button", { name: "New task" }).click();
    await ownerPage.getByLabel("Title").fill(taskTitle);
    await ownerPage.getByRole("button", { name: "Create task" }).click();

    const memberTodoCol = memberPage.getByTestId("kanban-column-todo");
    const memberCard = memberTodoCol.locator("[data-task-id]", { hasText: taskTitle });
    await expect(memberCard).toBeVisible();

    // 5. Member drags card from To Do to In Progress; Owner sees move in real time
    const memberInProgressCol = memberPage.getByTestId("kanban-column-in_progress");
    await dragCardToColumn(memberPage, memberCard, memberInProgressCol);

    const ownerInProgressCol = ownerPage.getByTestId("kanban-column-in_progress");
    const ownerMovedCard = ownerInProgressCol.locator("[data-task-id]", { hasText: taskTitle });
    await expect(ownerMovedCard).toBeVisible();

    // 6. Owner opens task drawer, adds comment, searches board URL filter
    await ownerMovedCard.click();
    await expect(ownerPage.getByPlaceholder("Write a comment...")).toBeVisible();
    await ownerPage.getByPlaceholder("Write a comment...").fill("Verified across two contexts");
    await ownerPage.getByRole("button", { name: "Post comment" }).click();
    await expect(ownerPage.getByText("Verified across two contexts")).toBeVisible();
  } finally {
    await ownerCtx.close();
    await memberCtx.close();
  }
});
