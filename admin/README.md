# AB 配置管理后台

使用 vue-pure-admin 的布局、导航和 Element Plus 控件，提供请求记录、云控规则、证书与上游设置页面。

在 PowerShell 7 中运行：

```powershell
pnpm dev
pnpm exec vue-tsc --noEmit --skipLibCheck
pnpm build
```

开发服务器将管理接口转发到本机 8080 端口。生产构建由 Python 配置服务提供。

完整启动步骤、客户端连接方式和规则目录格式见项目根目录的 README.md。上游项目为 pure-admin/pure-admin-thin，许可证为 MIT。
