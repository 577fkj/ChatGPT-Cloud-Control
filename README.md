# ChatGPT Desktop AB 配置服务

首次启动根据客户端初始值生成配置，并生成 CA 和域名证书。

## 启动

```powershell
.\start.ps1
```

后台：`http://127.0.0.1:8080`。账号：`admin`。随机密码显示在启动输出中。

## Docker

镜像：`ghcr.io/577fkj/chatgpt-cloud-control:latest`。

```powershell
docker compose pull
docker compose up -d
docker compose logs app
```

本地构建：`docker compose up -d --build`。

容器内监听 `0.0.0.0:8080` 和 `0.0.0.0:443`；宿主机映射端口可通过 `.env.example` 修改。分配独立局域网 IP 后，后台访问该 IP 的 `8080`，客户端访问 `443`。SQLite 和证书保存在 `ab-data` 数据卷中。

## 客户端

下载并信任后台提供的 CA，将 `ab.chatgpt.com:443` 指向服务地址。

## 管理

- 请求记录按版本分别保存，默认每个版本 10 份，可调整数量；版本号从高到低排序。
- 请求记录首页显示客户端版本和最后收到时间，点击版本查看对应请求。
- 请求记录可导出 HAR，保留原始请求、实际响应与重放配置。
- 版本配置支持指定版本或包含边界的版本范围，指定版本优先匹配；超出范围时采用最近的启用配置，相同距离优先较新版本。
- `rules/versions/<版本号>.json` 为每个客户端版本保存独立配置，后台每 6 小时从 GitHub 同步目录中的新配置到数据目录。
- 缺少当前版本配置时，可自动从上游获取并保存为该版本配置。
- 每份版本配置内管理云控规则，支持整份 JSON 编辑、已解析筛选和每页条数设置。
- 版本配置支持 JSON 导入、单个版本导出和全部版本导出。
- 重放可替换配置或新增版本配置；替换显示 JSON diff，支持选择本地或云端值。
- JSON key 悬停显示字段说明和数值预览。
- 重放和检查更新使用设置中的代理；重放可单独指定代理。
- CA 可在后台确认后重新生成，新证书立即生效。
- 后台设置可修改密码，保存后立即生效并要求重新登录；密码持久化保存。

## 测试

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests
```

## 友情链接

[LINUX DO](https://linux.do)
