@echo off
cd /d "%~dp0"
title Aura Prism 1.0 Builder

if not exist "thefen_assets" mkdir "thefen_assets"
if not exist "thefen_default_presets" mkdir "thefen_default_presets"

echo [Step 1/9] Closing running processes and cleaning old dist...
taskkill /F /IM AuraPrism.exe >nul 2>&1
taskkill /F /IM AuraPrismSettings.exe >nul 2>&1
taskkill /F /IM AuraPrismDesktopLyric.exe >nul 2>&1
taskkill /F /IM AuraPrismTaskbarLyric.exe >nul 2>&1
taskkill /F /IM AuraPrismCapsulePlayer.exe >nul 2>&1
taskkill /F /IM AuraPrismRecap.exe >nul 2>&1
taskkill /F /IM AuraPrism_Setup.exe >nul 2>&1
taskkill /F /IM ThefenMediaPlayer.exe >nul 2>&1
taskkill /F /IM ThefenSettings.exe >nul 2>&1
taskkill /F /IM ThefenDesktopLyric.exe >nul 2>&1
taskkill /F /IM ThefenTaskbarLyric.exe >nul 2>&1
taskkill /F /IM ThefenCapsulePlayer.exe >nul 2>&1
taskkill /F /IM ThefenRecap.exe >nul 2>&1
taskkill /F /IM ThefenMediaPlayer_Setup.exe >nul 2>&1
taskkill /F /IM Uninstall.exe >nul 2>&1
timeout /t 2 /nobreak >nul 2>&1

if exist "dist\AuraPrism_Setup.exe" del /f /q "dist\AuraPrism_Setup.exe" >nul 2>&1
if exist "dist\ThefenMediaPlayer_Setup.exe" del /f /q "dist\ThefenMediaPlayer_Setup.exe" >nul 2>&1
if exist "dist\Thefen*.exe" del /f /q "dist\Thefen*.exe" >nul 2>&1
if exist "build" rmdir /s /q "build"
if exist "app_payload.zip" del /f /q "app_payload.zip"

set IC=
if exist "app.ico" set IC=--icon=app.ico
if exist "thefen_assets\app.ico" set IC=--icon=thefen_assets\app.ico

set AD=--add-data "index.html;." --add-data "recap.html;." --add-data "capsule.html;." --add-data "thefen_assets;thefen_assets" --add-data "thefen_default_presets;thefen_default_presets" --add-data "others;others"
if exist "app.ico" set AD=%AD% --add-data "app.ico;."
if exist "app_icon.png" set AD=%AD% --add-data "app_icon.png;."
if exist "default_cover.png" set AD=%AD% --add-data "default_cover.png;."

set SD=--add-data "settings.html;." --add-data "thefen_assets;thefen_assets" --add-data "thefen_default_presets;thefen_default_presets"
if exist "app.ico" set SD=%SD% --add-data "app.ico;."
if exist "app_icon.png" set SD=%SD% --add-data "app_icon.png;."

echo [Step 2/9] Building AuraPrism.exe ...
python -m PyInstaller --noconfirm --onefile --windowed %IC% -n AuraPrism --hidden-import recap_window --hidden-import capsule_window %AD% app_main.py

echo [Step 3/9] Building AuraPrismSettings.exe ...
python -m PyInstaller --noconfirm --onefile --windowed %IC% -n AuraPrismSettings %SD% settings_main.py

echo [Step 4/9] Building AuraPrismDesktopLyric.exe ...
python -m PyInstaller --noconfirm --onefile --windowed %IC% -n AuraPrismDesktopLyric --add-data "desktop.html;." --add-data "thefen_assets;thefen_assets" desktop_main.py

echo [Step 5/9] Building AuraPrismTaskbarLyric.exe ...
python -m PyInstaller --noconfirm --onefile --windowed %IC% -n AuraPrismTaskbarLyric --add-data "taskbar.html;." --add-data "thefen_assets;thefen_assets" taskbar_main.py

echo [Step 6/9] Building AuraPrismCapsulePlayer.exe and AuraPrismRecap.exe ...
python -m PyInstaller --noconfirm --onefile --windowed %IC% -n AuraPrismCapsulePlayer --add-data "capsule.html;." --add-data "thefen_assets;thefen_assets" capsule_window.py
python -m PyInstaller --noconfirm --onefile --windowed %IC% -n AuraPrismRecap --add-data "recap.html;." --add-data "thefen_assets;thefen_assets" --add-data "others;others" recap_window.py

echo [Step 7/9] Building Uninstall.exe ...
python -m PyInstaller --noconfirm --onefile --windowed %IC% -n Uninstall --add-data "thefen_assets;thefen_assets" uninstaller_main.py

echo [Step 8/9] Creating app_payload.zip with folders ...
powershell -NoProfile -Command "Compress-Archive -Path 'dist\AuraPrism.exe','dist\AuraPrismSettings.exe','dist\AuraPrismDesktopLyric.exe','dist\AuraPrismTaskbarLyric.exe','dist\AuraPrismCapsulePlayer.exe','dist\AuraPrismRecap.exe','dist\Uninstall.exe','thefen_assets','thefen_default_presets','recap.html','capsule.html','desktop.html','taskbar.html','settings.html','index.html' -DestinationPath 'app_payload.zip' -Force"
if exist "app_icon.png" powershell -NoProfile -Command "Compress-Archive -Path 'app_icon.png' -Update -DestinationPath 'app_payload.zip'"
if exist "app.ico" powershell -NoProfile -Command "Compress-Archive -Path 'app.ico' -Update -DestinationPath 'app_payload.zip'"
if exist "default_cover.png" powershell -NoProfile -Command "Compress-Archive -Path 'default_cover.png' -Update -DestinationPath 'app_payload.zip'"
if exist "thefen_presets" powershell -NoProfile -Command "Compress-Archive -Path 'thefen_presets' -Update -DestinationPath 'app_payload.zip'"
if exist "player_config.json" powershell -NoProfile -Command "Compress-Archive -Path 'player_config.json' -Update -DestinationPath 'app_payload.zip'"
if exist "others" powershell -NoProfile -Command "Compress-Archive -Path 'others' -Update -DestinationPath 'app_payload.zip'"

if exist "dist\thefen_assets" rmdir /s /q "dist\thefen_assets"
mkdir "dist\thefen_assets"
xcopy /E /I /Y "thefen_assets" "dist\thefen_assets" >nul 2>&1
if not exist "dist\thefen_default_presets" mkdir "dist\thefen_default_presets"
xcopy /E /I /Y "thefen_default_presets" "dist\thefen_default_presets" >nul 2>&1
if exist "app.ico" copy /Y "app.ico" "dist\app.ico" >nul 2>&1
if exist "default_cover.png" copy /Y "default_cover.png" "dist\default_cover.png" >nul 2>&1
if exist "app_icon.png" copy /Y "app_icon.png" "dist\app_icon.png" >nul 2>&1

echo [Step 9/9] Building AuraPrism_Setup.exe ...
python -m PyInstaller --noconfirm --onefile --windowed %IC% -n AuraPrism_Setup --add-data "installer.html;." --add-data "thefen_assets;thefen_assets" --add-data "app_payload.zip;." installer_main.py

if exist "app_payload.zip" del /f /q "app_payload.zip"

echo ===================================================
echo   BUILD SUCCESS! Output: dist\AuraPrism_Setup.exe
echo ===================================================
