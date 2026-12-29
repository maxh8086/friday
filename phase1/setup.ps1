# Friday Phase 1 - one-off setup.
# Right-click this file and choose "Run with PowerShell", or run it from a PowerShell window.
# Uses "uv" to give Friday its own Python 3.12, because the speech
# libraries don't support the newest Python yet. Your main Python is untouched.
Set-Location $PSScriptRoot

function Stop-Setup($message) {
    Write-Host ""
    Write-Host $message
    Read-Host "Press Enter to close"
    exit 1
}

Write-Host "=== Checking Python ==="
python --version
if ($LASTEXITCODE -ne 0) {
    Stop-Setup 'Python isn''t on your PATH. Reinstall Python and tick "Add python.exe to PATH".'
}

Write-Host ""
Write-Host "=== Checking Claude Code ==="
where.exe claude
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Claude Code was not found. It is needed only on a personal computer; Friday runs without it on a work computer. On a personal computer, check that "claude --version" works in a new terminal.'
}

Write-Host ""
Write-Host "=== Installing uv (Python version manager) ==="
python -m pip install --user --upgrade uv
if ($LASTEXITCODE -ne 0) {
    Stop-Setup "Install failed. Screenshot the error above and send it to Claude."
}

Write-Host ""
Write-Host "=== Creating Friday's own Python 3.12 environment ==="
if (Test-Path .venv) { Remove-Item -Recurse -Force .venv }
python -m uv venv --python 3.12 .venv
if ($LASTEXITCODE -ne 0) {
    Stop-Setup "Install failed. Screenshot the error above and send it to Claude."
}

Write-Host ""
Write-Host "=== Installing packages (a few minutes) ==="
python -m uv pip install --python .venv\Scripts\python.exe -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    Stop-Setup "Install failed. Screenshot the error above and send it to Claude."
}

Write-Host ""
Write-Host "=== Downloading the caller voice model ==="
$speakerDir = Join-Path $PSScriptRoot "models\speaker"
$speakerModel = Join-Path $speakerDir "wespeaker_en_voxceleb_CAM++.onnx"
$speakerUrl = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/wespeaker_en_voxceleb_CAM%2B%2B.onnx"
$speakerSha = "00eddc01af58afef93d870df1138e41711619b4b7c1c505b48106ee003daa833"
New-Item -ItemType Directory -Force -Path $speakerDir | Out-Null
$haveModel = (Test-Path $speakerModel) -and ((Get-FileHash $speakerModel -Algorithm SHA256).Hash.ToLower() -eq $speakerSha)
if (-not $haveModel) {
    try {
        Invoke-WebRequest -Uri $speakerUrl -OutFile $speakerModel -UseBasicParsing
    } catch {
        Stop-Setup "Could not download the voice model. Check the internet connection and run setup.ps1 again."
    }
    if ((Get-FileHash $speakerModel -Algorithm SHA256).Hash.ToLower() -ne $speakerSha) {
        Remove-Item -Force $speakerModel
        Stop-Setup "The voice model did not match its checksum, so it was removed. Run setup.ps1 again."
    }
}

Write-Host ""
Write-Host "=== Local engine check (optional, never fails setup) ==="
$llamaUrl = if ($env:LLAMA_SERVER_URL) { $env:LLAMA_SERVER_URL.TrimEnd("/") } else { "http://127.0.0.1:11434" }
$llamaUp = $false
try {
    Invoke-WebRequest -Uri "$llamaUrl/v1/models" -UseBasicParsing -TimeoutSec 3 | Out-Null
    $llamaUp = $true
} catch {
    $llamaUp = $false
}
if ($llamaUp) {
    Write-Host "llama-server answers at $llamaUrl."
} else {
    Write-Host "llama-server is not answering at $llamaUrl. For the Local engine, start it with a models.ini based on phase1\models.sample.ini."
}
Write-Host ""
.venv\Scripts\python.exe --version
Write-Host "=== All done. Run run_friday.ps1 to start Friday. ==="
Read-Host "Press Enter to close"
exit 0
