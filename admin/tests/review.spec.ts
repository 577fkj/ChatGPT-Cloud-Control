import { expect, test } from "@playwright/test";

test("JSON 编辑、悬停说明和重放差异选择", async ({ page, request }) => {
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
  const profileId = (
    await (await request.get("/api/version-configs", { headers })).json()
  ).currentProfileId;
  await page.getByText("版本配置", { exact: true }).first().click();
  await page
    .getByRole("button", { name: "云控规则", exact: true })
    .first()
    .click();
  await expect(
    page
      .locator(".el-table__row")
      .getByRole("button", { name: "编辑 JSON", exact: true })
  ).toHaveCount(0);
  await page.getByRole("button", { name: "编辑 JSON", exact: true }).click();
  const editor = page.locator('[aria-label="云控配置 JSON 编辑器"]');
  await expect(editor).toBeVisible();
  await expect(page.locator(".el-drawer").last()).toHaveCSS(
    "transform",
    "none"
  );
  const key = editor.locator(
    '.json-key[data-json-path=\'["dynamic_configs","202","value","memories"]\']'
  );
  await key.hover();
  await expect(page.locator(".cm-tooltip-hover")).toContainText(
    "控制本地记忆功能"
  );
  await expect(page.locator(".cm-tooltip-hover")).toContainText("false");
  await page.screenshot({
    path: "../.scratch/json-editor.png",
    fullPage: true,
    animations: "disabled"
  });
  const jsonResponse = await request.get("/api/config/json", {
    headers,
    params: { profileId }
  });
  const document = (await jsonResponse.json()).document;
  document.dynamic_configs["202"].value.memories = true;
  await editor.click();
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.insertText(JSON.stringify(document, null, 2));
  await page.getByRole("button", { name: "保存 JSON", exact: true }).click();
  await expect(page.getByText("JSON 已保存", { exact: true })).toBeVisible();
  expect(
    (
      await (
        await request.get("/api/config", { headers, params: { profileId } })
      ).json()
    ).dynamic_configs["202"].value.memories
  ).toBe(true);
  document.dynamic_configs["202"].value.memories = false;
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
        ).dynamic_configs["202"].value.memories
    )
    .toBe(false);
  expect(
    (
      await (
        await request.get("/api/config", { headers, params: { profileId } })
      ).json()
    ).dynamic_configs["202"].value.memories
  ).toBe(false);
  await editor.click();
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.insertText('{"value":');
  await page.getByRole("button", { name: "保存 JSON", exact: true }).click();
  await expect(page.locator(".json-error")).toContainText("JSON 格式无效");
  await page.getByRole("button", { name: "重新载入", exact: true }).click();
  await expect(page.locator(".json-error")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await page.getByText("请求记录", { exact: true }).first().click();
  await page
    .getByRole("button", { name: "查看请求", exact: true })
    .first()
    .click();
  await page.getByRole("button", { name: "重发", exact: true }).first().click();
  const replayDialog = page.getByRole("dialog", { name: "重发请求" });
  await replayDialog.getByRole("button", { name: "重发", exact: true }).click();
  const diff = page.getByRole("dialog", { name: /配置差异/ });
  await expect(diff).toBeVisible();
  await expect(replayDialog).not.toBeVisible();
  await expect(diff.getByText("新增 1", { exact: true })).toBeVisible();
  await expect(diff.getByText("修改 2", { exact: true })).toBeVisible();
  expect(await diff.locator(".json-added").count()).toBeGreaterThan(0);
  expect(await diff.locator(".json-removed").count()).toBeGreaterThan(0);
  await diff
    .locator('.json-key[data-json-path=\'["value","memories"]\']')
    .last()
    .hover();
  await expect(page.locator(".cm-tooltip-hover")).toContainText(
    "控制本地记忆功能"
  );
  await expect(page.locator(".cm-tooltip-hover")).toContainText("true");
  await page.screenshot({
    path: "../.scratch/config-diff.png",
    fullPage: true,
    animations: "disabled"
  });
  let current = await (
    await request.get("/api/config", { headers, params: { profileId } })
  ).json();
  expect(current.feature_gates["101"].value).toBe(false);
  await page.keyboard.press("Escape");
  await page.reload();
  await page
    .getByRole("button", { name: "查看待确认差异", exact: true })
    .click();
  await expect(diff).toBeVisible();
  await diff
    .locator('[data-rule="dynamic_configs/202"]')
    .getByRole("radio", { name: "云端", exact: true })
    .locator("..")
    .click();
  await diff.getByRole("button", { name: "确认采用", exact: true }).click();
  await expect(diff).not.toBeVisible();
  current = await (
    await request.get("/api/config", { headers, params: { profileId } })
  ).json();
  expect(current.feature_gates["101"].value).toBe(false);
  expect(current.dynamic_configs["202"].value.ratio).toBe(0.8);
  expect(current.dynamic_configs["202"].value.memories).toBe(true);
  expect(current.layer_configs["303"]).toBeUndefined();
  await page
    .getByRole("button", { name: "查看请求", exact: true })
    .first()
    .click();
  await page.getByRole("button", { name: "重发", exact: true }).first().click();
  await replayDialog.getByRole("button", { name: "重发", exact: true }).click();
  await expect(diff).toBeVisible();
  await diff.getByRole("button", { name: "全部采用云端", exact: true }).click();
  await diff.getByRole("button", { name: "确认采用", exact: true }).click();
  await expect(diff).not.toBeVisible();
  current = await (
    await request.get("/api/config", { headers, params: { profileId } })
  ).json();
  expect(current.feature_gates["101"].value).toBe(true);
  expect(current.layer_configs["303"].value.enabled).toBe(true);
  await page.getByText("上游设置", { exact: true }).first().click();
  await expect(page.getByLabel("仓库", { exact: true })).toHaveValue(
    "577fkj/ChatGPT-Cloud-Control"
  );
  await page
    .getByLabel("GitHub Token", { exact: true })
    .fill("browser-test-token");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByLabel("GitHub Token", { exact: true })).toHaveValue(
    ""
  );
  await expect(
    page.getByLabel("GitHub Token", { exact: true })
  ).toHaveAttribute("placeholder", "已保存，输入可替换");
  expect(
    (await (await request.get("/api/settings", { headers })).json())
      .githubTokenSet
  ).toBe(true);
  await page.getByText("删除已保存的 Token", { exact: true }).click();
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(
    page.getByLabel("GitHub Token", { exact: true })
  ).toHaveAttribute("placeholder", "输入 Token");
  expect(
    (await (await request.get("/api/settings", { headers })).json())
      .githubTokenSet
  ).toBe(false);
  expect(failures).toEqual([]);
});
