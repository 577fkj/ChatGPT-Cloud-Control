import { expect, test } from "@playwright/test";

test("管理后台保存配置、恢复配置并下载证书", async ({ page, request }) => {
  const password = process.env.AB_ADMIN_PASSWORD;
  if (!password) throw new Error("AB_ADMIN_PASSWORD is required");
  const failures: string[] = [];
  page.on("pageerror", error => failures.push(error.message));
  await page.goto("/");
  await page.getByLabel("密码", { exact: true }).fill(password);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page).toHaveURL(/#\/welcome/);
  await expect(page.getByText("每个版本保留", { exact: true })).toBeVisible();
  await expect(page.locator(".counts strong").first()).not.toHaveText("0");
  await expect(page.locator(".el-loading-mask")).toHaveCount(0);
  await page.screenshot({ path: "../.scratch/requests.png", fullPage: true });
  const session = await request.post("/login", {
    data: { username: "admin", password }
  });
  const token = (await session.json()).data.accessToken;
  const headers = { authorization: `Bearer ${token}` };
  const profiles = await (
    await request.get("/api/version-configs", { headers })
  ).json();
  const profileId = profiles.currentProfileId;
  await page.getByText("版本配置", { exact: true }).first().click();
  await page
    .getByRole("button", { name: "云控规则", exact: true })
    .first()
    .click();
  await expect(page).toHaveURL(/#\/versions\?profile=/);
  const response = await request.get("/api/rules", {
    headers,
    params: { section: "feature_gates", limit: 1, profileId }
  });
  const rule = (await response.json()).items[0];
  const toggle = page.getByRole("switch", { name: rule.id, exact: true });
  await expect(toggle.locator("..")).toBeVisible();
  const saved = page.waitForResponse(
    r => r.url().endsWith("/api/overrides") && r.request().method() === "PUT"
  );
  await toggle.locator("..").click();
  expect((await saved).status()).toBe(200);
  const effective = await request.get("/api/config", {
    headers,
    params: { profileId }
  });
  expect((await effective.json()).feature_gates[rule.id].value).toBe(
    !rule.value
  );
  await page
    .getByRole("button", { name: "导出规则 JSON", exact: true })
    .scrollIntoViewIfNeeded();
  await page.screenshot({ path: "../.scratch/rules.png", fullPage: true });
  const restored = page.waitForResponse(
    r => r.url().endsWith("/api/overrides") && r.request().method() === "DELETE"
  );
  await page.getByRole("button", { name: "恢复", exact: true }).first().click();
  expect((await restored).status()).toBe(200);
  expect(
    (
      await (
        await request.get("/api/config", { headers, params: { profileId } })
      ).json()
    ).feature_gates[rule.id].value
  ).toBe(rule.value);
  await page.getByPlaceholder("搜索 ID、名称或参数").fill("memories");
  await page.getByRole("button", { name: "搜索", exact: true }).click();
  const memory = page
    .locator(".el-table__row")
    .filter({ hasText: "3902942138" });
  await expect(memory).toBeVisible();
  await memory.getByRole("button", { name: "配置", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(
    page.getByRole("switch", { name: "memories", exact: true }).locator("..")
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByText("上游设置", { exact: true }).first().click();
  await expect(page.getByLabel("代理地址", { exact: true })).toHaveValue(
    "http://127.0.0.1:7890"
  );
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByText("已保存", { exact: true })).toBeVisible();
  await page.getByText("证书", { exact: true }).first().click();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "下载 CA 证书", exact: true }).click();
  expect((await download).suggestedFilename()).toBe("ab-local-ca.crt");
  await page.evaluate(() => {
    document.cookie = `authorized-token=${encodeURIComponent(JSON.stringify({ accessToken: "expired", refreshToken: "expired", expires: 0 }))}; path=/`;
  });
  await page.getByText("请求记录", { exact: true }).first().click();
  await expect(page).toHaveURL(/#\/login/);
  expect(failures).toEqual([]);
});
