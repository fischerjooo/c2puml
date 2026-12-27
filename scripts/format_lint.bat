@echo off
setlocal
pushd "%~dp0.." || exit /b 1
python -m ruff check --fix src tests scripts && python -m ruff format src tests scripts
set "rc=%errorlevel%"
popd
exit /b %rc%
