@echo off
setlocal DisableDelayedExpansion
rem Keep the title out of cmd.exe and the PowerShell command line.
set "WH_TITLE=%~dp0Title.txt"
cd /d "%SystemRoot%\System32"
if errorlevel 1 exit /b 1
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command ^
  "$ErrorActionPreference = 'Stop';" ^
  "$title = [IO.File]::ReadAllText($env:WH_TITLE, [Text.Encoding]::UTF8);" ^
  "$apps = @(Get-StartApps | Where-Object { [string]::Equals($_.Name, $title, [StringComparison]::OrdinalIgnoreCase) });" ^
  "if (!$title -or $apps.Count -ne 1) { throw 'Check the exact game name in Start.' };" ^
  "$id = $apps[0].AppID;" ^
  "if ($id -isnot [string] -or $id -notmatch '\A[A-Za-z0-9.-]{3,50}_[A-Za-z0-9]{13}![A-Za-z0-9._-]{1,64}\z') { throw 'Open this game from Xbox.' };" ^
  "Start-Process -FilePath ($env:SystemRoot + '\explorer.exe') -ArgumentList ('shell:AppsFolder\' + $id)"
if errorlevel 1 (
    echo Open Xbox or check the game name in the Windows Start menu.
    pause
    exit /b 1
)
