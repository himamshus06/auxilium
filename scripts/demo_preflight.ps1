param(
  [int]$BackendPort = 8000,
  [switch]$Production
)

$ErrorActionPreference = "SilentlyContinue"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Passed = 0
$Warnings = 0
$Failures = 0

function Check($Name, $State, $Message) {
  switch ($State) {
    "PASS" { $script:Passed++; $color = "Green" }
    "WARNING" { $script:Warnings++; $color = "Yellow" }
    "SKIPPED" { $color = "DarkGray" }
    default { $script:Failures++; $color = "Red" }
  }
  Write-Host ("[{0}] {1}: {2}" -f $State, $Name, $Message) -ForegroundColor $color
}

function Has-EnvKey($Path, $Key) {
  if (-not (Test-Path -LiteralPath $Path)) { return $false }
  return [bool](Select-String -LiteralPath $Path -Pattern ("^" + [regex]::Escape($Key) + "=") -Quiet)
}

Write-Host "AUXILIUM demo preflight - $Root" -ForegroundColor Cyan

foreach ($Relative in @("frontend/package.json", "frontend/vite.config.js", "backend/server.py", "backend/community.py", "vercel.json", "firestore.rules", "storage.rules", "data-pipeline/output/pedestrian_paths.geojson", "data-pipeline/output/mangalore_mapillary_accessibility.geojson")) {
  $Full = Join-Path $Root $Relative
  $Present = Test-Path -LiteralPath $Full
  Check "Required file $Relative" $(if ($Present) { "PASS" } else { "FAIL" }) $(if ($Present) { "present" } else { "missing" })
}

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (Test-Path -LiteralPath $Python) {
  Check "Python virtual environment" "PASS" "project .venv is available"
  $ImportResult = & $Python -c "import firebase_admin, dotenv; print('ok')" 2>$null
  Check "Backend dependencies" $(if ($LASTEXITCODE -eq 0 -and $ImportResult -contains "ok") { "PASS" } else { "FAIL" }) "firebase-admin and python-dotenv import check"
} else {
  Check "Python virtual environment" "FAIL" "create .venv and install backend\requirements.txt"
}

$Node = Get-Command node -ErrorAction SilentlyContinue
$Npm = Get-Command npm -ErrorAction SilentlyContinue
Check "Node.js" $(if ($Node) { "PASS" } else { "FAIL" }) $(if ($Node) { (& node --version) } else { "node is not on PATH" })
Check "npm" $(if ($Npm) { "PASS" } else { "FAIL" }) $(if ($Npm) { (& npm --version) } else { "npm is not on PATH" })
Check "Frontend dependencies" $(if (Test-Path -LiteralPath (Join-Path $Root "frontend\node_modules")) { "PASS" } else { "FAIL" }) "frontend/node_modules"

$Listener = Get-NetTCPConnection -LocalPort $BackendPort -State Listen -ErrorAction SilentlyContinue
if ($Listener) {
  Check "Backend port $BackendPort" "PASS" "a listener is present"
  try {
    $Health = Invoke-WebRequest -UseBasicParsing ("http://127.0.0.1:{0}/api/health" -f $BackendPort) -TimeoutSec 5
    Check "Backend API health" $(if ($Health.StatusCode -eq 200) { "PASS" } else { "WARNING" }) ("HTTP {0}" -f $Health.StatusCode)
    try {
      $Community = Invoke-WebRequest -UseBasicParsing ("http://127.0.0.1:{0}/api/community" -f $BackendPort) -TimeoutSec 10 | Select-Object -ExpandProperty Content | ConvertFrom-Json
      if ($Community.available -eq $true -and $Community.source -eq "firebase") { Check "Live community feed" "PASS" "trusted Firebase source is available" }
      elseif ($Community.source -eq "local_fixture") { Check "Live community feed" "WARNING" "using explicit local fixture fallback" }
      else { Check "Live community feed" "WARNING" "trusted community data is unavailable" }
    } catch { Check "Live community feed" "WARNING" "endpoint did not return a readable response" }
  } catch { Check "Backend API health" "FAIL" "listener exists but /api/health did not respond" }
} else {
  Check "Backend port $BackendPort" "WARNING" "backend is not running; start scripts/start_backend.ps1 before the demo"
}

$BackendEnv = Join-Path $Root "backend\.env"
$HasProject = Has-EnvKey $BackendEnv "FIREBASE_ADMIN_PROJECT_ID"
$HasCredentials = Has-EnvKey $BackendEnv "GOOGLE_APPLICATION_CREDENTIALS"
if ($HasProject -and $HasCredentials) { Check "Firebase Admin configuration" "PASS" "backend environment keys are present; values are not printed" }
else { Check "Firebase Admin configuration" "WARNING" "backend/.env is missing one or more required keys; no secrets were printed" }

$ProductionFrontend = $env:AUXILIUM_PRODUCTION_FRONTEND_URL
$ProductionApi = $env:AUXILIUM_PRODUCTION_API_URL
if (-not $Production) {
  Check "Production frontend" "SKIPPED" "pass -Production to run optional production smoke tests"
  Check "Production backend" "SKIPPED" "pass -Production to run optional production smoke tests"
} elseif ($ProductionFrontend) {
  try { $null = Invoke-WebRequest -UseBasicParsing $ProductionFrontend -Method Head -TimeoutSec 10; Check "Production frontend" "PASS" "configured URL responded" } catch { Check "Production frontend" "WARNING" "configured URL was not reachable" }
} else { Check "Production frontend" "WARNING" "AUXILIUM_PRODUCTION_FRONTEND_URL is not configured; deployment was not smoke-tested" }
if ($Production -and $ProductionApi) {
  try {
    $ApiRoot = $ProductionApi.TrimEnd('/')
    $null = Invoke-WebRequest -UseBasicParsing ($ApiRoot + "/api/health") -TimeoutSec 10
    Check "Production backend" "PASS" "configured API health endpoint responded"
    try {
      $ProductionCommunity = Invoke-WebRequest -UseBasicParsing ($ApiRoot + "/api/community") -TimeoutSec 15 | Select-Object -ExpandProperty Content | ConvertFrom-Json
      if ($ProductionCommunity.available -eq $true -and $ProductionCommunity.source -eq "firebase") { Check "Production community feed" "PASS" "trusted Firebase source is available" }
      elseif ($ProductionCommunity.source -eq "local_fixture") { Check "Production community feed" "WARNING" "production API is using a local fixture" }
      else { Check "Production community feed" "WARNING" "production community data is unavailable" }
    } catch { Check "Production community feed" "WARNING" "production community endpoint did not return a readable response" }
  } catch { Check "Production backend" "WARNING" "configured API health endpoint was not reachable" }
} elseif ($Production) { Check "Production backend" "WARNING" "AUXILIUM_PRODUCTION_API_URL is not configured; deployment architecture remains unverified" }

Write-Host ("Summary: {0} PASS, {1} WARNING, {2} FAIL" -f $Passed, $Warnings, $Failures) -ForegroundColor Cyan
if ($Failures -gt 0) { exit 1 }
