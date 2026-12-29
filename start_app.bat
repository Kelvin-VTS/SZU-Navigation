@echo off
setlocal
title SZU Campus Navigation System

set "APP_URL=https://szu-navigation.streamlit.app/"
set "REPO_URL=https://github.com/Kelvin-VTS/SZU-Navigation"

echo ============================================================
echo   SZU Campus Navigation System (A* and Dijkstra)
echo   Live Web App : %APP_URL%
echo   GitHub Repo  : %REPO_URL%
echo ============================================================
echo.
echo Opening live web application in your default browser...

start "" "%APP_URL%"
endlocal
