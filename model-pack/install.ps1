# Copies the model files in this folder to where ID Verify reads them, and checks every file.
# Windows PowerShell:   .\model-pack\install.ps1        (run from anywhere)
# Safe to run again: files that are already in place and correct are skipped.

$ErrorActionPreference = 'Stop'
$pack = $PSScriptRoot
$root = Split-Path $pack -Parent

# pack folder -> destination (relative to the project folder)
$map = @(
    @{ From = 'docuguard';                      To = 'models' },
    @{ From = 'insightface\models\buffalo_l';   To = 'storage\insightface\models\buffalo_l' }
)

# CHECKSUMS.sha256: "<sha256> *<path relative to the pack>"
$sums = @{}
Get-Content (Join-Path $pack 'CHECKSUMS.sha256') | Where-Object { $_.Trim() } | ForEach-Object {
    $hash, $name = $_ -split ' \*', 2
    $sums[$name.Replace('/', '\')] = $hash.ToLower()
}

$bad = 0; $copied = 0; $skipped = 0
foreach ($m in $map) {
    $src = Join-Path $pack $m.From
    if (-not (Test-Path $src)) { Write-Warning "Missing in the pack: $($m.From)"; $bad++; continue }
    $dst = Join-Path $root $m.To
    New-Item -ItemType Directory -Force $dst | Out-Null
    foreach ($f in Get-ChildItem $src -File) {
        $rel = Join-Path $m.From $f.Name
        $want = $sums[$rel]
        $target = Join-Path $dst $f.Name
        if ((Test-Path $target) -and $want -and ((Get-FileHash $target -Algorithm SHA256).Hash.ToLower() -eq $want)) {
            $skipped++; continue
        }
        Copy-Item $f.FullName $target -Force
        $got = (Get-FileHash $target -Algorithm SHA256).Hash.ToLower()
        if ($want -and $got -ne $want) { Write-Warning "Checksum mismatch: $rel (download it again)"; $bad++ }
        else { $copied++; Write-Host "copied  $($m.To)\$($f.Name)" }
    }
}

# DocShield: LM Studio reads models from its own folder
$gguf = Get-ChildItem (Join-Path $pack 'docshield') -Filter *.gguf -File -ErrorAction SilentlyContinue
if ($gguf) {
    $lm = Join-Path $HOME '.lmstudio\models\local\docshield-7b'
    New-Item -ItemType Directory -Force $lm | Out-Null
    foreach ($f in $gguf) { Copy-Item $f.FullName (Join-Path $lm $f.Name) -Force; Write-Host "copied  $lm\$($f.Name)" }
} else {
    Write-Host "No DocShield .gguf in model-pack\docshield. See model-pack\README.md if this machine runs DocShield itself."
}

Write-Host "`n$copied copied, $skipped already in place, $bad problem(s)."
if ($bad) { exit 1 }
Write-Host "Next: docker compose up -d --build   (or start.bat without Docker)"
