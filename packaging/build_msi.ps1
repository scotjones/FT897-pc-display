# Build the FT-897 Display MSI on Windows.
#
#   powershell -ExecutionPolicy Bypass -File packaging\build_msi.ps1
#   powershell -ExecutionPolicy Bypass -File packaging\build_msi.ps1 -Icon lcd -Python py
#
# Needs: Python 3.10+ and the .NET SDK 8+ (for the WiX tool). Installs
# PyInstaller and WiX itself if they're missing. Output: dist\FT897Display-<ver>.msi
#
# WiX v7 asks you to accept its licence (the Open Source Maintenance Fee
# EULA). The fee only applies above US$10,000 a year of revenue, so a
# hobby project owes nothing. -AcceptWixEula runs `wix eula accept wix7`
# for you (once per PC); without it, run that yourself first.

param(
    [string]$Icon = "meter",
    [string]$Python = "python",
    [string]$Version = "",
    [switch]$AcceptWixEula
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$WixVersion = "7.0.0"

if (-not $Version) {
    $Version = (& $Python -c "import ft897cat; print(ft897cat.__version__)").Trim()
}
Write-Host "== FT-897 Display $Version (icon: $Icon)"

& $Python -m pip install --quiet --upgrade pip
& $Python -m pip install --quiet -r requirements.txt pyinstaller
if ($LASTEXITCODE) { throw "pip failed" }

& $Python packaging\make_installer_art.py $Icon
if ($LASTEXITCODE) { throw "making the icon/art failed" }

& $Python -m PyInstaller packaging\ft897.spec --noconfirm --clean --distpath dist --workpath build\pyinstaller
if ($LASTEXITCODE) { throw "PyInstaller failed" }

if (-not (Get-Command wix -ErrorAction SilentlyContinue)) {
    dotnet tool install --global wix --version $WixVersion
    $env:PATH += ";$env:USERPROFILE\.dotnet\tools"
}
if ($AcceptWixEula) { wix eula accept wix7 }
wix extension add --global "WixToolset.UI.wixext/$WixVersion" "WixToolset.Util.wixext/$WixVersion"
if ($LASTEXITCODE) { throw "adding WiX extensions failed" }

$msi = "dist\FT897Display-$Version.msi"
wix build packaging\Package.wxs -arch x64 `
    -ext WixToolset.UI.wixext -ext WixToolset.Util.wixext `
    -d "Version=$Version" `
    -d "AppDir=$Root\dist\FT897Display" `
    -d "ArtDir=$Root\packaging\build" `
    -d "IconFile=$Root\packaging\app.ico" `
    -culture en-GB `
    -out $msi
if ($LASTEXITCODE) { throw "wix build failed" }
Write-Host "== Built $msi"
