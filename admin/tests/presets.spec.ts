import { expect, test } from "@playwright/test";

test("预设规则支持新增、编辑与恢复默认", async ({ page, request }) => {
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

  const create = page.getByRole("dialog", { name: "新增预设", exact: true });
  await page.getByRole("button", { name: "新增", exact: true }).click();
  const feature = page.getByRole("combobox", { name: "功能", exact: true });
  await feature.fill("Codex 记忆与功能覆盖");
  await page.getByRole("option", { name: /145031277/ }).click();
  const editor = create.locator('[aria-label="预设内容 JSON"]');
  await editor.click();
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.insertText('{"enabled":true,"ratio":0.75}');
  await create.getByRole("button", { name: "保存", exact: true }).click();
  await expect(create).not.toBeVisible();
  const featureKey = "version:26.1218.91558:dynamic_configs:145031277";
  await expect(
    page.locator(".el-table__body").getByText(featureKey)
  ).toBeVisible();
  const saved = await (await request.get("/api/presets", { headers })).json();
  expect(
    saved.versions
      .flatMap((version: any) => version.features)
      .find((group: any) => group.feature === featureKey).value
  ).toEqual({
    enabled: true,
    ratio: 0.75
  });
  const addedRow = page.locator(".el-table__body .el-table__row").filter({
    hasText: featureKey
  });
  await addedRow.getByRole("button", { name: "编辑", exact: true }).click();
  const edit = page.getByRole("dialog", { name: "编辑预设", exact: true });
  await edit.locator('[aria-label="预设内容 JSON"]').click();
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.insertText('{"enabled":false,"ratio":0.9}');
  await edit.getByRole("button", { name: "保存", exact: true }).click();
  await expect(edit).not.toBeVisible();
  const updated = await (await request.get("/api/presets", { headers })).json();
  expect(
    updated.versions
      .flatMap((version: any) => version.features)
      .find((group: any) => group.feature === featureKey).value
  ).toEqual({
    enabled: false,
    ratio: 0.9
  });
  await addedRow.getByRole("button", { name: "移除", exact: true }).click();
  await expect(
    page.locator(".el-table__body").getByText(featureKey)
  ).toHaveCount(0);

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
  const add = rule.getByRole("button", { name: "加入预设", exact: true });
  await expect(add).toBeEnabled();
  await add.click();
  await expect(page.getByText("已加入预设", { exact: true })).toBeVisible();
  const direct = await (await request.get("/api/presets", { headers })).json();
  expect(
    direct.versions
      .flatMap((version: any) => version.features)
      .find((group: any) => group.feature === featureKey).value
  ).toEqual({ enabled: false, ratio: 0.25 });

  expect(errors).toEqual([]);
});
