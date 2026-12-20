import { expect, test } from "@playwright/test";

test("耗时请求立即显示加载状态并在结束后恢复", async ({ page }) => {
  const password = process.env.AB_ADMIN_PASSWORD;
  if (!password) throw new Error("AB_ADMIN_PASSWORD is required");
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto("/");
  await page.getByLabel("密码", { exact: true }).fill(password);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page).toHaveURL(/#\/welcome/);

  async function pending(pattern: string) {
    let release!: () => void;
    let completed!: () => void;
    const gate = new Promise<void>(resolve => {
      release = resolve;
    });
    const finished = new Promise<void>(resolve => {
      completed = resolve;
    });
    const handler = async (route: any) => {
      await gate;
      await route.continue();
      completed();
    };
    await page.route(pattern, handler);
    return async () => {
      release();
      await finished;
      await page.unroute(pattern, handler);
    };
  }
  async function loading(button: ReturnType<typeof page.getByRole>) {
    await expect(button).toHaveClass(/is-loading/);
    await expect(button).toBeDisabled();
  }

  await page
    .getByRole("button", { name: "查看请求", exact: true })
    .first()
    .click();
  let release = await pending("**/api/requests/*");
  const details = page
    .getByRole("button", { name: "解密内容", exact: true })
    .first();
  await details.click();
  await loading(details);
  await release();
  await expect(
    page.getByRole("dialog", { name: "请求详情", exact: true })
  ).toBeVisible();
  await page.keyboard.press("Escape");
  release = await pending("**/api/settings");
  const openReplay = page
    .getByRole("button", { name: "重发", exact: true })
    .first();
  await openReplay.click();
  await loading(openReplay);
  await release();
  const replay = page.getByRole("dialog", { name: "重发请求", exact: true });
  await expect(replay).toBeVisible();
  release = await pending("**/api/requests/*/replay");
  const replayButton = replay.getByRole("button", {
    name: "重发",
    exact: true
  });
  await replayButton.click();
  await loading(replayButton);
  await release();
  const diff = page.getByRole("dialog", { name: /配置差异/ });
  await expect(diff).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByText("版本配置", { exact: true }).first().click();
  release = await pending("**/api/version-configs/*");
  const edit = page.getByRole("button", { name: "编辑", exact: true }).first();
  await edit.click();
  await loading(edit);
  await release();
  await expect(
    page.getByRole("dialog", { name: "编辑版本配置", exact: true })
  ).toBeVisible();
  await page.keyboard.press("Escape");
  release = await pending("**/api/version-configs/export");
  const exportAll = page.getByRole("button", {
    name: "导出全部 JSON",
    exact: true
  });
  await exportAll.click();
  await loading(exportAll);
  const downloaded = page.waitForEvent("download");
  await release();
  await downloaded;
  await expect(exportAll).not.toHaveClass(/is-loading/);
  await page
    .getByRole("button", { name: "云控规则", exact: true })
    .first()
    .click();
  release = await pending("**/api/config/json?*");
  const editJson = page.getByRole("button", { name: "编辑 JSON", exact: true });
  await editJson.click();
  await loading(editJson);
  await release();
  await expect(
    page.locator('[aria-label="云控配置 JSON 编辑器"]')
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByText("上游设置", { exact: true }).first().click();
  await page.getByLabel("代理地址", { exact: true }).waitFor();
  await expect(page.getByLabel("代理地址", { exact: true })).toBeEnabled();
  await page.route("**/api/presets/check-update", async route => {
    await new Promise(resolve => setTimeout(resolve, 1000));
    await route.fulfill({ status: 502, json: { detail: "代理连接失败" } });
  });
  const check = page.getByRole("button", { name: "检查更新", exact: true });
  await check.click();
  await loading(check);
  await expect(page.locator(".update-error")).toContainText("代理连接失败");
  await expect(check).not.toHaveClass(/is-loading/);
  await expect(check).toBeEnabled();
  expect(errors).toEqual([]);
});
