"""Captures the game's network traffic, the same way Fribbels' data/py/scanner.py does.

Needs Npcap on Windows (https://npcap.com) and the Python package scapy. Only TCP traffic
on the game's ports (5222, 3333) is kept; payloads are grouped per TCP acknowledgement
number and joined in sequence order, then handed over as hex strings.
"""

from __future__ import annotations

import threading
import time

BPF_FILTER = "tcp and (port 5222 or port 3333)"


class CaptureError(RuntimeError):
    pass


def _import_scapy():
    try:
        from scapy.all import IP, TCP, AsyncSniffer, Raw, conf, get_working_ifaces  # noqa: F401
        from scapy.sessions import TCPSession  # noqa: F401
    except ImportError as e:
        raise CaptureError(
            "The scanner needs the Python package scapy. Install it with:  py -3.15 -m pip install scapy") from e
    return IP, TCP, AsyncSniffer, Raw, get_working_ifaces, TCPSession


class Capture:
    def __init__(self):
        self._lock = threading.Lock()
        self._by_ack: dict[int, list[tuple[int, bytes]]] = {}
        self._seen: set[bytes] = set()
        self._sniffer = None
        self.packets = 0

    def _on_packet(self, packet, IP, TCP, Raw):
        if IP not in packet or TCP not in packet or Raw not in packet:
            return
        load = bytes(packet[Raw].load)
        if not load:
            return
        with self._lock:
            if load in self._seen:
                return
            self._seen.add(load)
            self._by_ack.setdefault(packet[TCP].ack, []).append((packet[TCP].seq, load))
            self.packets += 1

    def start(self) -> None:
        IP, TCP, AsyncSniffer, Raw, get_working_ifaces, TCPSession = _import_scapy()
        try:
            ifaces = get_working_ifaces()
            self._sniffer = AsyncSniffer(
                iface=ifaces or None, filter=BPF_FILTER, session=TCPSession, store=False,
                prn=lambda p: self._on_packet(p, IP, TCP, Raw))
            self._sniffer.start()
            # Sniffing runs in scapy's own thread; failures (no Npcap, filter error) only show up there.
            deadline = time.time() + 1.0
            while time.time() < deadline and self.error() is None:
                time.sleep(0.05)
            if self.error() is not None:
                raise self.error()
        except Exception as e:  # scapy raises many kinds when Npcap is missing or blocked
            self._sniffer = None
            raise CaptureError(
                f"Could not start capturing: {e}. Install Npcap from https://npcap.com "
                "(keep 'WinPcap API-compatible mode' ticked), then restart the app.") from e

    def error(self):
        """The exception scapy's sniffing thread died with, if any."""
        sniffer = self._sniffer
        return getattr(sniffer, "exception", None) if sniffer is not None else None

    def release(self) -> None:
        """Stop capturing and drop everything captured (the packet count stays), so a long game
        session doesn't keep its traffic in memory once nothing will be decoded any more."""
        sniffer, self._sniffer = self._sniffer, None
        if sniffer is not None:
            try:
                sniffer.stop()
            except Exception:  # noqa: BLE001  already dead; nothing to keep anyway
                pass
        with self._lock:
            self._by_ack.clear()
            self._seen.clear()

    def stop_quietly(self) -> None:
        try:
            self.stop()
        except CaptureError:
            pass

    def stop(self) -> list[str]:
        failure = self.error()
        if self._sniffer is not None:
            try:
                self._sniffer.stop()
            except Exception as e:
                failure = failure or e
            self._sniffer = None
        if failure is not None and not self._by_ack:
            raise CaptureError(f"Capturing stopped with an error: {failure}")
        return self.snapshot()

    def snapshot(self) -> list[str]:
        """The payloads captured so far, without stopping."""
        with self._lock:
            out = []
            for chunks in self._by_ack.values():
                chunks = sorted(chunks, key=lambda c: c[0])
                out.append(b"".join(c[1] for c in chunks).hex())
            return out
