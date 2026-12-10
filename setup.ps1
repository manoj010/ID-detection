# One-step setup for a new Windows computer.   .\setup.ps1
#
#   1. checks Docker is running
#   2. installs the model pack (model-pack\ -> models\ and storage\insightface\), checking every file
#   3. creates .env and asks for the DocShield address (skip with -DocShieldUrl / press Enter)
#   4. docker compose up -d --build, waits until the server answers, and prints how to open it
#
# Safe to run again. Options:
#   -DocShieldUrl http://192.168.1.5:1234   -DocShieldKey <token>   -DocShieldModel docshield-7b@q8_0
#   -OpenAccess     no API key (only on a computer nobody else can reach)
#   -NoStart        do steps 1-3 only

param(
    [string]$DocShieldUrl = '',
    [string]$DocShieldKey = '',
    [string]$DocShieldModel = '',
    [switch]$OpenAccess,
    [switch]$NoStart
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Fail($text) { Write-Host "`n$text" -ForegroundColor Red; exit 1 }

function Get-EnvValue($name) {
    $line = Get-Content .env -ErrorAction SilentlyContinue | Where-Object { $_ -match "^$name=" } | Select-Object -First 1
    if ($line) { return ($line -split '=', 2)[1].Trim() } else { return '' }
}
function Set-EnvValue($name, $value) {
    $lines = @(Get-Content .env)
    if ($lines | Where-Object { $_ -match "^$name=" }) {
        $lines = $lines | ForEach-Object { if ($_ -match "^$name=") { "$name=$value" } else { $_ } }
    } else { $lines += "$name=$value" }
    Set-Content .env $lines -Encoding UTF8
}

# 1. Docker
Step '1/4 Docker'
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Fail "Docker is not installed. Install Docker Desktop (https://www.docker.com/products/docker-desktop), start it, then run this again."
}
docker info *> $null
if ($LASTEXITCODE -ne 0) { Fail "Docker is installed but not running. Start Docker Desktop, wait until it says it is running, then run this again." }
Write-Host 'Docker is running.'

# 2. Model pack
Step '2/4 Model files'
$pth = @(Get-ChildItem models -Filter *.pth -ErrorAction SilentlyContinue).Count
if (Test-Path model-pack\docuguard) {
    & .\model-pack\install.ps1
    if ($LASTEXITCODE -ne 0) { Fail 'The model pack has problems (see above). Download it again.' }
} elseif ($pth -ge 8) {
    Write-Host "Models already in models\ ($pth files)."
} else {
    Fail "No model files found. Download the model pack (https://drive.google.com/file/d/1Z6p2gwAnVR37N1Asbj_B9JnXEWRFQ7Kx/view?usp=sharing), unzip it into this folder so model-pack\docuguard exists, then run this again."
}

# 3. Settings
Step '3/4 Settings (.env)'
if (-not (Test-Path .env)) { Copy-Item .env.example .env; Write-Host 'Created .env' } else { Write-Host '.env already exists (kept).' }
if ($DocShieldUrl) { Set-EnvValue DOCSHIELD_BASE_URL $DocShieldUrl }
if ($DocShieldKey) { Set-EnvValue DOCSHIELD_API_KEY $DocShieldKey }
if ($DocShieldModel) { Set-EnvValue DOCSHIELD_MODEL $DocShieldModel }
if ($OpenAccess) { Set-EnvValue ALLOW_OPEN_ACCESS true }
if (-not (Get-EnvValue DOCSHIELD_BASE_URL) -and -not [Console]::IsInputRedirected) {
    Write-Host 'DocShield reads the document text. Where is it? (the LM Studio / ngrok address, e.g. https://xxxx.ngrok-free.app)'
    $url = Read-Host 'DocShield URL (Enter to use LM Studio on this computer, port 1234)'
    if ($url) {
        Set-EnvValue DOCSHIELD_BASE_URL $url.Trim()
        if (-not (Get-EnvValue DOCSHIELD_API_KEY)) {
            $key = Read-Host 'DocShield key (Enter if it needs none)'
            if ($key) { Set-EnvValue DOCSHIELD_API_KEY $key.Trim() }
        }
    }
}
Write-Host ('DocShield: ' + $(if (Get-EnvValue DOCSHIELD_BASE_URL) { Get-EnvValue DOCSHIELD_BASE_URL } else { 'LM Studio on this computer (http://host.docker.internal:1234)' }))
Write-Host ('API key:   ' + $(if ((Get-EnvValue ALLOW_OPEN_ACCESS) -eq 'true') { 'none (open access)' } elseif (Get-EnvValue API_KEY) { 'from .env' } else { 'generated on first start' }))
if ($NoStart) { Write-Host "`nStopped before starting (-NoStart). Next: docker compose up -d --build"; exit 0 }

# 4. Start
Step '4/4 Starting (the first build downloads PyTorch, about 5-15 minutes)'
docker compose up -d --build
if ($LASTEXITCODE -ne 0) { Fail 'docker compose failed (see above).' }
$port = if (Get-EnvValue PORT) { Get-EnvValue PORT } else { '8100' }
$health = $null
Write-Host 'Waiting for the server...' -NoNewline
for ($i = 0; $i -lt 90 -and -not $health; $i++) {
    try { $health = Invoke-RestMethod "http://localhost:$port/health" -TimeoutSec 5 } catch { Start-Sleep 2; Write-Host '.' -NoNewline }
}
Write-Host ''
if (-not $health) { Fail "The server did not answer in 3 minutes. See: docker compose logs api" }

Write-Host "`nReady: http://localhost:$port" -ForegroundColor Green
Write-Host ("  database {0} · image check models {1} · text check {2}" -f $health.database, $health.docuguard.builtin_models,
    $(if (-not $health.docshield.enabled) { 'off' } elseif ($health.docshield.working) { 'online' } else { 'NOT answering (check the DocShield URL in Settings)' }))
Write-Host '  Sign in:  superadmin / superadmin on a new database. Change this password at once (My account).' -ForegroundColor Yellow
if ($health.auth_required) {
    $k = (docker compose logs api 2>$null | Select-String 'generated key' | Select-Object -Last 1)
    if ($k -and $k.Line -match 'asks for it\): (\S+)') { Write-Host "  API key: $($Matches[1])   (for API calls)" }
    else { Write-Host '  API key for API calls: API_KEY in .env, or docker compose logs api | findstr "generated key"' }
}
