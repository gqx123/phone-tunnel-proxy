#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pc_server.py - 电脑端隧道代理服务（仅 Python 标准库，asyncio）

架构：
  手机(VPN) --多条空闲连接--> 隧道端口(0.0.0.0:8123, 白名单+TOKEN认证)
  浏览器(本机) --> 代理端口(127.0.0.1:8888) --取一条空闲手机连接--> 纯字节双向转发

协议：
  1. 手机连上隧道端口后先发一行: TOKEN <密钥>\\n
  2. 电脑 5 秒内读取并用 hmac.compare_digest 比较；通过回 OK\\n 并入空闲池，
     失败直接关闭不回复
  3. 空闲期双方不发任何数据；电脑发现空闲连接断开(EOF/重置)即从池中剔除
  4. 浏览器连入时取一条可用空闲连接做纯字节双向转发；池空最多等 5 秒
  5. 手机连接被取用后不回池，由手机端补建
"""
import argparse
import asyncio
import contextlib
import hmac
import os
import socket
import sys
import time

PROXY_HOST = "127.0.0.1"        # 代理端口只绑回环，绝不绑 0.0.0.0
AUTH_TIMEOUT = 5.0              # 读 TOKEN 一行的超时
POOL_WAIT = 5.0                 # 池空时浏览器连接最多等待秒数
CHUNK = 65536


def log(event, **kw):
    """只记录事件，不记录任何流量内容。全部 ASCII，避免编码问题。"""
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    extra = " ".join(f"{k}={v}" for k, v in kw.items())
    print(f"[{ts}] {event} {extra}".rstrip(), flush=True)


class Conn:
    __slots__ = ("reader", "writer", "watcher", "ip")

    def __init__(self, reader, writer, ip):
        self.reader = reader
        self.writer = writer
        self.ip = ip
        self.watcher = None


class Proxy:
    def __init__(self, token, allowed_ips, max_forwards):
        self.token = token
        self.allowed_ips = set(allowed_ips)
        self.max_forwards = max_forwards
        self.idle = []                       # 空闲手机连接池（list[Conn]）
        self.forwards = 0                    # 当前并发转发数
        self._pool_event = asyncio.Event()   # 池变化信号
        self._all_writers = set()            # 所有存活 writer，退出时统一关闭

    # ---------- 工具 ----------
    @staticmethod
    def _keepalive(writer):
        sock = writer.get_extra_info("socket")
        if sock is None:
            return
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            if sys.platform == "win32" and hasattr(sock, "ioctl"):
                # Windows: 30 秒空闲后开始探测，每 20 秒一次
                sock.ioctl(socket.SIO_KEEPALIVE_VALS, (1, 30000, 20000))
            else:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 30)
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 20)
        except OSError:
            pass

    def _track(self, writer):
        self._all_writers.add(writer)

    def _untrack(self, writer):
        self._all_writers.discard(writer)

    def _remove_idle(self, conn):
        with contextlib.suppress(ValueError):
            self.idle.remove(conn)

    # ---------- 隧道端（手机连入） ----------
    async def handle_tunnel(self, reader, writer):
        peer = writer.get_extra_info("peername")
        ip = peer[0] if peer else "?"
        if ip not in self.allowed_ips:
            log("REJECT", src=ip, reason="not-in-whitelist")
            writer.close()
            return
        self._track(writer)
        self._keepalive(writer)
        try:
            line = await asyncio.wait_for(reader.readline(), AUTH_TIMEOUT)
        except asyncio.CancelledError:
            raise
        except Exception:
            log("AUTH_FAIL", src=ip, reason="timeout-or-error")
            writer.close()
            return
        got = line.rstrip(b"\r\n")
        expected = ("TOKEN " + self.token).encode()
        if not got or not hmac.compare_digest(got, expected):
            log("AUTH_FAIL", src=ip, reason="bad-token")
            writer.close()
            self._untrack(writer)
            return
        writer.write(b"OK\n")
        await writer.drain()
        conn = Conn(reader, writer, ip)
        conn.watcher = asyncio.create_task(self._watch_idle(conn))
        self.idle.append(conn)
        self._pool_event.set()
        log("AUTH_OK", src=ip, idle=len(self.idle), forwards=self.forwards)

    async def _watch_idle(self, conn):
        """空闲连接哨兵：手机空闲期不发数据，read 返回即代表 EOF/重置/协议违规。"""
        try:
            data = await conn.reader.read(1)
        except (ConnectionError, OSError):
            data = b""
        if data:
            log("IDLE_DROP", src=conn.ip, reason="data-while-idle(protocol-violation)")
        else:
            log("IDLE_DROP", src=conn.ip, reason="eof-or-reset")
        self._remove_idle(conn)
        conn.writer.close()
        self._untrack(conn.writer)
        self._pool_event.set()

    # ---------- 取连接 ----------
    async def acquire(self):
        """取一条可用空闲连接（跳过已断开的），池空最多等 POOL_WAIT 秒。"""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + POOL_WAIT
        while True:
            while self.idle:
                conn = self.idle.pop(0)
                if conn.watcher.done():
                    # 哨兵已判死（EOF/重置/违规），丢弃
                    conn.writer.close()
                    self._untrack(conn.writer)
                    continue
                # 取用前停掉哨兵；已读进 reader 缓冲的数据不会丢，转发时原样读出
                conn.watcher.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await conn.watcher
                if conn.writer.transport.is_closing():
                    conn.writer.close()
                    self._untrack(conn.writer)
                    continue
                return conn
            self._pool_event.clear()
            remaining = deadline - loop.time()
            if remaining <= 0:
                return None
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._pool_event.wait(),
                                       min(remaining, 0.5))

    # ---------- 代理端（浏览器连入） ----------
    async def handle_browser(self, reader, writer):
        peer = writer.get_extra_info("peername")
        ip = peer[0] if peer else "?"
        self._track(writer)
        self._keepalive(writer)
        if self.forwards >= self.max_forwards:
            log("FORWARD_BUSY", src=ip, max=self.max_forwards,
                idle=len(self.idle))
            writer.close()
            self._untrack(writer)
            return
        conn = await self.acquire()
        if conn is None:
            log("FORWARD_TIMEOUT", src=ip, waited=f"{POOL_WAIT:.0f}s",
                idle=len(self.idle), forwards=self.forwards)
            writer.close()
            self._untrack(writer)
            return
        log("FORWARD_START", src=ip, via=conn.ip, idle=len(self.idle),
            forwards=self.forwards + 1)
        await self._forward(reader, writer, conn)

    async def _forward(self, browser_r, browser_w, conn):
        self.forwards += 1
        started = time.monotonic()
        t1 = asyncio.create_task(self._pump(browser_r, conn.writer))
        t2 = asyncio.create_task(self._pump(conn.reader, browser_w))
        try:
            await asyncio.wait({t1, t2},
                               return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in (t1, t2):
                t.cancel()
            browser_w.close()
            conn.writer.close()
            self._untrack(browser_w)
            self._untrack(conn.writer)
            self.forwards -= 1
            log("FORWARD_END", dur=f"{time.monotonic() - started:.1f}s",
                idle=len(self.idle), forwards=self.forwards)

    @staticmethod
    async def _pump(src, dst):
        """单向纯字节转发：不解析、不修改。"""
        try:
            while True:
                data = await src.read(CHUNK)
                if not data:
                    break
                dst.write(data)
                await dst.drain()
        except (ConnectionError, OSError, asyncio.CancelledError):
            pass

    def shutdown(self):
        """同步关闭所有连接（Ctrl+C 退出路径中使用）。"""
        while self.idle:
            conn = self.idle.pop()
            if conn.watcher:
                conn.watcher.cancel()
            conn.writer.close()
        for w in list(self._all_writers):
            w.close()
        log("SHUTDOWN", idle=0, forwards=self.forwards)


def check_port(host, port):
    """启动前探测端口占用（Windows 下 asyncio 不用 SO_REUSEADDR，结果可靠）。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((host, port))
            return False
        except OSError:
            return True


def print_port_help(label, port):
    print(f"错误：{label}端口 {port} 已被占用，无法启动。", file=sys.stderr)
    print("请先停止占用该端口的进程，查询方法（PowerShell）：", file=sys.stderr)
    print(f"  Get-NetTCPConnection -LocalPort {port} | Select-Object OwningProcess",
          file=sys.stderr)
    print("  Get-Process -Id <上面输出的PID> | Select-Object ProcessName, Id",
          file=sys.stderr)


async def amain(args, token):
    proxy = Proxy(token,
                  [x.strip() for x in args.allowed_ip.split(",") if x.strip()],
                  args.max_forwards)
    srv_t = await asyncio.start_server(proxy.handle_tunnel,
                                       args.tunnel_host, args.tunnel_port)
    srv_p = await asyncio.start_server(proxy.handle_browser,
                                       args.proxy_host, args.proxy_port)
    log("LISTEN",
        tunnel=f"{args.tunnel_host}:{args.tunnel_port}",
        proxy=f"{args.proxy_host}:{args.proxy_port}",
        allowed=args.allowed_ip,
        max_forwards=args.max_forwards)
    try:
        await asyncio.gather(srv_t.serve_forever(), srv_p.serve_forever())
    finally:
        srv_t.close()
        srv_p.close()
        proxy.shutdown()


def main():
    p = argparse.ArgumentParser(description="手机隧道 + 本机回环代理")
    p.add_argument("--token", default=None,
                   help="认证密钥（也可用环境变量 TUNNEL_TOKEN，勿写死在代码里）")
    p.add_argument("--tunnel-host", default="0.0.0.0")
    p.add_argument("--tunnel-port", type=int, default=8123)
    p.add_argument("--proxy-host", default=PROXY_HOST)
    p.add_argument("--proxy-port", type=int, default=8888)
    p.add_argument("--allowed-ip", default="10.53.150.12",
                   help="允许的手机 IP，逗号分隔可多个")
    p.add_argument("--max-forwards", type=int, default=64,
                   help="最大并发转发数")
    args = p.parse_args()

    token = args.token or os.environ.get("TUNNEL_TOKEN")
    if not token:
        print("错误：缺少密钥。请用 --token 或环境变量 TUNNEL_TOKEN 传入。",
              file=sys.stderr)
        return 2

    for label, host, port in (("隧道", args.tunnel_host, args.tunnel_port),
                              ("代理", args.proxy_host, args.proxy_port)):
        if check_port(host, port):
            print_port_help(label, port)
            return 1

    try:
        asyncio.run(amain(args, token))
    except KeyboardInterrupt:
        print("\n收到 Ctrl+C，已优雅关闭所有连接。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
