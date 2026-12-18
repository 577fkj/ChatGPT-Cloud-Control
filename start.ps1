param([int]$Port = 8080, [int]$TlsPort = 8443)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { uv venv .venv }
& uv pip install --python $python -r (Join-Path $PSScriptRoot 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw '服务端依赖安装失败' }
if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'admin\dist\index.html'))) {
    Push-Location -LiteralPath (Join-Path $PSScriptRoot 'admin')
    try {
        if (-not (Test-Path -LiteralPath 'node_modules')) {
            pnpm install --lockfile=false --verify-store-integrity=false
            if ($LASTEXITCODE -ne 0) { throw '后台依赖安装失败' }
        }
        pnpm build
        if ($LASTEXITCODE -ne 0) { throw '后台构建失败' }
    } finally { Pop-Location }
}
& $python -m server --port $Port --tls-port $TlsPort
