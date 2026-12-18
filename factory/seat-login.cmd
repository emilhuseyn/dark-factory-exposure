@echo off
title BAND seat login - Claude
set "CLAUDE_CONFIG_DIR=%USERPROFILE%\.df-seat-claude"
echo.
echo  Claude login for the BAND seats (separate profile: %CLAUDE_CONFIG_DIR%)
echo  1) pick a theme, Enter   2) choose the Claude subscription login   3) sign in in the browser
echo  4) when you see the Claude prompt, type /exit
echo.
claude
echo.
echo  Done. You can close this window.
pause
