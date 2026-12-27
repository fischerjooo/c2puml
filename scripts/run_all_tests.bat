@echo off
setlocal
pushd "%~dp0.." || exit /b 1
set "PYTHONPATH=%CD%\src;%PYTHONPATH%"

python scripts\check_tests_mapping.py && python -m pytest %*
set "rc=%errorlevel%"
popd
exit /b %rc%
