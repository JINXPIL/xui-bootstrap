#!/usr/bin/env python3
"""Read-only Xray UDP diagnostics. Run on the VPS: sudo python3 -I xui-udp.py 60."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import time


def read(path):
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return ""


def sockets(output):
    for line in output.splitlines():
        if '"xray' not in line:
            continue
        owner = re.search(r'"xray[^"]*",pid=(\d+),fd=(\d+)', line)
        cookie = re.search(r'\bsk:([0-9a-fA-F]+)', line)
        mem = re.search(r'skmem:\(r\d+,rb(\d+),.*?,d(\d+)\)', line)
        port = re.search(r':(\d+)$', line.split()[3]) if len(line.split()) >= 5 else None
        if owner and cookie and mem and port:
            yield (owner[1], owner[2], cookie[1]), int(port[1]), int(mem[1]), int(mem[2])


def warp_match(port, endpoint):
    if not endpoint:
        return "?"
    binary = shutil.which("conntrack")
    if not binary:
        return "?"
    try:
        result = subprocess.run([binary, "-L", "-p", "udp", "--sport", str(port)],
                                capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        return "?"
    if result.returncode:
        return "?"
    for line in result.stdout.splitlines():
        dst = re.search(r'\bdst=(\S+)\s+sport=(\d+)\s+dport=(\d+)', line)
        if dst and int(dst[2]) == port and dst[1] + ":" + dst[3] == endpoint:
            return "совпадение"
    return "не видно"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seconds", nargs="?", type=int, default=60)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 600:
        parser.error("Допустимо от 1 до 600 секунд")
    if os.geteuid() != 0 or not shutil.which("ss"):
        parser.error("Нужны root и ss (iproute2)")
    for name in ("rmem_default", "rmem_max"):
        print(name, read("/proc/sys/net/core/" + name).strip() or "?")
    env = read("/etc/x-ui-bootstrap/warp.env")
    ep = re.search(r"""(?m)^WARP_ENDPOINT=['"]?([0-9.]+:\d+)['"]?\s*$""", env)
    endpoint = ep[1] if ep else ""
    print("WARP — совпадение UDP-потока по локальному порту и адресу назначения.")
    print("? — нет данных. Первый замер каждого сокета задаёт базу.")
    previous = {}
    start = time.monotonic()
    while True:
        result = subprocess.run(["ss", "-H", "-O", "-u", "-a", "-n", "-p", "-m", "-e"],
                                text=True, capture_output=True, timeout=10)
        if result.returncode:
            raise SystemExit("Ошибка ss. Проверьте iproute2.")
        current = {}
        for key, port, rb, drops in sockets(result.stdout):
            current[key] = drops
            delta = drops - previous[key] if key in previous else None
            if delta is None or delta:
                change = "база" if delta is None else f"{delta:+d}"
                print(time.strftime("%T"), f"pid={key[0]} fd={key[1]} порт={port}",
                      f"rb={rb} drops={drops} ({change}) WARP={warp_match(port, endpoint)}",
                      flush=True)
        for key in previous.keys() - current.keys():
            print(f"pid={key[0]} fd={key[1]} сокет исчез", flush=True)
        if not current and not previous:
            print("UDP-сокеты Xray не найдены или формат ss не поддерживается.", flush=True)
        previous = current
        remaining = args.seconds - (time.monotonic() - start)
        if remaining <= 0:
            break
        time.sleep(min(2, remaining))
    print("Готово. Между замерами возможны кратковременные соединения.")


if __name__ == "__main__":
    main()
