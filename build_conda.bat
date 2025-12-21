@echo off
chcp 65001 >nul
echo ============================================
echo    資產管理系統 - 打包腳本
echo    使用 Conda 環境: assessment_clean
echo ============================================
echo.

:: 初始化並啟動 Conda 環境
echo 正在啟動 assessment_clean Conda 環境...
call C:\ProgramData\anaconda3\condabin\conda.bat activate assessment_clean
if errorlevel 1 (
    echo 錯誤：無法啟動 assessment_clean Conda 環境
    echo 請先執行 setup_env.bat 建立環境
    pause
    exit /b 1
)

:: 檢查 Python
echo 已啟動 Conda 環境: assessment_clean
python --version
if errorlevel 1 (
    echo 錯誤：找不到 Python
    pause
    exit /b 1
)

:: 清理舊的建置檔案
echo [1/2] 清理舊檔案...
if exist "build" rmdir /s /q "build"
if exist "dist" rmdir /s /q "dist"

:: 開始打包
echo [2/2] 開始打包...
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
