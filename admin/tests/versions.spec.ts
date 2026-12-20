import { expect, test } from "@playwright/test";

test("版本配置、分版本请求保留与重放新增和替换", async ({ page, request }) => {
  const password = process.env.AB_ADMIN_PASSWORD;
  if (!password) throw new Error("AB_ADMIN_PASSWORD is required");
  const failures: string[] = [];
  page.on("pageerror", error => failures.push(error.message));
  const login = await request.post("/login", {
    data: { username: "admin", password }
  });
  const headers = {
    authorization: `Bearer ${(await login.json()).data.accessToken}`
  };
  await page.goto("/");
  await page.getByLabel("密码", { exact: true }).fill(password);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page).toHaveURL(/#\/welcome/);
  await page.getByText("版本配置", { exact: true }).first().click();
  await page.getByRole("button", { name: "新增", exact: true }).click();
  const create = page.getByRole("dialog", {
    name: "新增版本配置",
    exact: true
  });
  await create.getByLabel("名称", { exact: true }).fill("版本范围");
  await create.getByText("版本范围", { exact: true }).click();
  await create.getByLabel("最低版本", { exact: true }).fill("26.9");
  await create.getByLabel("最高版本", { exact: true }).fill("26.11");
  await create.getByRole("button", { name: "保存", exact: true }).click();
  await expect(create).not.toBeVisible();
  await page.getByRole("button", { name: "新增", exact: true }).click();
  await create.getByLabel("名称", { exact: true }).fill("指定版本");
  await create.getByLabel("版本", { exact: true }).fill("26.10");
  const configuration = await (
    await request.get("/api/config", { headers })
  ).json();
  configuration.feature_gates["101"].value = false;
  configuration.dynamic_configs["202"].value.ratio = 0.4;
  const editor = create.locator('[aria-label="版本配置 JSON"]');
  await editor.click();
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.insertText(JSON.stringify(configuration, null, 2));
  await create.getByRole("button", { name: "保存", exact: true }).click();
  await expect(create).not.toBeVisible();
  const profiles = (
    await (await request.get("/api/version-configs", { headers })).json()
  ).items;
  expect(
    profiles
      .filter((row: any) => row.version !== "26.1212.5555")
      .map((row: any) => row.name)
  ).toEqual(["指定版本", "版本范围"]);
  const exactId = profiles.find((row: any) => row.name === "指定版本").id;
  for (let index = 0; index < 12; index++) {
    for (const version of ["26.9", "26.10", "26.12"]) {
      const response = await request.post("/v1/initialize", {
        data: { user: { appVersion: version, custom: { index } } }
      });
      expect(response.ok()).toBe(true);
      if (version === "26.10")
        expect(response.headers()["x-ab-config-profile"]).toBe(exactId);
    }
  }
  await page.getByText("请求记录", { exact: true }).first().click();
  const retention = page.getByRole("spinbutton", {
    name: "每个版本保留",
    exact: true
  });
  await retention.fill("3");
  await retention.press("Tab");
  await expect
    .poll(
      async () =>
        (
          await (
            await request.get("/api/request-retention", { headers })
          ).json()
        ).perVersion
    )
    .toBe(3);
  await page
    .locator(".el-table__row")
    .filter({ hasText: /^26\.10/ })
    .getByRole("button", { name: "查看请求", exact: true })
    .click();
  await expect(page.locator(".el-table__body .el-table__row")).toHaveCount(3);
  await page
    .getByRole("button", { name: "解密内容", exact: true })
    .first()
    .click();
  await expect(page.locator('[aria-label="解密后的客户端请求"]')).toContainText(
    "26.10"
  );
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "详情", exact: true }).first().click();
  await page.getByRole("tab", { name: "返回配置", exact: true }).click();
  const original = page.locator('[aria-label="客户端返回配置"]');
  await expect(original).toContainText("0.4");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "重发", exact: true }).first().click();
  const replay = page.getByRole("dialog", { name: "重发请求", exact: true });
  await replay.getByText("新增版本配置", { exact: true }).click();
  await replay.getByLabel("版本", { exact: true }).fill("26.12");
  await replay.getByLabel("名称", { exact: true }).fill("重放新增");
  await replay.getByRole("button", { name: "重发", exact: true }).click();
  await expect(replay).not.toBeVisible();
  await expect(page.getByText("已新增版本配置", { exact: true })).toBeVisible();
  await expect(
    page.getByRole("dialog", { name: /配置差异/ })
  ).not.toBeVisible();
  const added = (
    await (await request.get("/api/version-configs", { headers })).json()
  ).items;
  expect(added.find((row: any) => row.name === "重放新增").version).toBe(
    "26.12"
  );
  await page.getByRole("button", { name: "重发", exact: true }).first().click();
  await replay.getByRole("button", { name: "重发", exact: true }).click();
  const diff = page.getByRole("dialog", {
    name: "配置差异 · 指定版本",
    exact: true
  });
  await expect(diff).toBeVisible();
  const key = diff
    .locator('.json-key[data-json-path=\'["value","ratio"]\']')
    .last();
  await key.hover();
  await expect(page.locator(".cm-tooltip-hover")).toContainText("0.8");
  await page.screenshot({
    path: "../.scratch/version-diff.png",
    fullPage: true,
    animations: "disabled"
  });
  await diff.getByRole("button", { name: "全部采用云端", exact: true }).click();
  await diff.getByRole("button", { name: "确认采用", exact: true }).click();
  await expect(diff).not.toBeVisible();
  const updated = await (
    await request.get(`/api/version-configs/${exactId}`, { headers })
  ).json();
  expect(updated.config.dynamic_configs["202"].value.ratio).toBe(0.8);
  await page.getByRole("button", { name: "详情", exact: true }).first().click();
  await page.getByRole("tab", { name: "返回配置", exact: true }).click();
  await expect(original).toContainText("0.4");
  await page.getByRole("tab", { name: "重放配置", exact: true }).click();
  await expect(page.locator('[aria-label="重放获取的配置"]')).toContainText(
    "0.8"
  );
  await page.keyboard.press("Escape");
  const requestId = (
    await (await request.get("/api/requests?version=26.10", { headers })).json()
  )[0].id;
  await page
    .locator(".el-table__body .el-table__row")
    .first()
    .getByRole("button", { name: "删除", exact: true })
    .click();
  await page
    .getByRole("dialog", { name: "删除客户端记录", exact: true })
    .getByRole("button", { name: "删除", exact: true })
    .click();
  await expect
    .poll(async () =>
      (await request.get(`/api/requests/${requestId}`, { headers })).status()
    )
    .toBe(404);
  await expect
    .poll(
      async () =>
        (
          await (
            await request.get("/api/requests?version=26.10", { headers })
          ).json()
        ).length
    )
    .toBe(2);
  expect(failures).toEqual([]);
});
