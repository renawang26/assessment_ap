@echo off
cd /d "%~dp0"
echo Starting Asset Management System...
echo.
echo Application will open in your browser at http://localhost:8501
echo Press Ctrl+C to stop the server
echo.
streamlit run streamlit_dashboard.py
pause
