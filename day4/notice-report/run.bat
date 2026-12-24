@echo off
rem Weekly report: collect notices -> build report.html
rem Task Scheduler starts in System32, so move to this file's folder first
cd /d "%~dp0"

echo [%date% %time%] start >> run.log
py collect.py >> run.log 2>&1
if errorlevel 1 (
    echo [%date% %time%] collect.py failed >> run.log
    exit /b 1
)
py report.py >> run.log 2>&1
if errorlevel 1 (
    echo [%date% %time%] report.py failed >> run.log
    exit /b 1
)
rem Notify Discord only after the report was built (URL is in .env)
py notify.py >> run.log 2>&1
echo [%date% %time%] done >> run.log
