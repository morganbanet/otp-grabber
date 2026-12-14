# Builds "OTP Grabber.exe" (no console window) and adds it to the Start Menu.
#
#   .\install.ps1              build, add Start Menu shortcut, launch
#   .\install.ps1 -Desktop     also add a Desktop shortcut
#   .\install.ps1 -NoLaunch    don't launch it afterwards
#
# Run it again after changing the code to rebuild.

param([switch]$Desktop, [switch]$NoLaunch)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$name = 'OTP Grabber'
$exe = Join-Path $PSScriptRoot "dist\$name\$name.exe"
# Build scratch files go to a temp folder (deleted afterwards), so the only .exe left
# in this project is the working one in dist\.
$work = Join-Path ([IO.Path]::GetTempPath()) 'otp-grabber-build'
$icon = Join-Path $work 'icon.ico'
if (Test-Path (Join-Path $PSScriptRoot 'build')) { Remove-Item -Recurse -Force (Join-Path $PSScriptRoot 'build') }

Write-Host 'Installing dependencies...'
python -m pip install -q --disable-pip-version-check -r requirements.txt pyinstaller
if ($LASTEXITCODE) { throw 'pip install failed' }

Write-Host 'Drawing the icon...'
New-Item -ItemType Directory -Force $work | Out-Null
python -c "import sys, gui; gui.make_icon_image(256).save(sys.argv[1], sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])" $icon
if ($LASTEXITCODE) { throw 'icon generation failed' }

# The Android phone app is served to your phone from the PC app, so build it first.
# Needs the Android SDK and a JDK; without them the PC app still builds, just without it.
Write-Host 'Building the phone app...'
python (Join-Path $PSScriptRoot 'android\build_apk.py')
if ($LASTEXITCODE) { Write-Warning 'Phone app not built (see above). Everything else still works.' }

# A running copy locks the .exe, so close it before rebuilding.
Get-Process -Name $name -ErrorAction SilentlyContinue | ForEach-Object {
    Write-Host "Closing the running copy (PID $($_.Id))..."
    $_ | Stop-Process -Force
    $_.WaitForExit(5000) | Out-Null
}

Write-Host 'Building the app (takes a minute)...'
python -m PyInstaller --noconfirm --clean --log-level WARN --windowed --name $name --icon $icon `
    --hidden-import pystray._win32 `
    --add-data "$(Join-Path $PSScriptRoot 'assets');assets" `
    --distpath (Join-Path $PSScriptRoot 'dist') `
    --workpath (Join-Path $work 'pyinstaller') `
    --specpath $work `
    (Join-Path $PSScriptRoot 'gui.py')
$failed = $LASTEXITCODE -or -not (Test-Path $exe)
Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
if ($failed) { throw 'build failed' }

function New-AppShortcut([string]$folder) {
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut((Join-Path $folder "$name.lnk"))
    $link.TargetPath = $exe
    $link.WorkingDirectory = Split-Path $exe
    $link.IconLocation = "$exe,0"
    $link.Description = 'Copies login verification codes from your email and phone texts'
    $link.Save()
    Write-Host "Shortcut added: $folder\$name.lnk"
}

New-AppShortcut ([Environment]::GetFolderPath('Programs'))
if ($Desktop) { New-AppShortcut ([Environment]::GetFolderPath('Desktop')) }

Write-Host "Done: $exe"
if (-not $NoLaunch) { Start-Process $exe }
