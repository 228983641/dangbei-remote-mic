$ErrorActionPreference = "Stop"
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $dir

$pyi = Join-Path $dir ".venv\Scripts\pyinstaller.exe"
if (!(Test-Path $pyi)) {
    throw "PyInstaller not found in .venv. Run: .venv\Scripts\pip install pyinstaller"
}

Write-Host "=== Building DangbeiRemoteMic.exe v1.2.0 (Native WebView2 Desktop App, Single-File) ===" -ForegroundColor Cyan
& $pyi `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --uac-admin `
    --icon "assets\app.ico" `
    --name "DangbeiRemoteMic" `
    --distpath "dist_v120" `
    --add-data "ui;ui" `
    --add-data "assets;assets" `
    --hidden-import "pystray._win32" `
    --hidden-import "PIL._tkinter_finder" `
    --hidden-import "webview" `
    main.py

$exe = Join-Path $dir "dist_v120\DangbeiRemoteMic.exe"
if (Test-Path $exe) {
    $sizeMB = [math]::Round((Get-Item $exe).Length / 1MB, 2)
    Write-Host "=== SUCCESS: $exe ($sizeMB MB) ===" -ForegroundColor Green
} else {
    throw "Build failed: $exe not found."
}
