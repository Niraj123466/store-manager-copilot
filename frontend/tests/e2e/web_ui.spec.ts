import { expect, test } from "@playwright/test";

test.describe("Store Manager Copilot Web UI", () => {
  test("insights query renders reply without action preview", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Store Manager Copilot" })).toBeVisible();

    const input = page.locator(".chat-input");
    await input.fill("How did yesterday's sales compare with target?");
    await page.locator(".btn-send").click();

    await expect(page.locator(".msg-assistant").last()).toContainText("Net Sales");
    await expect(page.locator(".preview-card")).toHaveCount(0);
  });

  test("preview -> approve -> reference_id retrieval", async ({ page, request }) => {
    await page.goto("/");
    const input = page.locator(".chat-input");
    await input.fill("replenish SKU-001 12");
    await page.locator(".btn-send").click();

    const preview = page.locator(".preview-card").last();
    await expect(preview).toBeVisible();
    await expect(preview).toContainText("Status: pending");

    await preview.getByRole("button", { name: "Approve" }).click();

    const refBadge = preview.getByTestId("reference-id-result");
    await expect(refBadge).toBeVisible();
    const refText = (await refBadge.innerText()).replace("Reference ID:", "").trim();
    expect(refText.length).toBeGreaterThan(0);

    const loginResp = await request.post("http://127.0.0.1:8000/api/auth/login", { data: {} });
    expect(loginResp.status()).toBe(200);
    const { access_token } = await loginResp.json();
    const recordResp = await request.get(`http://127.0.0.1:8000/api/records/${refText}`, {
      headers: { Authorization: `Bearer ${access_token}` },
    });
    expect(recordResp.status()).toBe(200);
    const recordJson = await recordResp.json();
    expect(recordJson.store_id).toBe("STORE-001");
  });

  test("preview -> reject cancels execution without reference_id", async ({ page }) => {
    await page.goto("/");
    const input = page.locator(".chat-input");
    await input.fill("replenish SKU-002 8");
    await page.locator(".btn-send").click();

    const preview = page.locator(".preview-card").last();
    await expect(preview).toBeVisible();
    await preview.getByRole("button", { name: "Reject" }).click();

    await expect(preview).toContainText("Status: rejected");
    await expect(preview.getByTestId("reference-id-result")).toHaveCount(0);
    await expect(preview.getByRole("button", { name: "Approve" })).toHaveCount(0);
  });
});
