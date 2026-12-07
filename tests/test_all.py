#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pc_server 自测编排（临时文件，不是交付物）。

验证项：认证成功 / 认证失败 / 白名单拒绝 / HTTP 转发 / CONNECT 转发 / 空池超时。
用临时端口(18123/18887 等)跑，不占用正式的 8123/8888。
"""
import asyncio
import ast
import contextlib
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TOK = "selftest-local-token"
BASE = os.path.dirname(os.path.abspath(__file__))
PC = os.path.join(os.path.dirname(BASE), "pc_server.py")
MOCK = os.path.join(BASE, "mock_phone.py")
LOGS = os.path.join(BASE, "logs")

TUN1, PRX1 = 18123, 18887      # 主实例：白名单 127.0.0.1（模拟手机也来自本机）
TUN2 = 18124                   # 白名单实例：白名单 203.0.113.7（TEST-NET），本机连入应被拒
TUN3, PRX3 = 18125, 18889      # 空池实例：无任何手机连接
TGT = 19080                    # 目标 HTTP 服务

results = []


def check(name, ok, extra=""):
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + ((" | " + extra) if extra else ""),
          flush=True)


def start_target():
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            body = ("HELLO_FROM_TARGET " + self.path).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", TGT), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def spawn(name, *args):
    os.makedirs(LOGS, exist_ok=True)
    logf = open(os.path.join(LOGS, name + ".log"), "w", encoding="utf-8")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.Popen([sys.executable, *args], stdout=logf,
                            stderr=subprocess.STDOUT, env=env)


async def auth_probe(port, token_line, timeout=6.0):
    """用独立子进程模拟手机连隧道端口发认证行，返回 (状态, 回复)。"""
    p = await asyncio.create_subprocess_exec(
        sys.executable, os.path.join(BASE, "probe_client.py"),
        "127.0.0.1", str(port), token_line, "5",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out = await asyncio.wait_for(p.stdout.readline(), timeout + 3)
    except asyncio.TimeoutError:
        p.kill()
        return "no-result", b""
    await p.wait()
    parts = out.decode("utf-8", "replace").split()
    if len(parts) >= 2 and parts[0] == "RESULT":
        if parts[1] == "ok" and len(parts) > 2:
            with contextlib.suppress(Exception):
                return "ok", ast.literal_eval(" ".join(parts[2:]))
        return parts[1], b""
    return "no-result", out


async def proxy_probe(port, payload=None, read_timeout=10):
    """连代理端口，可选发送 payload，返回 (状态, 回复)。"""
    r, w = await asyncio.open_connection("127.0.0.1", port)
    try:
        if payload:
            w.write(payload)
            await w.drain()
        data = await asyncio.wait_for(r.read(65536), read_timeout)
        return ("ok", data) if data else ("closed", b"")
    except asyncio.TimeoutError:
        return "timeout", b""
    except (ConnectionError, OSError):
        return "closed", b""
    finally:
        try:
            w.close()
        except Exception:
            pass


async def main():
    httpd = start_target()
    p1 = spawn("pc1", PC, "--token", TOK, "--tunnel-port", str(TUN1),
               "--proxy-port", str(PRX1), "--allowed-ip", "127.0.0.1")
    p2 = spawn("pc2", PC, "--token", TOK, "--tunnel-port", str(TUN2),
               "--proxy-port", "18888", "--allowed-ip", "203.0.113.7")
    p3 = spawn("pc3", PC, "--token", TOK, "--tunnel-port", str(TUN3),
               "--proxy-port", str(PRX3), "--allowed-ip", "127.0.0.1")
    await asyncio.sleep(1.2)
    mock = spawn("mock", MOCK, "127.0.0.1", str(TUN1), TOK, "8",
                 "127.0.0.1", str(TGT))
    await asyncio.sleep(1.5)

    try:
        # 1. 认证失败：错误密钥 -> 直接关闭、无任何回复
        st, data = await auth_probe(TUN1, "TOKEN wrong-token")
        check("认证失败-错误密钥被关闭且无回复",
              st == "closed" and b"OK" not in data, f"state={st}")

        # 2. 认证成功
        st, data = await auth_probe(TUN1, "TOKEN " + TOK)
        check("认证成功返回OK", st == "ok" and data == b"OK\n",
              f"state={st} data={data!r}")
        await asyncio.sleep(0.8)   # 留时间让哨兵剔除上面已关闭的探测连接

        # 3. 白名单：来源 127.0.0.1 不在 pc2 白名单 -> 立即关闭
        st, data = await auth_probe(TUN2, "TOKEN " + TOK)
        check("白名单拒绝非允许IP", st == "closed" and b"OK" not in data,
              f"state={st}")

        # 4. HTTP 转发（绝对形式请求 -> 手机侧代理 -> 目标服务）
        req = (f"GET http://127.0.0.1:{TGT}/hello HTTP/1.1\r\n"
               f"Host: 127.0.0.1:{TGT}\r\nConnection: close\r\n\r\n").encode()
        st, resp = await proxy_probe(PRX1, req)
        check("HTTP经代理转发", st == "ok" and b"HELLO_FROM_TARGET /hello" in resp,
              f"state={st} resp={resp[:80]!r}")

        # 5. CONNECT 转发（HTTPS 风格隧道）
        r, w = await asyncio.open_connection("127.0.0.1", PRX1)
        try:
            w.write(f"CONNECT 127.0.0.1:{TGT} HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{TGT}\r\n\r\n".encode())
            await w.drain()
            line = await asyncio.wait_for(r.readline(), 10)
            await r.readline()          # 消费 200 响应剩余的空行
            w.write(f"GET /connect-test HTTP/1.0\r\n"
                    f"Host: 127.0.0.1:{TGT}\r\n\r\n".encode())
            await w.drain()
            try:
                body = await asyncio.wait_for(r.read(-1), 10)
            except asyncio.TimeoutError:
                body = b""
            ok = line.startswith(b"HTTP/1.1 200") and \
                b"HELLO_FROM_TARGET /connect-test" in body
            check("CONNECT隧道转发", ok,
                  f"line={line!r} body={body[:60]!r}")
        finally:
            w.close()

        # 6. 空池：实例3没有任何手机连接，浏览器连接应等约 5 秒后被关
        t0 = time.monotonic()
        st, data = await proxy_probe(PRX3, read_timeout=10)
        dur = time.monotonic() - t0
        check("空池等待5秒后关闭浏览器连接",
              st == "closed" and 4.0 <= dur <= 8.0,
              f"dur={dur:.1f}s state={st}")
    finally:
        for p in (p1, p2, p3, mock):
            p.terminate()
        httpd.shutdown()
        await asyncio.sleep(0.5)

    passed = sum(1 for x in results if x)
    print(f"SUMMARY {passed}/{len(results)} passed", flush=True)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
