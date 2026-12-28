@echo off
cd /d "%~dp0"
echo Installing NeuroGuard-FF. No server is needed.
python -m pip install -r requirements.txt || goto end
python install_native.py || goto end
echo Done. Reload the extension in Firefox.
:end
pause
