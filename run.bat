@echo off
rem Start toft's console, with the folder you run this in as toft's home (TOFT_HOME). Run it
rem from your work folder, not from inside toft's checkout:
rem   C:\path\to\toft\run.bat [TENANT]
rem TENANT is the level the console opens at; its switcher has the others. Anything after it
rem goes to `toft console` (--no-browser). Any other toft command, with this folder as its home:
rem   C:\path\to\toft\run.bat -- tenant create NAME
rem It uses the checkout's .venv, which this makes: uv sync --all-packages --all-extras
rem
rem A path may hold a mark that cmd reads as its own, so each one stays between quotes, and none
rem is in a ( ) block, which a `)` in it would end.
setlocal DisableDelayedExpansion
set "TOFT=%~dp0.venv\Scripts\toft.exe"
if exist "%TOFT%" goto found
echo error: toft is not installed in "%~dp0">&2
echo hint: run this there first: uv sync --all-packages --all-extras>&2
exit /b 2
:found
set "TOFT_HOME=%CD%"
set "TOFT_RUN_SCRIPT=%~f0"
set "TENANT=%~1"
if not defined TENANT goto start
if "%TENANT%"=="--" goto command
if not "%TENANT:~0,1%"=="-" goto named
set "TENANT="
goto start
:named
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
:command
set "REST="
:words
shift
if "%~1"=="" goto do
set REST=%REST% %1
goto words
:do
"%TOFT%"%REST%
exit /b %ERRORLEVEL%
