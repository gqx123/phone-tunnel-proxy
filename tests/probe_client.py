#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""认证探测客户端（仅自测用）：独立进程模拟手机发 TOKEN 行。
用法: python probe_client.py <host> <port> <token行内容(不含\\n)> <读超时秒>
输出: RESULT ok <repr(data)> | RESULT closed | RESULT timeout | RESULT conn-error <e>
"""
import asyncio
import sys


async def main():
    host, port, line, timeout = sys.argv[1], int(sys.argv[2]), sys.argv[3], float(sys.argv[4])
    try:
        r, w = await asyncio.open_connection(host, port)
    except OSError as e:
        print(f"RESULT conn-error {e!r}", flush=True)
        return
    try:
        w.write((line + "\n").encode())
        await w.drain()
        data = await asyncio.wait_for(r.read(64), timeout)
        print(f"RESULT {'ok' if data else 'closed'} {data!r}", flush=True)
    except asyncio.TimeoutError:
        print("RESULT timeout", flush=True)
    finally:
        w.close()


if __name__ == "__main__":
    asyncio.run(main())
