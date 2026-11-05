@echo off
rem Native-messaging host for the "Friday for Amizone" extension. Chrome/Brave start this; it reads stdin and writes
rem stdout, so nothing else may print here. Registered by: .venv\Scripts\python -m friday.amizone.extension_setup
cd /d "%~dp0..\.."
"%~dp0..\..\.venv\Scripts\python.exe" -E -s -m friday.amizone.native_host %*
