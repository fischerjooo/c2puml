@echo off
setlocal
if not "%~1"=="" set "PLANTUML_JAR=%~f1"
python "%~dp0render_examples.py" "%~dp0..\artifacts\output_example" --existing
exit /b %errorlevel%
