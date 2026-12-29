@echo off
setlocal
title Campus Navigation System (A* Pathfinding)

set "ROOT_DIR=%~dp0"
set "APP_DIR=%ROOT_DIR%campus_nav"
set "VENV_STREAMLIT=%ROOT_DIR%.venv\Scripts\streamlit.exe"

echo ============================================================
echo   Campus Map Navigation System (A* and Dijkstra)
echo   Browser URL: http://localhost:8501
echo   Press Ctrl+C or close this window to stop the server.
echo ============================================================
echo.

cd /d "%APP_DIR%"

if exist "%VENV_STREAMLIT%" (
    "%VENV_STREAMLIT%" run app.py --server.port 8501 --browser.gatherUsageStats false
    goto :done
)

where streamlit >nul 2>nul
if %errorlevel%==0 (
    streamlit run app.py --server.port 8501 --browser.gatherUsageStats false
    goto :done
)

echo [ERROR] Streamlit not found in .venv or PATH.
echo Please run:
echo   python -m venv .venv
echo   .venv\Scripts\pip.exe install -r campus_nav\requirements.txt
echo.
pause
exit /b 1

:done
if errorlevel 1 (
    echo.
    echo [INFO] Application exited with an error. Check logs above.
    pause
)
