$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw "Missing venv: $python" }

& $python scripts\generate_assets.py
& $python -m pytest -q tests
if ($LASTEXITCODE -ne 0) { throw 'tests failed' }

& $python -m PyInstaller --noconfirm --clean --onedir --windowed `
  --name WhaleDock `
  --icon "whaledock\assets\whaledock.ico" `
  --add-data "whaledock\assets;assets" `
  --distpath dist --workpath build_pyinstaller --specpath . `
  main.py
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed' }
Write-Host "Built: $root\dist\WhaleDock\WhaleDock.exe"

