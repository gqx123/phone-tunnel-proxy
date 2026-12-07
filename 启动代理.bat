@echo off
title 隧道代理服务端
cd /d E:\Ai\temp
netstat -ano | findstr /R /C:":8123 .*LISTENING" >nul 2>&1
if not errorlevel 1 (
  echo [提示] 隧道代理已在运行，无需重复启动。
  pause
  exit /b
)
echo 正在启动隧道代理（8123 端口），关闭此窗口即停止服务...
python pc_server.py --token Xq7Lm2Vt9Rk4Zp8Wc3Hn6Yb
echo.
echo 服务已退出。
pause