@echo off
rem Aaria Desk (the Start menu entry): start the bundled brain in its own window
rem unless one already answers, then ask for tasks and run each one with the
rem Windows client in its default mode, dry-run: nothing is clicked or typed.
rem No program of its own: cmd.exe runs this, and the brain runs through
rem freefall-brain.cmd (python.exe -I -B).
setlocal EnableExtensions DisableDelayedExpansion
title Aaria Desk
set "HERE=%~dp0"
rem "freefall.cmd wake" (the "Aaria Desk (Hey Aaria)" Start menu entry): hands-free.
if /i "%~1"=="wake" set "AARIA_WAKE=on"
rem Replies are read aloud unless AARIA_SPEAK=off (a laptop with no voice for
rem the language says so once, in text).
if /i not "%AARIA_SPEAK%"=="off" set "AARIA_SPEAK=on"
set "CLIENT=%HERE%bin\freefall-windows.exe"

echo Aaria Desk, a Pranix AI Labs product (built on Freefall, MIT).
echo Windows preview: Aaria Desk plans each task and shows what it would do.
echo It does not click or type yet.
echo.

rem Is a brain answering? --fake: fake backends, so the check installs no
rem input hooks and captures nothing from the screen; without --text it only
rem connects, and exits 0 when the brain answers and 1 when none does. Any
rem other code (2, 4 and up, or negative when Windows cannot load or stops the
rem client) means the client itself failed: stop and say so, never "ready".
rem An ERRORLEVEL variable in the environment would hide the real code.
set "ERRORLEVEL="
rem The owner token of the brain this launcher starts (below). One left in
rem the environment from elsewhere would make the client refuse every brain.
set "FREEFALL_OWNER_TOKEN="
set "FREEFALL_OWNER_BRAIN="
if not exist "%CLIENT%" goto no_client
"%CLIENT%" --fake >nul 2>&1
set "CODE=%errorlevel%"
if "%CODE%"=="0" goto ready
rem 3: another Aaria Desk's brain answers and serves only the Aaria Desk that
rem started it. A second brain could not get the port: say so instead.
if "%CODE%"=="3" goto other_freefall
if not "%CODE%"=="1" goto client_failed
rem No brain answers: start one, but only when its files are there. A brain
rem that already answers needs none of them.
set "MISSING=%HERE%freefall-brain.cmd"
if not exist "%MISSING%" goto missing
set "MISSING=%HERE%brain\python\python.exe"
if not exist "%MISSING%" goto missing
rem A fresh 32-byte owner token for the brain started here. The brain reads
rem it once (FREEFALL_OWNER_TOKEN) and every client run below proves it holds
rem the same token and checks the brain's answer before anything is sent, so
rem a program that only holds the port gets nothing (same handshake as the
rem Mac app). The check below waits for that proof, not for any reply.
for /f "delims=" %%t in ('call "%MISSING%" -I -B -c "import secrets; print(secrets.token_hex(32))"') do set "FREEFALL_OWNER_TOKEN=%%t"
if not defined FREEFALL_OWNER_TOKEN goto no_token
set "FREEFALL_OWNER_BRAIN=ws://127.0.0.1:8765/v1/session"
echo Starting the Aaria Desk brain in its own window...
rem --only-named-hosted: a key in the environment alone never picks a hosted
rem safety checker or speech-to-text (as the client's own brain start).
start "Aaria Desk brain" /min "%HERE%freefall-brain.cmd" --only-named-hosted
for /l %%i in (1,1,60) do (
  timeout /t 1 /nobreak >nul
  "%CLIENT%" --fake >nul 2>&1 && goto ready
)
echo The brain did not answer within a minute. Open the "Aaria Desk brain"
echo window on the taskbar to see why.
pause
exit /b 1

:other_freefall
echo Aaria Desk is already running: its brain serves only the Aaria Desk that
echo started it. Close the "Aaria Desk brain" window on the taskbar (and the
echo other Aaria Desk window), then start Aaria Desk again.
goto stop

:no_token
echo Aaria Desk cannot start its brain: the bundled Python made no owner token:
echo   "%MISSING%"
echo Reinstall Aaria Desk to put it back.
goto stop

:no_client
echo Aaria Desk cannot start: the Windows client is missing:
echo   "%CLIENT%"
echo Reinstall Aaria Desk to put it back.
goto stop

:client_failed
echo Aaria Desk cannot start: the Windows client exited with code %CODE%:
echo   "%CLIENT%"
echo Run that file in a terminal to see the error, or reinstall Aaria Desk.
goto stop

:missing
echo Aaria Desk cannot start its brain: this file is missing:
echo   "%MISSING%"
echo Reinstall Aaria Desk to put it back.
goto stop

:stop
pause
exit /b 1

:ready
echo Aaria Desk is ready. Esc twice stops a task.
echo The brain keeps running in its own window; close that window to stop it.
echo Just speak your task (Telugu, Hindi or English), or start typing it and
echo press Enter. Your voice is turned into text on this laptop; it is not sent.
echo For hands-free "Hey Aaria", open "Aaria Desk (Hey Aaria)" from the Start menu.
echo.
rem UTF-8, so a spoken Telugu or Hindi request reaches the client intact.
chcp 65001 >nul
set "PYTHONIOENCODING=utf-8"
set "HEARD=%TEMP%\aaria-desk-heard.txt"
set "PY=%HERE%brain\python\python.exe"
set "SPOKEN=%TEMP%\aaria-desk-reply.txt"
rem AARIA_MODE=guide: Aaria explains and points, and never clicks or types.
set "AARIA_MODE_ARG="
if /i "%AARIA_MODE%"=="guide" set "AARIA_MODE_ARG=--mode guide"
rem AARIA_SPEAK (on unless "off"): replies are read aloud with a Windows voice (te, hi or en).
rem AARIA_WAKE=on: hands-free. Say "Hey Aaria", then the task (on this laptop).
if /i "%AARIA_WAKE%"=="on" goto wake

:ask
rem Aaria listens as soon as it asks (no Enter needed); a key pressed switches
rem to typing. Exit 3: the speech model is missing. Anything else: ask again.
echo.
echo What should Aaria Desk do?
"%PY%" -I -B -m freefall.cli hear --or-type --wait 60 --language "%AARIA_LANGUAGE%" > "%HEARD%"
set "CODE=%ERRORLEVEL%"
if "%CODE%"=="3" goto need_model
if not "%CODE%"=="0" goto ask
set "TASK="
set /p TASK=<"%HEARD%"
del "%HEARD%" >nul 2>&1
if not defined TASK goto ask
setlocal EnableDelayedExpansion
echo Task: !TASK!
endlocal
goto run_task

:run_task
rem Delayed expansion keeps & | < > ^ in the task as text; quotes are dropped
rem so the task stays one argument.
setlocal EnableDelayedExpansion
set "TASK=!TASK:"=!"
if /i "!AARIA_SPEAK!"=="on" (
  rem Replies read aloud: the client's output goes to a file, then
  rem freefall speak shows it and reads each say line with a Windows voice.
  "!CLIENT!" !AARIA_MODE_ARG! --text "!TASK!" > "!SPOKEN!"
  "!PY!" -I -B -m freefall.cli speak --language "!AARIA_LANGUAGE!" < "!SPOKEN!"
  del "!SPOKEN!" >nul 2>&1
) else (
  "!CLIENT!" !AARIA_MODE_ARG! --text "!TASK!"
)
endlocal
echo.
goto ask

:wake
echo Hands-free: say "Hey Aaria", wait for the beep, then say your task.
echo The line below shows what Aaria hears ("quiet" until you speak).
echo Close this window to stop.
"%PY%" -I -B -m freefall.cli hear --wake --language "%AARIA_LANGUAGE%" > "%HEARD%"
set "CODE=%ERRORLEVEL%"
if "%CODE%"=="3" goto need_model
if "%CODE%"=="4" goto ask
if not "%CODE%"=="0" goto wake
set "TASK="
set /p TASK=<"%HEARD%"
del "%HEARD%" >nul 2>&1
if not defined TASK goto wake
setlocal EnableDelayedExpansion
echo You said: !TASK!
set "TASK=!TASK:"=!"
if /i "!AARIA_SPEAK!"=="on" (
  rem Replies read aloud: the client's output goes to a file, then
  rem freefall speak shows it and reads each say line with a Windows voice.
  "!CLIENT!" !AARIA_MODE_ARG! --text "!TASK!" > "!SPOKEN!"
  "!PY!" -I -B -m freefall.cli speak --language "!AARIA_LANGUAGE!" < "!SPOKEN!"
  del "!SPOKEN!" >nul 2>&1
) else (
  "!CLIENT!" !AARIA_MODE_ARG! --text "!TASK!"
)
endlocal
echo.
goto wake

:need_model
echo Speaking needs the on-device speech model (about 250 MB, downloaded once,
echo checked against its fingerprint). After that your voice never leaves
echo this laptop.
set "OK="
set /p "OK=Download it now? (Y/N) "
if /i not "%OK%"=="Y" goto ask
"%PY%" -I -B -m freefall.cli speech-model install whisper:small
goto ask
