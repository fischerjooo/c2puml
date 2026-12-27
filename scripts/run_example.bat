@echo off
setlocal
pushd "%~dp0.." || exit /b 1
python main.py -c tests/example/config.json && ^
python main.py -c examples/controller/c2puml.yaml && ^
python main.py -c examples/controller/c2puml.yaml --profile api && ^
python main.py -c examples/controller/c2puml.yaml --profile architecture && ^
python main.py -c examples/controller/telemetry.yaml && ^
python main.py -c examples/controller/telemetry.yaml --profile timestamped
set "rc=%errorlevel%"
popd
exit /b %rc%
