@echo off
title pcbridge quick control
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\pcbridge-control.ps1" %*
if errorlevel 1 pause
