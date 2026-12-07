#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""手机端隧道客户端（Termux，纯标准库）。

启动前必须改顶部两行：
  PC    -> 电脑的局域网 IP
  TOKEN -> 与电脑端 --token 一致的密钥

行为：维持 POOL 条到电脑 8123 端口的空闲连接（TOKEN 认证入池）；
被电脑取用后，把电脑发来的首块字节转给本机 tinyproxy(8080)，
之后双向管道；连接用完不回池，worker 自动补建新连接。
"""
import asyncio, socket, time
PC = ("你的电脑局域网IP", 8123)
TOKEN = "你的TOKEN"
LOCAL = ("127.0.0.1", 8080)
POOL = 16

def log(m):
    print(time.strftime("%H:%M:%S"), m, flush=True)

def keepalive(w):
    s = w.get_extra_info("socket")
    if s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        for n, v in (("TCP_KEEPIDLE", 30), ("TCP_KEEPINTVL", 10), ("TCP_KEEPCNT", 3)):
            if hasattr(socket, n):
                try:
                    s.setsockopt(socket.IPPROTO_TCP, getattr(socket, n), v)
                except OSError:
                    pass

async def pipe(r, w):
    try:
        while True:
            d = await r.read(65536)
            if not d:
                break
            w.write(d)
            await w.drain()
    except Exception:
        pass
    finally:
        try:
            w.close()
        except Exception:
            pass

async def relay(first, r, w):
    try:
        lr, lw = await asyncio.open_connection(*LOCAL)
    except Exception as e:
        log("连不上本机tinyproxy: %r" % (e,))
        w.close()
        return
    lw.write(first)
    await lw.drain()
    await asyncio.gather(pipe(r, lw), pipe(lr, w))

async def worker(i):
    delay = 1
    while True:
        try:
            r, w = await asyncio.wait_for(asyncio.open_connection(*PC), 10)
            keepalive(w)
            w.write(("TOKEN %s\n" % TOKEN).encode())
            await w.drain()
            line = await asyncio.wait_for(r.readline(), 10)
            if line.strip() != b"OK":
                log("[%d] 认证失败，5秒后重试" % i)
                w.close()
                await asyncio.sleep(5)
                continue
            delay = 1
            log("[%d] 已就绪，等待使用" % i)
            first = await r.read(65536)
            if not first:
                w.close()
                continue
            log("[%d] 被使用，转发中" % i)
            asyncio.create_task(relay(first, r, w))
        except Exception as e:
            log("[%d] 连接失败: %r，%d秒后重试" % (i, e, delay))
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)

async def main():
    await asyncio.gather(*(worker(i) for i in range(POOL)))

asyncio.run(main())
