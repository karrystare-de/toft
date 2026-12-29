@echo off
rem Start toft's console, with the folder you run this in as toft's home (TOFT_HOME). Run it
rem from your work folder, not from inside toft's checkout:
rem   C:\path\to\toft\run.bat [TENANT]
rem TENANT is the level the console opens at; its switcher has the others. Anything after it
rem goes to `toft console` (--no-browser). Any other toft command, with this folder as its home:
rem   C:\path\to\toft\run.bat -- tenant create NAME
rem It uses the checkout's .venv, which this makes: uv sync --all-packages --extra all
rem
rem A path may hold a mark that cmd reads as its own, so each one stays between quotes, and none
rem is in a ( ) block, which a `)` in it would end.
setlocal DisableDelayedExpansion
set "TOFT=%~dp0.venv\Scripts\toft.exe"
if exist "%TOFT%" goto found
echo error: toft is not installed in "%~dp0">&2
echo hint: run this there first: uv sync --all-packages --extra all>&2
set "CODE=2"
goto over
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
set "CODE=%ERRORLEVEL%"
goto over
:tenant
"%TOFT%" --tenant "%TENANT%" console%REST%
set "CODE=%ERRORLEVEL%"
goto over
:command
rem All behind the first --, as it was typed: cmd takes = , ; for blanks as it counts words, and an
rem empty one for the end of them.
set REST=%*
"%TOFT%" %REST:*--=%
exit /b %ERRORLEVEL%
:over
rem A double click on this file gives it a window that closes with it. Explorer starts it with a
rem blank behind its name, which nobody types. After Ctrl-C (130) there is nothing to read.
if "%CODE%"=="0" exit /b 0
if "%CODE%"=="130" exit /b 130
setlocal EnableDelayedExpansion
set "HOW=!CMDCMDLINE:"=!"
if /i "!HOW:~-8!"=="run.bat " pause
exit /b %CODE%
