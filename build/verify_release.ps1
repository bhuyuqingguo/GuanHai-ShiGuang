# Release verification: structure / launch / shortcut / residency (name-agnostic)
param(
    [string]$AppDir = "dist\GuanHaiShiGuang",
    [string]$ExeName = "GuanHaiShiGuang.exe"
)
$ErrorActionPreference = "Stop"

# 1) Exactly two top-level entries: one exe + one folder
$top = Get-ChildItem $AppDir
$exe = $top | Where-Object { $_.Name -eq $ExeName }
$dirs = $top | Where-Object { $_.PSIsContainer }
if ($top.Count -ne 2 -or -not $exe -or $dirs.Count -ne 1) {
    throw "Bad top-level structure: $($top.Name -join ', ')"
}
$folderSize = ($dirs[0] | Get-ChildItem -Recurse -File | Measure-Object Length -Sum).Sum
$totalMB = (($exe.Length + $folderSize) / 1MB).ToString("0.0")
Write-Host "STRUCTURE_OK exe=$($exe.Name) folder=$($dirs[0].Name) total=${totalMB}MB"

# 2) Launch and wait for the main window (title contains version marker)
Add-Type @'
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class WindowProbe {
    public delegate bool EnumWindowsProc(IntPtr hwnd, IntPtr lParam);
    [DllImport("user32.dll")]
    public static extern bool EnumWindows(EnumWindowsProc cb, IntPtr lParam);
    [DllImport("user32.dll")]
    public static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern int GetWindowText(IntPtr hwnd, StringBuilder sb, int max);
    public static string FindTitlePart(string part) {
        string found = null;
        EnumWindows((hwnd, lParam) => {
            if (!IsWindowVisible(hwnd)) return true;
            var sb = new StringBuilder(256);
            if (GetWindowText(hwnd, sb, sb.Capacity) > 0 && sb.ToString().Contains(part)) {
                found = sb.ToString();
                return false;
            }
            return true;
        }, IntPtr.Zero);
        return found;
    }
}
'@
$desktop = [Environment]::GetFolderPath("Desktop")
$launchTime = Get-Date

$proc = Start-Process -FilePath (Resolve-Path (Join-Path $AppDir $ExeName)) -PassThru
$windowFound = $false
try {
    for ($i = 0; $i -lt 60; $i++) {
        if ($proc.HasExited) { throw "App exited early, code=$($proc.ExitCode)" }
        Start-Sleep -Seconds 1
        $title = [WindowProbe]::FindTitlePart("v0.0.28")
        if ($title) {
            $windowFound = $true
            break
        }
    }
    if (-not $windowFound) { throw "Main window never appeared" }
    Write-Host "WINDOW_OK"

    # 3) A desktop shortcut was created/updated while the app ran
    $freshLinks = @()
    for ($i = 0; $i -lt 15 -and $freshLinks.Count -eq 0; $i++) {
        $freshLinks = @(Get-ChildItem $desktop -Filter "*.lnk" | Where-Object { $_.LastWriteTime -ge $launchTime } | Select-Object -ExpandProperty Name)
        if ($freshLinks.Count -eq 0) { Start-Sleep -Seconds 1 }
    }
    if ($freshLinks.Count -eq 0) {
        $all = @(Get-ChildItem $desktop -Filter "*.lnk" | Select-Object -ExpandProperty Name)
        throw "No fresh desktop shortcut. All .lnk on desktop: $($all -join ', ')"
    }
    Write-Host "SHORTCUT_OK $($freshLinks -join ', ')"

    # 4) Process keeps running (tray / taskbar residency)
    Start-Sleep -Seconds 2
    if ($proc.HasExited) { throw "Process exited, not resident" }
    Write-Host "RESIDENT_OK pid=$($proc.Id)"
}
finally {
    if (-not $proc.HasExited) { taskkill /PID $proc.Id /T /F | Out-Null }
}
Write-Host "VERIFY_ALL_PASS"
