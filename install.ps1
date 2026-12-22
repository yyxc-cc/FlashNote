# KANO闪记（FlashNote） 安装脚本（当前用户，免管理员）
#
#   安装：  powershell -ExecutionPolicy Bypass -File install.ps1
#   卸载：  powershell -ExecutionPolicy Bypass -File install.ps1 -Uninstall
#   不要桌面图标：  加 -NoDesktop
#
# 快捷方式由 exe 自己用 IShellLink 生成（Windows 才会认）；
# 这个脚本只负责把 exe 放到位、再把参数递过去。

param(
    [switch]$Uninstall,
    [switch]$NoDesktop
)

$ErrorActionPreference = 'Stop'

$AppName    = 'KANO闪记'
$LegacyName = '闪记 FlashNote'
$ExeName    = 'FlashNote.exe'
$InstallDir = Join-Path $env:LOCALAPPDATA 'Programs\FlashNote'
$ExePath    = Join-Path $InstallDir $ExeName
$StartMenu  = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\$AppName.lnk"
$Desktop    = Join-Path ([Environment]::GetFolderPath('Desktop')) "$AppName.lnk"

if ($Uninstall) {
    if (Test-Path $ExePath) {
        & $ExePath --uninstall | Out-Null
    } else {
        if (Test-Path $StartMenu) { Remove-Item $StartMenu -Force }
        if (Test-Path $Desktop)   { Remove-Item $Desktop -Force }
        Remove-Item 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\FlashNote' -Recurse -Force -ErrorAction SilentlyContinue
        Remove-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name FlashNote -ErrorAction SilentlyContinue
        if (Test-Path $InstallDir) { Remove-Item $InstallDir -Recurse -Force }
    }
    Write-Host '已卸载。笔记数据与配置没有动：'
    Write-Host "  配置  $env:APPDATA\FlashNote"
    return
}

$source = Join-Path $PSScriptRoot "dist\$ExeName"
if (-not (Test-Path $source)) { $source = Join-Path $PSScriptRoot $ExeName }
if (-not (Test-Path $source)) { throw "找不到 $ExeName" }

Get-Process FlashNote -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 500

New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
Copy-Item $source $ExePath -Force
Write-Host "已安装到 $ExePath"

if ($NoDesktop) {
    & $ExePath --install --no-desktop | Out-Null
} else {
    & $ExePath --install | Out-Null
}

if (-not (Test-Path $StartMenu)) { throw '快捷方式没生成，安装失败' }
$legacyPaths = @(
    (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\$LegacyName.lnk"),
    (Join-Path ([Environment]::GetFolderPath('Desktop')) "$LegacyName.lnk")
)
foreach ($lp in $legacyPaths) {
    if (Test-Path $lp) { Remove-Item $lp -Force -ErrorAction SilentlyContinue }
}
Write-Host "开始菜单：$StartMenu"
if (-not $NoDesktop) { Write-Host "桌面图标：$Desktop" }
Write-Host '开机自启：HKCU\...\Run\FlashNote'
Write-Host "卸载入口：设置 → 应用 → $AppName"

Start-Process -FilePath $ExePath -ErrorAction SilentlyContinue
Write-Host '已启动。热键 Alt+Z。'
