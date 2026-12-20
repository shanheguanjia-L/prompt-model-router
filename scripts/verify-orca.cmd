@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0.." || exit /b 1
if defined GITHUB_ACTIONS goto python
where py.exe >nul 2>&1 || goto python
py -3 -X utf8 -u tools\orca\smoke.py
goto finish
:python
python -X utf8 -u tools\orca\smoke.py
:finish
set "result=%errorlevel%"
popd
if not defined CI pause
exit /b %result%
