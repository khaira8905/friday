"""Phase 38: which TCP ports does Friday (and everything it started) listen on, and are they all local?

Used by friday.doctor: any listener on an address other than loopback is a FAIL. Looked at: the running daemon
(run/friday.pid) and every process under it (panel, WebView2, the browsers it drives, the MCP server, claude -p,
its own `ollama serve`), this process and its children, and any Ollama on the machine (Friday talks to it, and a
model server open to the network would hand prompts to anyone on the Wi-Fi).
Only TCP listeners count: a browser's UDP sockets (mDNS, QUIC) accept no requests for Friday.
"""
from __future__ import annotations

import ipaddress
import os
from pathlib import Path

import psutil


def is_local(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    mapped = getattr(addr, "ipv4_mapped", None)
    return (mapped or addr).is_loopback


def friday_pids(run_dir: Path | None = None) -> set[int]:
    roots = {os.getpid()}
    if run_dir:
        try:
            roots.add(int((Path(run_dir) / "friday.pid").read_text(encoding="utf-8").strip()))
        except (OSError, ValueError):
            pass
    pids: set[int] = set()
    for pid in roots:
        try:
            p = psutil.Process(pid)
            pids.add(pid)
            pids.update(c.pid for c in p.children(recursive=True))
        except psutil.Error:
            continue
    for p in psutil.process_iter(["name"]):
        if (p.info["name"] or "").lower().startswith("ollama"):
            pids.add(p.pid)
    return pids


def listening(pids: set[int]) -> list[dict]:
    """Every TCP listener of these processes: {pid, name, ip, port, local}."""
    out = []
    for pid in sorted(pids):
        try:
            p = psutil.Process(pid)
            name = p.name()
            conns = p.net_connections(kind="tcp")
        except (psutil.Error, OSError):
            continue
        for c in conns:
            if c.status == psutil.CONN_LISTEN and c.laddr:
                out.append({"pid": pid, "name": name, "ip": c.laddr.ip, "port": c.laddr.port,
                            "local": is_local(c.laddr.ip)})
    return out


def check(run_dir: Path | None = None, pids: set[int] | None = None) -> tuple[str, str]:
    """Doctor line: FAIL if anything listens beyond this laptop."""
    found = listening(pids if pids is not None else friday_pids(run_dir))
    bad = [f for f in found if not f["local"]]
    if bad:
        return "FAIL", ("NOT LOCAL: " + "; ".join(f"{f['name']} (pid {f['pid']}) listens on {f['ip']}:{f['port']}"
                                                  for f in bad)
                        + ". Other devices on the network can reach it. Stop it, or bind it to 127.0.0.1.")
    if not found:
        return "PASS", "nothing is listening (Friday is not running)"
    ports = ", ".join(sorted({f"{f['name'].removesuffix('.exe')}:{f['port']}" for f in found}))
    return "PASS", f"{len(found)} listener(s), all on 127.0.0.1 only ({ports})"
