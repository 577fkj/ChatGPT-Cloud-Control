const stages: Record<string, string> = {
  request: "发送请求",
  dns: "解析目标域名",
  proxy_dns: "解析代理域名",
  connect: "连接上游",
  proxy_connect: "连接代理",
  tls: "建立上游 TLS 连接",
  proxy_tls: "建立代理 TLS 连接",
  proxy_tunnel: "建立代理隧道",
  send: "发送请求",
  response: "等待响应",
  response_body: "读取响应",
  http_status: "检查 HTTP 状态",
  json: "解析响应 JSON",
  validate: "校验云控配置"
};

export function networkError(error: any): string {
  const detail = error?.response?.data?.detail ?? error;
  if (typeof detail === "string") return detail;
  if (!detail?.stage) return detail?.message ?? "请求失败";
  const lines = [detail.message, `请求：${detail.method} ${detail.url}`];
  if (detail.destinationUrl) lines.push(`重发目标：${detail.destinationUrl}`);
  lines.push(`连接方式：${detail.proxy || "直连"}`);
  if (detail.connectAddress) lines.push(`连接地址：${detail.connectAddress}`);
  lines.push(`失败阶段：${stages[detail.stage] ?? detail.stage}`);
  if (detail.tlsServerName) lines.push(`TLS 服务名称：${detail.tlsServerName}`);
  if (detail.statusCode)
    lines.push(`HTTP 状态：${detail.statusCode} ${detail.reason ?? ""}`);
  lines.push(
    `耗时：${detail.elapsedMs} 毫秒；超时设置：${detail.timeoutSeconds} 秒`
  );
  for (const cause of detail.causes ?? []) {
    const codes = ["errno", "winerror"]
      .filter(key => cause[key] !== undefined)
      .map(key => `${key}=${cause[key]}`);
    lines.push(
      `${cause.type}：${cause.message}${codes.length ? ` (${codes.join(", ")})` : ""}`
    );
  }
  return lines.join("\n");
}
