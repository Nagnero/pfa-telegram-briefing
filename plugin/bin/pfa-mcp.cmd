@echo off
rem PFA MCP launcher for the Claude Code plugin. Runs the tool program that ships inside the installed PFA app.
rem Developers can point it at a source checkout with PFA_DEV_ROOT (repo folder) and PFA_PYTHON (python.exe).
setlocal
set "PFA_PY=%LOCALAPPDATA%\Programs\PFA\resources\python\python.exe"
if exist "%PFA_PY%" goto run
if not defined PFA_DEV_ROOT goto missing
if not defined PFA_PYTHON goto missing
if not exist "%PFA_PYTHON%" goto missing
set "PFA_PY=%PFA_PYTHON%"
set "PYTHONPATH=%PFA_DEV_ROOT%\core"
goto run
:missing
echo PFA is not installed. Install it with the /pfa:install skill, then reconnect this server from /mcp. 1>&2
exit /b 1
:run
"%PFA_PY%" -m pfa.mcpserver %*
exit /b %ERRORLEVEL%
