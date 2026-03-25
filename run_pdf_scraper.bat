@echo off
setlocal

REM Run the dynamic PDF scraper with uv-managed environment
python -m uv run run_pdf_scraper.py %*

if errorlevel 1 (
  echo.
  echo Failed to run with "python -m uv".
  echo If needed, try:
  echo C:\Users\ahmra\AppData\Local\Python\pythoncore-3.14-64\python.exe -m uv run run_pdf_scraper.py %*
  exit /b 1
)

endlocal
