@echo off
rem kokoro-reader: the Read Me, Kokoro server command (Windows), run from this folder.
rem   kokoro-reader setup     kokoro-reader start     kokoro-reader --help
setlocal
set "PYTHONPATH=%~dp0server;%PYTHONPATH%"
where py >nul 2>nul && (py -3 -m kokoro_reader.cli %* & exit /b)
where python >nul 2>nul && (python -m kokoro_reader.cli %* & exit /b)
where uv >nul 2>nul && (uv run --no-project -q --python 3.12 python -m kokoro_reader.cli %* & exit /b)
echo kokoro-reader needs Python 3.9+ or uv: https://docs.astral.sh/uv/getting-started/installation/
exit /b 1
