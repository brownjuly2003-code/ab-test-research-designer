@echo off
python "%~dp0verify_all.py" %*
exit /b %errorlevel%
