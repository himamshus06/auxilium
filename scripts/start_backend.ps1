param(
  [int]$Port = 8000
)

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$pythonPath = Join-Path $projectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $pythonPath)) {
  throw "AUXILIUM .venv was not found at $pythonPath"
}

$existing = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($existing) {
  throw "Port $Port is already in use. Stop the existing AUXILIUM backend before starting another instance."
}

$env:AUXILIUM_ROUTING_PORT = [string]$Port
Set-Location -LiteralPath $projectRoot
& $pythonPath -m backend.server
