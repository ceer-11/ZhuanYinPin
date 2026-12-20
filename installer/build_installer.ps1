# 构建「转音频」Windows 安装包（需要 Inno Setup 6.5+）
# 用法：.\installer\build_installer.ps1
#       .\installer\build_installer.ps1 -Iscc "D:\Tools\Inno Setup 6\ISCC.exe"
param(
    [string]$Iscc = ""
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Iss = Join-Path $Root "installer\转音频.iss"

if (-not (Test-Path -LiteralPath (Join-Path $Root "dist\转音频.exe"))) {
    throw "缺少 dist\转音频.exe，请先运行项目根目录的 build.ps1 打包 EXE。"
}

if (-not $Iscc) {
    $candidates = @(
        (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe"),
        (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe")
    )
    $cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($cmd) { $candidates = @($cmd.Source) + $candidates }
    $Iscc = $candidates | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
}
if (-not $Iscc -or -not (Test-Path -LiteralPath $Iscc)) {
    throw "未找到 ISCC.exe，请安装 Inno Setup 6.5+，或用 -Iscc 指定 ISCC.exe 的完整路径。"
}

& $Iscc $Iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup 编译失败。" }
$versionMatch = Select-String -LiteralPath $Iss -Pattern '^#define MyAppVersion\s+"([^"]+)"' | Select-Object -First 1
$version = if ($versionMatch) { $versionMatch.Matches[0].Groups[1].Value } else { "" }
Write-Host ""
Write-Host "构建完成：$Root\dist\转音频安装包_v$version.exe"