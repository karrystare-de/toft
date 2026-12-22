@echo off
rem Start toft's console, with the folder you run this in as toft's home (TOFT_HOME). Run it
rem from your work folder, not from inside toft's checkout:
rem   C:\path\to\toft\run.bat [TENANT]
rem TENANT is the level the console opens at; its switcher has the others. Anything after it
rem goes to `toft console` (--no-browser). It uses the checkout's .venv, which this makes:
rem   uv sync --all-packages --all-extras
setlocal
set "TOFT=%~dp0.venv\Scripts\toft.exe"
if not exist "%TOFT%" (
    echo error: toft is not installed in %~dp0>&2
    echo hint: run this there first: uv sync --all-packages --all-extras>&2
    exit /b 2
)
set "TOFT_HOME=%CD%"
set "TENANT=%~1"
if not defined TENANT goto start
if "%TENANT:~0,1%"=="-" (
    set "TENANT="
    goto start
)
shift
:start
set "REST="
:more
if "%~1"=="" goto run
set REST=%REST% %1
shift
goto more
:run
if defined TENANT goto tenant
"%TOFT%" console%REST%
exit /b %ERRORLEVEL%
:tenant
"%TOFT%" --tenant "%TENANT%" console%REST%
exit /b %ERRORLEVEL%
