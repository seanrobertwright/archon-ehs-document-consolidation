@echo off
rem Starts the local server and opens the home page (main window) and the presenter view in your default browser.
cd /d "%~dp0"
python serve.py
pause
