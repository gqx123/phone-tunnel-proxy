#!/usr/bin/env bash
# Termux 一键启动：tinyproxy(本机出口) + phone_client.py(隧道连接池)
# 前置：先编辑同目录 phone_client.py 顶部两行（PC 与 TOKEN）
set -e
cd "$(dirname "$0")"
command -v python >/dev/null || pkg install -y python
mkdir -p ~/tp
pkill tinyproxy 2>/dev/null || true
cp -f tinyproxy.conf ~/tp/tinyproxy.conf
cp -f phone_client.py ~/phone_client.py
termux-wake-lock 2>/dev/null || true
nohup tinyproxy -d -c ~/tp/tinyproxy.conf > ~/tp/tp.log 2>&1 &
sleep 2
echo "出口IP自检（应显示VPN的IP；若是手机宽带IP说明VPN分应用代理没勾Termux）："
curl -s -m 8 -x http://127.0.0.1:8080 https://ipinfo.io/ip || echo "(自检失败：tinyproxy未启动或Termux未走VPN)"
echo
exec python -u ~/phone_client.py
