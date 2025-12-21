@echo off
chcp 65001 >nul
echo ============================================
echo    建立乾淨的 assessment Conda 環境
echo ============================================
echo.

:: 初始化 Conda
call C:\ProgramData\anaconda3\condabin\conda.bat

:: 移除舊環境（如果存在）
echo 正在移除舊的 assessment 環境...
conda env remove -n assessment -y 2>nul

:: 建立新環境
echo.
echo 正在建立新的 assessment 環境 (Python 3.11)...
conda create -n assessment python=3.11 -y

:: 啟動環境並安裝套件
echo.
echo 正在安裝必要套件...
call conda activate assessment

pip install streamlit==1.45.1
pip install pandas==2.2.3
pip install plotly==6.5.0
pip install openpyxl==3.1.5
pip install yfinance==0.2.66
pip install pyinstaller==6.17.0
pip install pyarrow
pip install altair

echo.
echo ============================================
echo 環境建立完成！
echo.
echo 已安裝的套件：
pip list
echo.
echo 現在可以執行 build_conda.bat 進行打包
echo ============================================
pause
