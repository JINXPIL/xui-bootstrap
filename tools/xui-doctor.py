#!/usr/bin/python3 -I
"""Read-only VPS checks. No request bodies, addresses, tokens or log lines in output."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path("/usr/local/x-ui/bin")
KEYS = ("net.core.rmem_default", "net.core.rmem_max", "net.core.wmem_default",
        "net.core.wmem_max", "net.ipv4.tcp_rmem", "net.ipv4.tcp_wmem",
        "net.ipv4.tcp_mtu_probing", "net.ipv4.tcp_congestion_control", "net.core.default_qdisc")


def read(path):
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return ""


def command(*args):
    try:
        proc = subprocess.run(args, timeout=12, capture_output=True, text=True,
                              errors="replace", env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"})
        return proc.stdout.strip() if not proc.returncode else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def counters():
    result = {}
    for filename in ("snmp", "netstat"):
        lines = read("/proc/net/" + filename).splitlines()
        for header, row in zip(lines[::2], lines[1::2]):
            names, values = header.split(), row.split()
            for name, value in zip(names[1:], values[1:]):
                key = names[0].rstrip(":") + name
                if key in ("TcpRetransSegs", "TcpOutSegs", "TcpExtTCPTimeouts", "UdpRcvbufErrors",
                           "UdpSndbufErrors", "UdpInDatagrams", "IpReasmFails") and value.isdigit():
                    result[key] = int(value)
    return result


def cpu():
    lines = read("/proc/stat").splitlines()
    return list(map(int, lines[0].split()[1:9])) if lines else []


def sample(mode, seconds):
    c, net = cpu(), counters()
    time.sleep(seconds)
    end, after = cpu(), counters()
    if mode != "network":
        total = sum(end) - sum(c)
        if total > 0 and min(len(c), len(end)) >= 8:
            print("CPU cores=%s idle=%.1f%% steal=%.1f%%" %
                  (os.cpu_count(), 100*(end[3]-c[3])/total, 100*(end[7]-c[7])/total))
        else:
            print("CPU: нет данных")
    if mode != "cpu":
        print("Прирост за", seconds, "с")
        for key in sorted(net.keys() & after.keys()):
            print(key, after[key] - net[key] if after[key] >= net[key] else "сброс")
        if not net:
            print("Нет данных /proc/net")
        for i, path in enumerate(sorted(Path("/sys/class/net").glob("*/mtu"))):
            if path.parent.name != "lo":
                print("interface", i, "MTU", read(path).strip(), "state", read(path.parent/"operstate").strip())
        print("MTU интерфейса не измеряет MTU всего пути.")


def tuning():
    files = sorted(Path("/etc/sysctl.d").glob("*.conf")) + [Path("/etc/sysctl.conf")]
    settings = {key: [] for key in KEYS}
    for path in dict.fromkeys(p.resolve() for p in files):
        for line in read(path).splitlines():
            key, _, val = line.lstrip(" -").partition("=")
            key = key.strip()
            if key in settings:
                settings[key].append(" ".join(re.split("[#;]", val)[0].split()))
    for key, values in settings.items():
        live = " ".join(read("/proc/sys/" + key.replace(".", "/")).split())
        print(key, live or "?", "записей:", len(values), "КОНФЛИКТ" if len(set(values)) > 1 else "")
    m = re.search(r"^MemTotal:\s+(\d+)", read("/proc/meminfo"), re.M)
    if m:
        mib = int(m[1]) // 1024
        print("RAM MiB", mib, "при малом запасе памяти не повышайте общие буферы" if mib <= 2048 else "")


def services():
    for unit in ("x-ui.service", "xui-warp.timer", "xui-geodata.timer"):
        print(unit, command("systemctl", "show", unit, "-p", "ActiveState", "-p", "NRestarts",
                            "-p", "ActiveEnterTimestamp") or "нет данных")
    print("NRestarts учитывает автоматические перезапуски systemd.")
    for name in ("geoip.dat", "geosite.dat"):
        try:
            st = (ROOT/name).stat()
            days = int((time.time()-st.st_mtime)//86400)
            print(name, days, "дней по mtime", "проверить" if days > 30 or not st.st_size else "")
        except OSError:
            print(name, "нет данных")


def mtu():
    print("IPv4 DF до двух DNS-узлов. Отсутствие ответа возможно при фильтрации ICMP.")
    for host in ("1.1.1.1", "8.8.8.8"):
        for size in (1500, 1420, 1360, 1280):
            output = command("ping", "-4", "-M", "do", "-c", "2", "-W", "2",
                             "-s", str(size - 28), host)
            if output:
                print(host, "ответ при размере IP-пакета", size)
                break
        else:
            print(host, "нет подтверждения или отсутствует ping")


def google():
    print("Прямой HTTPS с VPS без прокси curl. Без авторизации и загрузки файлов.")
    for host in ("gemini.google.com", "push.clients6.google.com", "content-push.googleapis.com",
                 "generativelanguage.googleapis.com", "accounts.google.com"):
        result = command("curl", "-q", "--noproxy", "*", "-s", "-o", "/dev/null", "--max-time", "8",
                         "--connect-timeout", "4", "-w", "HTTP=%{http_code} TLS=%{time_appconnect} total=%{time_total}",
                         "https://" + host + "/")
        print(host, result or "сбой DNS/сети/TLS или нет curl")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", nargs="?", default="all",
                        choices=("all", "network", "cpu", "services", "google", "udp", "tuning", "mtu"))
    parser.add_argument("seconds", nargs="?", type=int)
    args = parser.parse_args()
    if args.seconds is not None and not 1 <= args.seconds <= 600:
        parser.error("1–600 секунд")
    if args.mode == "udp":
        path = Path(__file__).resolve().with_name("xui-udp.py")
        return subprocess.call([sys.executable, "-I", str(path), str(args.seconds or 60)])
    if args.mode in ("all", "services"):
        services()
    if args.mode in ("all", "tuning"):
        tuning()
    if args.mode in ("all", "network", "cpu"):
        sample(args.mode, args.seconds or 5)
    if args.mode == "mtu":
        mtu()
    if args.mode == "google":
        google()
    return 0


if __name__ == "__main__":
    sys.exit(main())
