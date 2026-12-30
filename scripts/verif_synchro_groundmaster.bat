@echo off
REM Compte MongoDB de l'application (homev2, docs/exploitation/04_mongo_authentification.md).
call "E:\TITAN\secrets-mongo\charger-compte.bat" titan_cockpit
if errorlevel 1 exit /b 5
REM ============================================================================
REM  Cockpit - Verification nocturne de la synchro GroundMaster -> timeline
REM  Lance par la tache planifiee « Cockpit - Verif synchro GroundMaster »
REM  chaque nuit a 04:30. LECTURE SEULE : signale les epreuves en cours / a
REM  venir dont la timeline ne correspond plus au parametrage GroundMaster
REM  (sauvegarde non fusionnee). Ne relance jamais le merge.
REM
REM  Pre-requis :
REM    - COCKPIT_PYTHON (defaut E:\TITAN\production\titan_prod\Scripts\python.exe)
REM    - COCKPIT_DIR    (defaut E:\TITAN\production\cockpit)
REM    - TITAN_ENV / MONGO_URI au niveau Machine (deja le cas en prod)
REM
REM  Logs : <COCKPIT_DIR>\logs\verif_synchro_groundmaster-YYYYMMDD.log
REM  Code retour : 0 a jour, 3 ecart (lignes DECALE / ERREUR dans le log), 1 erreur
REM ============================================================================

setlocal EnableExtensions

if "%COCKPIT_DIR%"=="" set "COCKPIT_DIR=E:\TITAN\production\cockpit"
if "%COCKPIT_PYTHON%"=="" set "COCKPIT_PYTHON=E:\TITAN\production\titan_prod\Scripts\python.exe"

if not exist "%COCKPIT_DIR%\scripts\verif_synchro_groundmaster.py" (
    echo [ERREUR] verif_synchro_groundmaster.py introuvable dans %COCKPIT_DIR%\scripts
    exit /b 1
)
if not exist "%COCKPIT_PYTHON%" (
    echo [ERREUR] Python introuvable : %COCKPIT_PYTHON%
    exit /b 1
)

for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd"') do set "TODAY=%%i"
if not exist "%COCKPIT_DIR%\logs" mkdir "%COCKPIT_DIR%\logs"
set "LOGFILE=%COCKPIT_DIR%\logs\verif_synchro_groundmaster-%TODAY%.log"

cd /d "%COCKPIT_DIR%"
"%COCKPIT_PYTHON%" -X utf8 scripts\verif_synchro_groundmaster.py %* >> "%LOGFILE%" 2>&1
set "RC=%ERRORLEVEL%"

endlocal & exit /b %RC%
