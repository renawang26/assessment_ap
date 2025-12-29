@echo off
chcp 65001 >nul
echo ============================================
echo    資產管理系統 - 打包腳本
echo ============================================
echo.

:: 檢查 Python
python --version >nul 2>&1
if errorlevel 1 (
    echo 錯誤：找不到 Python，請先安裝 Python
    pause
    exit /b 1
)

:: 檢查並安裝 PyInstaller
echo [1/4] 檢查 PyInstaller...
pip show pyinstaller >nul 2>&1
if errorlevel 1 (
    echo 正在安裝 PyInstaller...
    pip install pyinstaller
)

:: 檢查依賴
echo [2/4] 檢查依賴套件...
pip install -r requirements.txt -q

:: 清理舊的建置檔案
echo [3/4] 清理舊檔案...
if exist "build" rmdir /s /q "build"
if exist "dist" rmdir /s /q "dist"

:: 開始打包
echo [4/4] 開始打包...
echo.
pyinstaller app.spec --noconfirm

if errorlevel 1 (
    echo.
    echo ============================================
    echo 打包失敗！請檢查錯誤訊息
    echo ============================================
    pause
    exit /b 1
)

echo.
echo ============================================
echo 打包完成！
echo 執行檔位置: dist\AssetManager\AssetManager.exe
echo ============================================
echo.

:: 詢問是否開啟資料夾
set /p choice="是否開啟輸出資料夾？(Y/N): "
if /i "%choice%"=="Y" (
    explorer "dist\AssetManager"
)

pause
