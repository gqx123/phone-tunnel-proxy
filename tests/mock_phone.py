#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""模拟手机客户端（仅自测用，不是交付物）。

用法: python mock_phone.py <隧道host> <隧道port> <token> <连接数> <目标host> <目标port>
认证通过后保持连接进池；被电脑取用后充当手机侧代理：
  - HTTP 绝对形式请求 -> 改写为源形式转发到目标服务
  - CONNECT -> 回 200 后与目标端口做纯字节双向转发
"""
import asyncio
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


async def relay(src, dst):
    try:
        while True:
            data = await src.read(65536)
            if not data:
                break
            dst.write(data)
            await dst.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        try:
            dst.close()
        except Exception:
            pass


async def handle_pc(reader, writer, target):
    while True:
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = await reader.read(8192)
            if not chunk:
                return
            data += chunk
        head, rest = data.split(b"\r\n\r\n", 1)
        lines = head.split(b"\r\n")
        method, uri, _ver = lines[0].decode("latin1").split(" ", 2)
        clen = 0
        for ln in lines[1:]:
            k, _, v = ln.partition(b":")
            if k.strip().lower() == b"content-length":
                clen = int(v.strip() or 0)
        while len(rest) < clen:
            chunk = await reader.read(8192)
            if not chunk:
                return
            rest += chunk

        if method.upper() == "CONNECT":
            th, _, tp = uri.rpartition(":")
            tp = int(tp) if tp else 443
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            await writer.drain()
            tr, tw = await asyncio.open_connection(th or target[0],
                                                   tp or target[1])
            if rest:
                tw.write(rest)
                await tw.drain()
            await asyncio.gather(relay(reader, tw), relay(tr, writer),
                                 return_exceptions=True)
            return

        # 普通请求：绝对形式 -> 源形式
        if uri.lower().startswith("http://"):
            after = uri[7:]
            slash = after.find("/")
            hostport = after[:slash] if slash >= 0 else after
            path = after[slash:] if slash >= 0 else "/"
        else:
            hostport, path = uri, "/"
        th, _, tp = hostport.partition(":")
        tp = int(tp) if tp else 80
        req = [f"{method} {path} HTTP/1.1".encode()]
        host_done = False
        for ln in lines[1:]:
            low = ln.lower()
            if low.startswith(b"proxy-"):
                continue
            if not host_done and low.startswith(b"host:"):
                req.append(b"Host: " + hostport.encode())
                host_done = True
                continue
            req.append(ln)
        if not host_done:
            req.append(b"Host: " + hostport.encode())
        tr, tw = await asyncio.open_connection(th or target[0],
                                               tp or target[1])
        tw.write(b"\r\n".join(req) + b"\r\n\r\n" + rest)
        await tw.drain()
        resp = await tr.read(-1)          # 目标服务响应后即关闭连接
        writer.write(resp)
        await writer.drain()
        tw.close()


async def phone(host, port, token, target):
    try:
        reader, writer = await asyncio.open_connection(host, port)
    except (ConnectionError, OSError) as e:
        print(f"MOCK CONNECT_FAIL {e}", flush=True)
        return
    writer.write(f"TOKEN {token}\n".encode())
    await writer.drain()
    try:
        resp = await asyncio.wait_for(reader.readline(), 5)
    except asyncio.TimeoutError:
        print("MOCK AUTH_TIMEOUT", flush=True)
        return
    if resp != b"OK\n":
        print(f"MOCK AUTH_FAIL resp={resp!r}", flush=True)
        return
    print("MOCK READY", flush=True)
    await handle_pc(reader, writer, target)


async def amain():
    host, port, token, count, th, tport = sys.argv[1:7]
    count = int(count)
    results = await asyncio.gather(
        *(phone(host, int(port), token, (th, int(tport)))
          for _ in range(count)), return_exceptions=True)
    for r in results:
        if isinstance(r, BaseException):
            print(f"MOCK TASK_ERROR {r!r}", flush=True)


if __name__ == "__main__":
    asyncio.run(amain())
