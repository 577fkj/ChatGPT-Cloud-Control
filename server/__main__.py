import argparse
import asyncio
from pathlib import Path

import uvicorn

from .app import ROOT, create_app
from .certificates import tls_context_factory


async def run(options):
    app = create_app(Path(options.data_dir))
    store = app.state.store
    print(f"管理后台：http://{options.host}:{options.port}")
    print(f"管理员：admin\n密码：{store.get('admin_password')}")
    certificates = app.state.certificates
    print(f"CA 证书：{certificates['ca']}")
    admin = uvicorn.Server(uvicorn.Config(app, host=options.host, port=options.port, access_log=False))
    if options.tls_port == 0:
        await admin.serve()
        return
    tls = uvicorn.Server(uvicorn.Config(app, host=options.host, port=options.tls_port,
            ssl_certfile=str(certificates["cert"]), ssl_keyfile=str(certificates["key"]),
            ssl_context_factory=tls_context_factory(app), access_log=False, lifespan="off"))
    print(f"initialize HTTPS 端口：{options.tls_port}")
    await asyncio.gather(admin.serve(), tls.serve())


def main():
    parser = argparse.ArgumentParser(description="AB 本地配置服务")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--tls-port", type=int, default=443)
    parser.add_argument("--data-dir", default=str(ROOT / "data"))
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
