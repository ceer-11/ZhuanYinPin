# 构建“转音频”单文件 EXE（Windows x64）
param(
    [string]$Python = ""
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

if (-not $Python) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $Python = $cmd.Source }
}
if (-not $Python -or -not (Test-Path $Python)) {
    $cmd = Get-Command py -ErrorAction SilentlyContinue
    if ($cmd) { $Python = $cmd.Source }
}
if (-not $Python -or -not (Test-Path $Python)) {
    throw "未找到 Python。请安装 Python 3.10+（勾选 tcl/tk）后重新运行。"
}

& $Python -c "import tkinter" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "当前 Python 不包含可用的 tkinter，请安装官方 Python 并勾选 tcl/tk。"
}

& $Python -m PyInstaller --version 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "正在安装 PyInstaller..."
    & $Python -m pip install --upgrade pyinstaller
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller 安装失败。" }
}

foreach ($f in @("$Root\bin\um.exe", "$Root\bin\ffmpeg.exe", "$Root\assets\icon.ico", "$Root\assets\logo.png")) {
    if (-not (Test-Path -LiteralPath $f)) { throw "缺少构建资源：$f" }
}

& $Python -m PyInstaller `
    --noconfirm --clean --onefile --windowed `
    --name "转音频" `
    --icon "$Root\assets\icon.ico" `
    --add-data "$Root\assets;assets" `
    --add-data "$Root\THIRD_PARTY_NOTICES.txt;." `
    --add-data "$Root\licenses;licenses" `
    --hidden-import ctypes.wintypes `
    --collect-submodules zhuanyinpin `
    --version-file "$Root\build\version_info.txt" `
    --paths "$Root" `
    --distpath "$Root\dist" `
    --workpath "$Root\build\pyinstaller" `
    --specpath "$Root\build" `
    "$Root\app.py"

if ($LASTEXITCODE -ne 0) { throw "PyInstaller 构建失败。" }

# 将运行时组件同步到 dist\bin，直接运行 dist\转音频.exe 时也能找到 ffmpeg 与 um
$DistBin = Join-Path $Root "dist\bin"
New-Item -ItemType Directory -Path $DistBin -Force | Out-Null
Copy-Item -LiteralPath "$Root\bin\ffmpeg.exe", "$Root\bin\um.exe" -Destination $DistBin -Force
Copy-Item -LiteralPath "$Root\THIRD_PARTY_NOTICES.txt" -Destination "$Root\dist" -Force
$DistLicenses = Join-Path $Root "dist\licenses"
New-Item -ItemType Directory -Path $DistLicenses -Force | Out-Null
Copy-Item -Path "$Root\licenses\*" -Destination $DistLicenses -Recurse -Force
Write-Host ""
Write-Host "构建完成：$Root\dist\转音频.exe"
Write-Host "发布时请确保 bin 文件夹与 exe 位于同一目录（已自动同步到 dist\bin）。"