@echo off
setlocal
pushd "%~dp0.." || exit /b 1
python -m pip install -e . -r requirements-dev.txt
set "rc=%errorlevel%"
popd
exit /b %rc%
