@echo off
setlocal
set "SCOPE_CAPTURE_DIR=%~dp0..\captures"
set "SCOPE_LOG_DIR=%~dp0..\logs"
rem 可选：设置示波器 IP 后，服务启动即自动连接
rem set "SCOPE_HOST=192.168.1.50"
rem set "SCOPE_PORT=5555"

"C:\Program Files\Python312\python.exe" -m ds1104z_mcp.server
