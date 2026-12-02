@echo off
setlocal
title Clipper
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"

if exist ".venv\Scripts\activate.bat" goto installed
echo.
echo   Clipper isn't installed in this folder yet.
echo   Follow the one-time setup steps in README.md first.
echo.
pause
exit /b 1

:installed
call ".venv\Scripts\activate.bat"

rem First run only: put a Clipper shortcut on the Desktop (works with OneDrive desktops too)
set "DESKTOP="
for /f "usebackq delims=" %%D in (`powershell -NoProfile -Command "[Environment]::GetFolderPath('Desktop')"`) do set "DESKTOP=%%D"
if not defined DESKTOP goto menu
if exist "%DESKTOP%\Clipper.lnk" goto menu
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%DESKTOP%\Clipper.lnk'); $s.TargetPath='%~f0'; $s.WorkingDirectory='%~dp0'; $s.Save()" >nul 2>&1
set "NEWSHORTCUT=1"

:menu
cls
echo.
echo   ==============================================
echo     CLIPPER  -  link in, vertical Shorts out
echo   ==============================================
if defined NEWSHORTCUT echo     (Added a Clipper shortcut to your Desktop.)
set "NEWSHORTCUT="
echo.
echo   Paste a YouTube link (right-click pastes),
echo   or drag a video file into this window.
echo.
set "LINK="
set /p "LINK=  Link: "
if not defined LINK goto menu
set "LINK=%LINK:"=%"

set "N=8"
set /p "N=  How many clips? (Enter = 8): "

set "IGFLAG="
if not exist "instagram.json" goto run
set "IG=y"
set /p "IG=  Post the clips to Instagram? (Y/n): "
if /i "%IG%"=="n" set "IGFLAG=--no-instagram"
if /i "%IG%"=="n" goto run
set "GAP=60"
echo   Spacing posts out usually works better than posting them all at once.
set /p "GAP=  Minutes between posts? (Enter = 60, minimum 3): "
set "IGFLAG=--gap %GAP%"

:run
echo.
python clipper.py "%LINK%" --clips %N% %IGFLAG%
if errorlevel 1 goto failed
echo.
echo   Done! Your clips page is open in the browser.
goto again

:failed
echo.
echo   Something went wrong - see the messages above.
echo   If it failed while downloading, YouTube may have changed something.
set "FIX="
set /p "FIX=  Type U to update the downloader, or just press Enter: "
if /i not "%FIX%"=="u" goto again
python -m pip install -U yt-dlp
echo.
echo   Downloader updated. Try the link again.

:again
echo.
set "AGAIN="
set /p "AGAIN=  Clip another video? (Y/n): "
if /i "%AGAIN%"=="n" exit /b 0
goto menu
