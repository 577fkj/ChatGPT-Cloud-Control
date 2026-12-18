import { expect, test } from "@playwright/test";

test("修改密码立即生效并重新登录", async ({ page, request }) => {
  const password = process.env.AB_ADMIN_PASSWORD;
  if (!password) throw new Error("AB_ADMIN_PASSWORD is required");
  const newPassword = "new-ui-password-2026";
  await page.goto("/");
  await page.getByLabel("密码", { exact: true }).fill(password);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page).toHaveURL(/#\/welcome/);
  const cookie = (await page.context().cookies()).find(
    item => item.name === "authorized-token"
  );
  if (!cookie) throw new Error("Login cookie is missing");
  const headers = {
    authorization: `Bearer ${JSON.parse(decodeURIComponent(cookie.value)).accessToken}`
  };
  await page.getByText("上游设置", { exact: true }).first().click();
  await page.getByLabel("当前密码", { exact: true }).fill(password);
  await page.getByLabel("新密码", { exact: true }).fill(newPassword);
  await page
    .getByLabel("确认新密码", { exact: true })
    .fill("different-password");
  await page.getByRole("button", { name: "修改密码", exact: true }).click();
  await expect(
    page.getByText("两次输入的新密码不一致", { exact: true })
  ).toBeVisible();
  await page.getByLabel("确认新密码", { exact: true }).fill(newPassword);
  await page.getByRole("button", { name: "修改密码", exact: true }).click();
  try {
    await expect(page).toHaveURL(/#\/login/);
    expect((await request.get("/api/status", { headers })).status()).toBe(401);
    expect(
      (
        await request.post("/login", {
          headers: { "x-forwarded-for": "127.0.0.2" },
          data: { username: "admin", password }
        })
      ).status()
    ).toBe(401);
    await page.getByLabel("密码", { exact: true }).fill(newPassword);
    await page.getByRole("button", { name: "登录", exact: true }).click();
    await expect(page).toHaveURL(/#\/welcome/);
  } finally {
    const current = await request.post("/login", {
      headers: { "x-forwarded-for": "127.0.0.2" },
      data: { username: "admin", password: newPassword }
    });
    expect(current.ok()).toBe(true);
    const restored = await request.post("/api/password", {
      headers: {
        authorization: `Bearer ${(await current.json()).data.accessToken}`
      },
      data: { currentPassword: newPassword, newPassword: password }
    });
    expect(restored.ok()).toBe(true);
  }
});
