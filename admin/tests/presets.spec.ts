import { expect, test } from "@playwright/test";

test("预设规则支持分组管理和版本规则多选", async ({ page, request }) => {
  const password = process.env.AB_ADMIN_PASSWORD;
  if (!password) throw new Error("AB_ADMIN_PASSWORD is required");
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  const login = await request.post("/login", {
    data: { username: "admin", password }
  });
  const headers = {
    authorization: "Bearer " + (await login.json()).data.accessToken
  };
  await page.goto("/");
  await page.getByLabel("密码", { exact: true }).fill(password);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page).toHaveURL(/#\/welcome/);
  await page.getByText("预设规则", { exact: true }).first().click();
  await expect(page.getByText("云端规则", { exact: true })).toBeVisible();
  const builtins = await (
    await request.get("/api/presets", { headers })
  ).json();
  expect(builtins.cloud.map((group: any) => group.name)).toEqual([
    "禁用上报",
    "启用测试功能",
    "禁用更新",
    "禁用负优化"
  ]);
  const featureKey = "rule:dynamic_configs:145031277";

  await page.getByText("版本配置", { exact: true }).first().click();
  const profileRow = page
    .locator(".el-table__row")
    .filter({ hasText: "UI test" });
  await profileRow
    .getByRole("button", { name: "云控规则", exact: true })
    .click();
  await page.getByPlaceholder("搜索 ID、功能或参数").fill("145031277");
  await page.getByRole("button", { name: "搜索", exact: true }).click();
  const rule = page.locator(".el-table__body .el-table__row").filter({
    hasText: "145031277"
  });
  await rule.locator(".el-checkbox__input").click();
  await page.getByRole("button", { name: "分组 (1)", exact: true }).click();
  const groupDialog = page.getByRole("dialog", {
    name: "预设分组",
    exact: true
  });
  const groupName = `UI 测试分组 ${Date.now()}`;
  await groupDialog
    .getByRole("radio", { name: "新建分组", exact: true })
    .click();
  await groupDialog.getByLabel("分组名称", { exact: true }).fill(groupName);
  await groupDialog.getByRole("button", { name: "保存", exact: true }).click();
  await expect(groupDialog).not.toBeVisible();
  const grouped = await (await request.get("/api/presets", { headers })).json();
  expect(
    grouped.local.find((group: any) => group.name === groupName).items[0]
      .feature
  ).toBe(featureKey);

  await page.getByText("预设规则", { exact: true }).first().click();
  await page.getByRole("radio", { name: "本地规则", exact: true }).click();
  await expect(page.getByText(groupName, { exact: true })).toBeVisible();

  expect(errors).toEqual([]);
});
