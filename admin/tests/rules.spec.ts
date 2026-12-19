import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";

test("版本内规则管理、分页、已解析筛选和 HAR 导出", async ({
  page,
  request
}) => {
  const password = process.env.AB_ADMIN_PASSWORD;
  if (!password) throw new Error("AB_ADMIN_PASSWORD is required");
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  const login = await request.post("/login", {
    data: { username: "admin", password }
  });
  const headers = {
    authorization: `Bearer ${(await login.json()).data.accessToken}`
  };
  const listing = await (
    await request.get("/api/version-configs", { headers })
  ).json();
  const currentId = listing.currentProfileId;
  const config = await (
    await request.get("/api/config", {
      headers,
      params: { profileId: currentId }
    })
  ).json();
  const currentGate = config.feature_gates["101"].value;
  for (let index = 0; index < 15; index++)
    config.feature_gates[`test-${index}`] = { value: false };
  const added = await request.post("/api/version-configs", {
    headers,
    data: { name: "规则测试", version: "29", config }
  });
  expect(added.ok()).toBe(true);
  const profileId = (await added.json()).id;
  await request.post("/v1/initialize", {
    data: { user: { appVersion: "29" } }
  });
  await page.goto("/");
  await page.getByLabel("密码", { exact: true }).fill(password);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page).toHaveURL(/#\/welcome/);
  await expect(
    page.getByRole("button", { name: "导入 HAR", exact: true })
  ).toHaveCount(0);
  await page
    .locator(".el-table__row")
    .filter({ hasText: /^29/ })
    .getByRole("button", { name: "查看请求", exact: true })
    .click();
  const downloadEvent = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出 HAR", exact: true }).click();
  const downloaded = await downloadEvent;
  expect(downloaded.suggestedFilename()).toBe("client-requests.har");
  const path = await downloaded.path();
  if (!path) throw new Error("HAR download is missing");
  const archive = JSON.parse(await readFile(path, "utf8"));
  expect(archive.log.entries.length).toBe(1);
  expect(
    JSON.parse(archive.log.entries[0].request.postData.text).user.appVersion
  ).toBe("29");
  await page.getByText("版本配置", { exact: true }).first().click();
  const row = page.locator(".el-table__row").filter({ hasText: "规则测试" });
  await row.getByRole("button", { name: "云控规则", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`profile=${profileId}`));
  await expect(
    page
      .locator(".filters")
      .getByRole("button", { name: "编辑 JSON", exact: true })
  ).toBeVisible();
  await expect(
    page
      .locator(".el-table__row")
      .getByRole("button", { name: "编辑 JSON", exact: true })
  ).toHaveCount(0);
  await page.locator(".el-pagination .el-select").click();
  await page.getByRole("option", { name: "10条/页", exact: true }).click();
  await expect(page.locator(".el-table__body .el-table__row")).toHaveCount(10);
  await page.reload();
  await expect(page.locator(".el-table__body .el-table__row")).toHaveCount(10);
  await page
    .getByRole("checkbox", { name: "已解析", exact: true })
    .locator("..")
    .click();
  const parsed = await (
    await request.get("/api/rules", {
      headers,
      params: { profileId, parsed: true }
    })
  ).json();
  expect(parsed.total).toBeGreaterThan(0);
  expect(
    parsed.items.every((item: any) => item.confidence !== "unresolved")
  ).toBe(true);
  await expect(page.locator(".el-table__body .el-table__row")).toHaveCount(
    parsed.total
  );
  await page
    .getByRole("checkbox", { name: "已解析", exact: true })
    .locator("..")
    .click();
  await page.getByRole("button", { name: "编辑 JSON", exact: true }).click();
  const editor = page.locator('[aria-label="云控配置 JSON 编辑器"]');
  const document = (
    await (
      await request.get("/api/config/json", { headers, params: { profileId } })
    ).json()
  ).document;
  document.feature_gates["101"].value = !currentGate;
  await editor.click();
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.insertText(JSON.stringify(document, null, 2));
  await page.getByRole("button", { name: "保存 JSON", exact: true }).click();
  await expect
    .poll(
      async () =>
        (
          await (
            await request.get("/api/config", { headers, params: { profileId } })
          ).json()
        ).feature_gates["101"].value
    )
    .toBe(!currentGate);
  expect(
    (
      await (
        await request.get("/api/config", {
          headers,
          params: { profileId: currentId }
        })
      ).json()
    ).feature_gates["101"].value
  ).toBe(currentGate);
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "返回版本配置", exact: true }).click();
  await expect(page).toHaveURL(/#\/versions$/);
  await page
    .locator(".el-table__row")
    .filter({ hasText: "规则测试" })
    .getByRole("button", { name: "删除", exact: true })
    .click();
  await expect(
    page.locator(".el-table__row").filter({ hasText: "规则测试" })
  ).toHaveCount(0);
  expect(errors).toEqual([]);
});
