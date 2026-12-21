@echo off
setlocal DisableDelayedExpansion
rem This fixed launcher accepts no arguments and runs only inside Windows.
rem Use the installed Xbox app's own AUMID or let Microsoft Store offer it.
cd /d "%SystemRoot%\System32"
if errorlevel 1 exit /b 1
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command ^
  "$ErrorActionPreference = 'Stop';" ^
  "$apps = @(Get-StartApps | Where-Object { $_.AppID -is [string] -and $_.AppID -match '\AMicrosoft[.]GamingApp_8wekyb3d8bbwe![A-Za-z0-9._-]{1,64}\z' });" ^
  "$main = $apps | Where-Object { $_.AppID -eq 'Microsoft.GamingApp_8wekyb3d8bbwe!Microsoft.Xbox.App' } | Select-Object -First 1;" ^
  "if (!$main -and $apps.Count -eq 1) { $main = $apps[0] };" ^
  "if ($main) { Start-Process -FilePath ($env:SystemRoot + '\explorer.exe') -ArgumentList ('shell:AppsFolder\' + $main.AppID) }" ^
  "else { Start-Process 'ms-windows-store://pdp/?ProductId=9MV0B5HZVK9Z' }"
if errorlevel 1 (
    echo Open Microsoft Store, search for Xbox and choose the app from Microsoft.
    pause
    exit /b 1
)
