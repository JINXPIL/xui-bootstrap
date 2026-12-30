"""Offline regression checks for the installed tools."""
import contextlib
import io
from pathlib import Path
import runpy
import sys
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
doctor = runpy.run_path(str(root / "tools/xui-doctor.py"))
udp = runpy.run_path(str(root / "tools/xui-udp.py"))
sample = 'UNCONN 0 0 *:23937 *:* users:(("xray-linux-amd6",pid=611,fd=35)) ino:321 sk:3ae skmem:(r0,rb212992,t0,tb212992,f4096,w0,o0,bl0,d2518)'
assert list(udp["sockets"](sample)) == [(("611", "35", "3ae"), 23937, 212992, 2518)]
assert not list(udp["sockets"](sample.replace("xray", "other")))
assert list(udp["sockets"](sample.replace("sk:3ae", "sk:abc")))[0][0][-1] == "abc"
with patch.dict(doctor["counters"].__globals__, read=lambda p: "Udp: InDatagrams RcvbufErrors\nUdp: 100 8\n"):
    assert doctor["counters"]() == {"UdpInDatagrams": 100, "UdpRcvbufErrors": 8}
calls = []
def fake(*args):
    calls.append(args)
    return ""
with patch.dict(doctor["main"].__globals__, command=fake), contextlib.redirect_stdout(io.StringIO()):
    with patch.object(sys, "argv", ["doctor", "google"]):
        assert doctor["main"]() == 0
    assert len(calls) == 5 and all(c[0] == "curl" and "--noproxy" in c for c in calls)
    assert any("https://push.clients6.google.com/" in c for c in calls)
    calls.clear()
    with patch.object(sys, "argv", ["doctor", "mtu"]):
        doctor["main"]()
    assert len(calls) == 8 and all(c[0] == "ping" for c in calls)
print("OK doctor")
