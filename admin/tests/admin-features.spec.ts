import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";

test("版本 JSON 导入导出、稳定刷新、错误详情和 CA 确认", async ({
  page,
  request
}) => {
  const password = process.env.AB_ADMIN_PASSWORD;
  if (!password) throw new Error("AB_ADMIN_PASSWORD is required");
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto("/");
  await page.getByLabel("密码", { exact: true }).fill(password);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page).toHaveURL(/#\/welcome/);
  const cookie = (await page.context().cookies()).find(
    item => item.name === "authorized-token"
  );
  const headers = {
    authorization: `Bearer ${JSON.parse(decodeURIComponent(cookie!.value)).accessToken}`
  };
  const versions = await (
    await request.get("/api/request-versions", { headers })
  ).json();
  await expect(page.getByText("最后收到时间", { exact: true })).toBeVisible();
  await expect(
    page.getByRole("button", { name: "查看请求", exact: true })
  ).toHaveCount(versions.items.length);
  await page
    .getByRole("button", { name: "查看请求", exact: true })
    .first()
    .click();
  await page
    .getByRole("button", { name: "解密内容", exact: true })
    .first()
    .click();
  const drawer = page.getByRole("dialog", { name: "请求详情", exact: true });
  await expect(
    drawer.locator('[aria-label="解密后的客户端请求"]')
  ).toBeVisible();
  const dimensions = await drawer
    .locator(".json-editor")
    .first()
    .evaluate(element => {
      const rect = element.getBoundingClientRect();
      const body = element.closest(".el-drawer__body")!.getBoundingClientRect();
      return {
        width: rect.width,
        height: rect.height,
        bottom: rect.bottom,
        bodyBottom: body.bottom
      };
    });
  expect(dimensions.width).toBeGreaterThan(600);
  expect(dimensions.height).toBeGreaterThan(500);
  expect(dimensions.bottom).toBeLessThanOrEqual(dimensions.bodyBottom + 1);
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "重发", exact: true }).first().click();
  const replay = page.getByRole("dialog", { name: "重发请求", exact: true });
  await replay
    .getByLabel("代理地址", { exact: true })
    .fill("http://127.0.0.1:45678");
  await page.waitForTimeout(5500);
  await expect(replay).toBeVisible();
  await expect(replay.getByLabel("代理地址", { exact: true })).toHaveValue(
    "http://127.0.0.1:45678"
  );
  await expect(page.locator(".el-table .el-loading-mask")).toHaveCount(0);
  await page.route("**/api/requests/*/replay", route =>
    route.fulfill({
      status: 502,
      json: {
        detail: {
          message: "连接代理失败",
          method: "POST",
          url: "https://ab.chatgpt.com/v1/initialize",
          proxy: "http://127.0.0.1:45678",
          stage: "proxy_connect",
          connectAddress: "127.0.0.1:45678",
          elapsedMs: 20,
          timeoutSeconds: 30,
          causes: [
            {
              type: "ConnectionRefusedError",
              message: "Connection refused",
              errno: 111
            }
          ]
        }
      }
    })
  );
  await replay.getByRole("button", { name: "重发", exact: true }).click();
  const failure = page.getByRole("dialog", { name: "失败详情", exact: true });
  await expect(failure).toContainText("失败阶段：连接代理");
  await expect(failure).toContainText("errno=111");
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await page.unroute("**/api/requests/*/replay");
  await page.getByText("版本配置", { exact: true }).first().click();
  const listing = await (
    await request.get("/api/version-configs", { headers })
  ).json();
  const profile = await (
    await request.get(`/api/version-configs/${listing.items[0].id}`, {
      headers
    })
  ).json();
  const downloadSingle = page.waitForEvent("download");
  await page
    .getByRole("button", { name: "导出 JSON", exact: true })
    .first()
    .click();
  const single = JSON.parse(
    await readFile((await (await downloadSingle).path())!, "utf8")
  );
  expect(single.profiles).toHaveLength(1);
  expect(single.profiles[0].config).toEqual(profile.config);
  expect(single.profiles[0].overrides).toEqual(profile.overrides ?? []);
  const downloadAll = page.waitForEvent("download");
  await page
    .getByRole("button", { name: "导出全部 JSON", exact: true })
    .click();
  const all = JSON.parse(
    await readFile((await (await downloadAll).path())!, "utf8")
  );
  expect(all.profiles).toHaveLength(listing.items.length);
  expect(all.schemaVersion).toBe(1);
  const document = {
    ...single,
    profiles: [
      {
        ...single.profiles[0],
        name: "导入测试版本",
        version: "70.123",
        minVersion: "",
        maxVersion: ""
      }
    ]
  };
  document.profiles[0].config.dynamic_configs["202"].value.preciseNumber = 0;
  let releaseStale!: () => void;
  let staleReady!: () => void;
  let staleCompleted!: () => void;
  const staleGate = new Promise<void>(resolve => {
    releaseStale = resolve;
  });
  const ready = new Promise<void>(resolve => {
    staleReady = resolve;
  });
  const completed = new Promise<void>(resolve => {
    staleCompleted = resolve;
  });
  let captured = false;
  const staleHandler = async (route: any) => {
    if (captured) {
      await route.continue();
      return;
    }
    captured = true;
    const response = await route.fetch();
    staleReady();
    await staleGate;
    await route.fulfill({ response });
    staleCompleted();
  };
  await page.route("**/api/version-configs", staleHandler);
  await page.getByRole("button", { name: "刷新", exact: true }).click();
  await ready;
  await page.locator('input[type="file"]').setInputFiles({
    name: "version.json",
    mimeType: "application/json",
    buffer: Buffer.from(
      JSON.stringify(document).replace(
        '"preciseNumber":0',
        '"preciseNumber":9007199254740993'
      )
    )
  });
  const importing = page.getByRole("dialog", {
    name: "导入版本配置",
    exact: true
  });
  await expect(
    importing.locator('[aria-label="导入版本配置 JSON"]')
  ).toContainText("70.123");
  await importing.getByRole("button", { name: "导入", exact: true }).click();
  await expect(importing).not.toBeVisible();
  const added = (
    await (await request.get("/api/version-configs", { headers })).json()
  ).items.find((row: any) => row.version === "70.123");
  expect(added).toBeTruthy();
  expect(
    await (
      await request.get(`/api/version-configs/${added.id}`, { headers })
    ).text()
  ).toContain('"preciseNumber":9007199254740993');
  releaseStale();
  await completed;
  await page.unroute("**/api/version-configs", staleHandler);
  await expect(
    page.locator(".el-table__row").filter({ hasText: "导入测试版本" })
  ).toHaveCount(1);
  try {
    document.profiles[0].config.feature_gates["101"].value = true;
    await page.locator('input[type="file"]').setInputFiles({
      name: "replace.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(document))
    });
    await importing.getByText("替换相同版本", { exact: true }).click();
    await importing.getByRole("button", { name: "导入", exact: true }).click();
    await expect(importing).not.toBeVisible();
    const replacement = await (
      await request.get(`/api/version-configs/${added.id}`, { headers })
    ).json();
    expect(replacement.revision).toBe(added.revision + 1);
    expect(replacement.config.feature_gates["101"].value).toBe(true);
    await page
      .locator(".el-table__row")
      .filter({ hasText: "导入测试版本" })
      .getByRole("button", { name: "编辑", exact: true })
      .click();
    const editing = page.getByRole("dialog", {
      name: "编辑版本配置",
      exact: true
    });
    await expect(editing.locator('[aria-label="版本配置 JSON"]')).toBeVisible();
    const bounds = await editing.locator(".json-editor").evaluate(element => {
      const editor = element.getBoundingClientRect();
      const body = element.closest(".el-dialog__body")!.getBoundingClientRect();
      return {
        width: editor.width,
        bodyWidth: body.width,
        height: editor.height,
        bottom: editor.bottom,
        bodyBottom: body.bottom
      };
    });
    expect(bounds.width).toBeGreaterThan(bounds.bodyWidth - 10);
    expect(bounds.height).toBeGreaterThan(300);
    expect(bounds.bottom).toBeLessThanOrEqual(bounds.bodyBottom + 1);
    await page.screenshot({
      path: "../.scratch/version-export-editor.png",
      fullPage: true,
      animations: "disabled"
    });
    await page.keyboard.press("Escape");
  } finally {
    const current = await (
      await request.get(`/api/version-configs/${added.id}`, { headers })
    ).json();
    await request.delete(`/api/version-configs/${added.id}`, {
      headers,
      data: { revision: current.revision }
    });
  }
  await page.getByText("证书", { exact: true }).first().click();
  const before = await (await request.get("/ca.crt")).body();
  let rotations = 0;
  page.on("request", req => {
    if (req.url().endsWith("/api/certificates/regenerate")) rotations++;
  });
  await page.getByRole("button", { name: "重新生成 CA", exact: true }).click();
  await page.getByRole("button", { name: "取消", exact: true }).click();
  expect(rotations).toBe(0);
  expect(await (await request.get("/ca.crt")).body()).toEqual(before);
  await page.getByRole("button", { name: "重新生成 CA", exact: true }).click();
  await page.getByRole("button", { name: "重新生成", exact: true }).click();
  await expect(page.getByText("CA 已重新生成", { exact: true })).toBeVisible();
  expect(rotations).toBe(1);
  expect(await (await request.get("/ca.crt")).body()).not.toEqual(before);
  expect(errors).toEqual([]);
});
