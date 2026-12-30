@echo off
REM Compte MongoDB de l'application (homev2, docs/exploitation/04_mongo_authentification.md).
call "E:\TITAN\secrets-mongo\charger-compte.bat" titan_cockpit
if errorlevel 1 exit /b 5
setlocal
chcp 65001 >nul
set "PYTHONIOENCODING=utf-8"
cd /d E:\TITAN\production\cockpit
"E:\TITAN\production\titan_prod\Scripts\python.exe" -X utf8 "anoloc_collector.py"
endlocal
exit /b 0
