$ErrorActionPreference = "Stop"
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $dir

$pyi = Join-Path $dir ".venv\Scripts\pyinstaller.exe"
if (!(Test-Path $pyi)) {
    throw "PyInstaller not found in .venv. Run: .venv\Scripts\pip install pyinstaller"
}

Write-Host "=== Building DangbeiRemoteMic.exe (single-file, UAC admin) ===" -ForegroundColor Cyan
& $pyi `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --uac-admin `
    --name "DangbeiRemoteMic" `
    --add-data "ui\index.html;ui" `
    --hidden-import "pystray._win32" `
    --collect-all "av" `
    --collect-data "sounddevice" `
    --collect-binaries "_sounddevice_data" `
    main.py

$exe = Join-Path $dir "dist\DangbeiRemoteMic.exe"
if (Test-Path $exe) {
    $sizeMB = [math]::Round((Get-Item $exe).Length / 1MB, 2)
    Write-Host "=== SUCCESS: $exe ($sizeMB MB) ===" -ForegroundColor Green
} else {
    throw "Build failed: $exe not found."
}
