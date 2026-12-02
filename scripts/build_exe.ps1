# Crea dist\WWM-Italiano.exe (un solo file, senza console) e ci copia accanto la traduzione.
# Usa il .venv del progetto. Non installa nulla: se PyInstaller manca, dice come installarlo.

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"

function Stop-Build([string]$message, [int]$code = 1) {
    Write-Host $message -ForegroundColor Red
    exit $code
}

if (-not (Test-Path $python)) {
    Stop-Build "Manca il .venv del progetto: crearlo con 'py -3.13 -m venv .venv' e installare requirements.txt."
}

& $python -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('PyInstaller') else 1)"
if ($LASTEXITCODE -ne 0) {
    Stop-Build ("PyInstaller non è installato nel .venv. Installarlo a mano con:`n" +
        "    .venv\Scripts\python.exe -m pip install -r requirements-build.txt")
}

$pack = Join-Path $root "work\traduzione-it.wwmit"
if (-not (Test-Path $pack)) {
    Stop-Build "Manca $($pack): creare il file con 'python -m wwmit pack' prima di costruire l'exe."
}

Push-Location $root
try {
    & $python -m PyInstaller --noconfirm --onefile --windowed --noupx --name WWM-Italiano `
        --icon assets\icon.ico --add-data "assets\icon.ico;assets" `
        --collect-all zstandard --distpath dist --workpath build launcher_main.py
    $pyinstallerCode = $LASTEXITCODE
} finally {
    Pop-Location
}
if ($pyinstallerCode -ne 0) {
    Stop-Build "PyInstaller è fallito (codice $pyinstallerCode): l'exe non è stato creato." $pyinstallerCode
}

$exe = Join-Path $root "dist\WWM-Italiano.exe"
if (-not (Test-Path $exe)) {
    Stop-Build "PyInstaller non ha prodotto $exe."
}
Copy-Item $pack (Join-Path $root "dist\traduzione-it.wwmit") -Force
Write-Host "Pronto: dist\WWM-Italiano.exe e dist\traduzione-it.wwmit (accanto all'exe)." -ForegroundColor Green
