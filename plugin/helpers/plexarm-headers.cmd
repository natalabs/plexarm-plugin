@echo off
rem Plexarm - the Windows entry to the credential helper. Windows picks this file
rem when Claude Code runs "plexarm-headers"; macOS and Linux run the file without
rem an extension. It prints one line of JSON and always exits 0: the token
rem header, or {} (no header) when it has no token, so Claude Code offers sign-in.
rem
rem PowerShell starts with two variables and nothing else from the environment.
setlocal DisableDelayedExpansion
for /f "delims==" %%V in ('set') do if /i not "%%V"=="CLAUDE_CODE_MCP_SERVER_URL" if /i not "%%V"=="SystemRoot" set "%%V="
if exist "C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe" set "SystemRoot=C:\Windows"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0plexarm-headers.ps1" || echo {}
exit /b 0
