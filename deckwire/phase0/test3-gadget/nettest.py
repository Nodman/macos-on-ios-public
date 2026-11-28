#!/usr/bin/env python3
"""Dependency-free network throughput test (deckwire Phase 0, test 3). Python 3.8+.

Measures, between two machines, separately for EACH direction:
  - TCP throughput (one stream, >= 10 s)
  - UDP throughput, loss and jitter at fixed target bitrates (default 150, 300, 500,
    1000 Mbit/s), in two send patterns:
      smooth  packets evenly spaced (classic iperf style)
      frames  each frame's bytes sent back to back at the start of every 1/fps tick,
              which is how a video stream at that bitrate actually hits the link

Run the server on the Steam Deck and the client on the Mac. Then "client -> server" is
Mac -> Deck, the direction video travels, and "server -> client" is Deck -> Mac.

  Deck:  python3 nettest.py server
  Mac:   python3 nettest.py client 192.168.7.1 --json mac-deck-ncm-superspeed.json

Ports: TCP 5201 (control), TCP and UDP 5202 (data). Change with --port (data = port+1).

Numbers are payload rates (TCP stream bytes, UDP datagram payload). Python can itself
become the bottleneck at high packet rates: every result line shows the CPU use of both
ends (100% = one core busy) so that case is visible. If a side sits near 100%, the link
is faster than the number shown.
"""

import argparse
import json
import os
import platform
import socket
import struct
import sys
import time

VERSION = 1
UDP_MAGIC = 0x44574E54  # "DWNT"
UDP_HDR = struct.Struct("!IIQQ")  # magic, test id, sequence, sender monotonic ns
DEFAULT_RATES = "150,300,500,1000"


def now_ns():
    return time.perf_counter_ns()


def cpu_seconds():
    t = os.times()
    return t.user + t.system


class CpuMeter(object):
    def __init__(self):
        self.c0 = cpu_seconds()
        self.t0 = time.perf_counter()

    def percent(self):
        dt = time.perf_counter() - self.t0
        return 100.0 * (cpu_seconds() - self.c0) / dt if dt > 0 else 0.0


# --------------------------------------------------------------------------
# Control channel: one JSON object per line


class Control(object):
    def __init__(self, sock):
        self.sock = sock
        self.buf = b""

    def send(self, obj):
        self.sock.sendall((json.dumps(obj) + "\n").encode("utf-8"))

    def recv(self, timeout=60.0):
        self.sock.settimeout(timeout)
        while b"\n" not in self.buf:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("control connection closed by peer")
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line.decode("utf-8"))


def host_info():
    return {"host": socket.gethostname(), "system": platform.system(),
            "release": platform.release(), "machine": platform.machine(),
            "python": platform.python_version()}


# --------------------------------------------------------------------------
# TCP


def tcp_send(sock, duration):
    chunk = memoryview(bytearray(128 * 1024))
    sent = 0
    end = time.perf_counter() + duration
    while time.perf_counter() < end:
        sock.sendall(chunk)
        sent += len(chunk)
    return sent


def tcp_receive(sock, timeout):
    buf = bytearray(256 * 1024)
    mv = memoryview(buf)
    total = 0
    first = last = None
    intervals = []
    sock.settimeout(timeout)
    while True:
        n = sock.recv_into(mv)
        if n == 0:
            break
        t = time.perf_counter()
        if first is None:
            first = t
        last = t
        total += n
        idx = int(t - first)
        while len(intervals) <= idx:
            intervals.append(0)
        intervals[idx] += n
    secs = (last - first) if (first is not None and last > first) else 0.0
    return total, secs, [round(b * 8 / 1e6, 1) for b in intervals]


# --------------------------------------------------------------------------
# UDP


def udp_send(sock, addr, test_id, rate_bps, size, duration, pattern, fps):
    """Paced sender. Returns (packets sent, send errors, seconds spent sending)."""
    pkt = bytearray(size)
    pps = rate_bps / (8.0 * size)
    sent = 0
    errors = 0
    start = now_ns()
    end = start + int(duration * 1e9)
    if pattern == "frames":
        per_frame = max(1, int(round(pps / fps)))
        tick = int(1e9 / fps)
    else:
        interval = 1e9 / pps
    while True:
        t = now_ns()
        if t >= end:
            break
        if pattern == "frames":
            due = ((t - start) // tick + 1) * per_frame
        else:
            due = int((t - start) / interval) + 1
        if sent >= due:
            # Ahead of schedule: sleep until the next packet or frame is due.
            if pattern == "frames":
                wake = start + ((t - start) // tick + 1) * tick
            else:
                wake = start + int(sent * interval)
            # Sleep at least 0.5 ms: 'smooth' then goes out in sub-millisecond micro-bursts
            # (as kernel pacing does) instead of spinning a CPU core.
            time.sleep(max((wake - t) / 1e9, 0.0005))
            continue
        while sent < due:
            UDP_HDR.pack_into(pkt, 0, UDP_MAGIC, test_id, sent, now_ns())
            try:
                sock.sendto(pkt, addr)
            except (BlockingIOError, InterruptedError):
                errors += 1
                continue
            except OSError as e:  # ENOBUFS on macOS when the interface queue is full
                errors += 1
                if e.errno not in (55, 105):  # ENOBUFS on Darwin, Linux
                    raise
                time.sleep(0.0001)
                continue
            sent += 1
    return sent, errors, (now_ns() - start) / 1e9


def udp_receive(sock, test_id, size, listen_s):
    """Receives until listen_s seconds pass with the stream over. Returns stats."""
    buf = bytearray(65536)
    seen = set()
    received = dup = ooo = 0
    max_seq = -1
    jitter = 0.0
    prev_transit = None
    first = last = None
    intervals = []
    deadline = time.perf_counter() + listen_s
    sock.settimeout(0.2)
    while True:
        tnow = time.perf_counter()
        if tnow > deadline:
            break
        try:
            n, _ = sock.recvfrom_into(buf)
        except socket.timeout:
            # Stop early once packets have flowed and then stopped for a while.
            if last is not None and tnow - last > 1.0:
                break
            continue
        if n < UDP_HDR.size:
            continue
        magic, tid, seq, sent_ns = UDP_HDR.unpack_from(buf, 0)
        if magic != UDP_MAGIC or tid != test_id:
            continue
        r_ns = now_ns()
        t = time.perf_counter()
        if first is None:
            first = t
            deadline = t + listen_s
        last = t
        received += 1
        if seq in seen:
            dup += 1
            continue
        seen.add(seq)
        if seq < max_seq:
            ooo += 1
        else:
            max_seq = seq
        transit = r_ns - sent_ns
        if prev_transit is not None:
            d = abs(transit - prev_transit)
            jitter += (d - jitter) / 16.0  # RFC 3550
        prev_transit = transit
        idx = int(t - first)
        while len(intervals) <= idx:
            intervals.append(0)
        intervals[idx] += n
    secs = (last - first) if (first is not None and last > first) else 0.0
    return {"received": received, "unique": len(seen), "duplicates": dup, "out_of_order": ooo,
            "jitter_ms": jitter / 1e6, "seconds": secs,
            "intervals_mbps": [round(b * 8 / 1e6, 1) for b in intervals]}


def make_udp_socket(bind_addr, port, rcvbuf=8 << 20):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    for opt in (socket.SO_RCVBUF, socket.SO_SNDBUF):
        try:
            s.setsockopt(socket.SOL_SOCKET, opt, rcvbuf)
        except OSError:
            # macOS refuses sizes above kern.ipc.maxsockbuf; fall back.
            try:
                s.setsockopt(socket.SOL_SOCKET, opt, 2 << 20)
            except OSError:
                pass
    s.bind((bind_addr, port))
    return s


def udp_result(spec, sent, errors, send_secs, rx):
    unique = rx["unique"]
    lost = max(0, sent - unique)
    size = spec["size"]
    return {
        "sent": sent, "send_errors": errors,
        "sender_mbps": round(sent * size * 8 / 1e6 / send_secs, 1) if send_secs > 0 else 0.0,
        "received": rx["received"], "unique": unique, "lost": lost,
        "loss_pct": round(100.0 * lost / sent, 3) if sent else 100.0,
        "duplicates": rx["duplicates"], "out_of_order": rx["out_of_order"],
        "jitter_ms": round(rx["jitter_ms"], 3),
        # Goodput over the sender's sending time (= sender rate x delivered fraction).
        "mbps": round(unique * size * 8 / 1e6 / send_secs, 1) if send_secs > 0 else 0.0,
        "receive_seconds": round(rx["seconds"], 3),
        "intervals_mbps": rx["intervals_mbps"],
    }


# --------------------------------------------------------------------------
# Server


def serve(args):
    data_port = args.port + 1
    ctl_l = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    ctl_l.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    ctl_l.bind((args.bind, args.port))
    ctl_l.listen(1)
    tcp_l = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    tcp_l.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    tcp_l.bind((args.bind, data_port))
    tcp_l.listen(4)
    udp = make_udp_socket(args.bind, data_port)
    print("nettest server on %s: control TCP %d, data TCP/UDP %d. Ctrl-C to stop."
          % (args.bind, args.port, data_port))
    print("UDP receive buffer: %d bytes" % udp.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF))
    while True:
        conn, peer = ctl_l.accept()
        print("client %s connected" % peer[0])
        try:
            handle_client(Control(conn), peer, tcp_l, udp)
        except (ConnectionError, socket.timeout, OSError, ValueError) as e:
            print("session ended: %s" % e)
        finally:
            conn.close()
        if args.once:
            return 0


def handle_client(ctl, peer, tcp_l, udp):
    hello = ctl.recv()
    if hello.get("op") != "hello":
        raise ValueError("expected hello")
    me = host_info()
    me["udp_rcvbuf"] = udp.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF)
    ctl.send({"op": "hello", "version": VERSION, "info": me})
    while True:
        spec = ctl.recv(timeout=600)
        op = spec.get("op")
        if op == "bye":
            print("client finished")
            return
        if op != "start":
            raise ValueError("unexpected %r" % op)
        tid = spec["id"]
        dur = spec["duration"]
        cpu = CpuMeter()
        print("test %d: %s %s %s" % (tid, spec["proto"], spec["dir"],
                                     ("%g Mbit/s %s" % (spec["rate_mbps"], spec["pattern"]))
                                     if spec["proto"] == "udp" else ""))
        if spec["proto"] == "tcp":
            ctl.send({"op": "ready"})
            tcp_l.settimeout(15)
            data, _ = tcp_l.accept()
            data.settimeout(dur + 15)
            data.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            if spec["dir"] == "c2s":
                total, secs, iv = tcp_receive(data, dur + 15)
                data.close()
                ctl.send({"op": "result", "bytes": total, "seconds": secs, "intervals_mbps": iv,
                          "cpu_pct": cpu.percent()})
            else:
                sent = tcp_send(data, dur)
                data.shutdown(socket.SHUT_WR)
                # Drain until the client closes, so the last bytes are not reset away.
                data.settimeout(15)
                try:
                    while data.recv(65536):
                        pass
                except socket.timeout:
                    pass
                data.close()
                ctl.send({"op": "result", "sent_bytes": sent, "cpu_pct": cpu.percent()})
        else:
            # Flush stale datagrams from an earlier test.
            udp.setblocking(False)
            try:
                while True:
                    udp.recvfrom(65536)
            except (BlockingIOError, OSError):
                pass
            udp.setblocking(True)
            if spec["dir"] == "c2s":
                ctl.send({"op": "ready"})
                rx = udp_receive(udp, tid, spec["size"], dur + 3.0)
                ctl.send({"op": "result", "rx": rx, "cpu_pct": cpu.percent()})
            else:
                target = (peer[0], spec["udp_port"])
                ctl.send({"op": "ready"})
                go = ctl.recv(timeout=15)
                if go.get("op") != "go":
                    raise ValueError("expected go")
                sent, errors, secs = udp_send(udp, target, tid, spec["rate_mbps"] * 1e6, spec["size"],
                                              dur, spec["pattern"], spec["fps"])
                ctl.send({"op": "result", "sent": sent, "send_errors": errors, "send_seconds": secs,
                          "cpu_pct": cpu.percent()})


# --------------------------------------------------------------------------
# Client


def run_client(args):
    ctl_sock = socket.create_connection((args.server, args.port), timeout=10,
                                        source_address=(args.bind, 0) if args.bind else None)
    ctl = Control(ctl_sock)
    me = host_info()
    ctl.send({"op": "hello", "version": VERSION, "info": me})
    hello = ctl.recv()
    them = hello["info"]
    local_ip = ctl_sock.getsockname()[0]
    a, b = args.client_name or me["host"], args.server_name or them["host"]
    print("client %s (%s, %s) -> server %s (%s, %s) at %s"
          % (a, me["system"], local_ip, b, them["system"], args.server, ctl_sock.getpeername()[0]))
    print("'%s -> %s' is the video direction if the client is the Mac.\n" % (a, b))

    rates = [float(r) for r in args.udp_rates.split(",") if r.strip()] if args.udp_rates else []
    patterns = [p.strip() for p in args.udp_pattern.split(",") if p.strip()]
    dirs = ["c2s", "s2c"]
    plan = []
    if not args.no_tcp:
        for d in dirs:
            plan.append({"proto": "tcp", "dir": d})
    for pattern in patterns:
        for d in dirs:
            for r in rates:
                plan.append({"proto": "udp", "dir": d, "rate_mbps": r, "pattern": pattern})

    udp = make_udp_socket(args.bind or "0.0.0.0", 0)
    udp_port = udp.getsockname()[1]
    results = []
    meta = {"tool": "nettest.py", "version": VERSION, "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "client": me, "server": them, "server_addr": args.server, "client_addr": local_ip,
            "client_name": a, "server_name": b, "duration_s": args.duration, "udp_size": args.size,
            "fps": args.fps, "label": args.label,
            "client_udp_rcvbuf": udp.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF)}
    print("%-4s %-15s %-7s %-7s %10s %10s %8s %9s %11s" % ("", "direction", "target", "pattern",
                                                           "Mbit/s", "sent Mb/s", "loss %", "jitter ms",
                                                           "cpu c/s %"))
    for i, t in enumerate(plan, 1):
        spec = dict(t)
        spec.update({"op": "start", "id": i, "duration": args.duration, "size": args.size, "fps": args.fps,
                     "udp_port": udp_port})
        frm, to = (a, b) if t["dir"] == "c2s" else (b, a)
        cpu = CpuMeter()
        ctl.send(spec)
        if ctl.recv().get("op") != "ready":
            raise ValueError("server not ready")
        r = {"test": i, "proto": t["proto"], "dir": t["dir"], "from": frm, "to": to,
             "target_mbps": t.get("rate_mbps"), "pattern": t.get("pattern")}
        if t["proto"] == "tcp":
            data = socket.create_connection((args.server, args.port + 1), timeout=10,
                                            source_address=(args.bind, 0) if args.bind else None)
            data.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            if t["dir"] == "c2s":
                sent = tcp_send(data, args.duration)
                data.shutdown(socket.SHUT_WR)
                try:
                    data.settimeout(15)
                    while data.recv(65536):
                        pass
                except (socket.timeout, OSError):
                    pass
                data.close()
                res = ctl.recv(timeout=args.duration + 30)
                r.update({"mbps": round(res["bytes"] * 8 / 1e6 / res["seconds"], 1) if res["seconds"] else 0.0,
                          "bytes": res["bytes"], "sent_bytes": sent, "intervals_mbps": res["intervals_mbps"],
                          "cpu_client_pct": round(cpu.percent(), 1), "cpu_server_pct": round(res["cpu_pct"], 1)})
            else:
                total, secs, iv = tcp_receive(data, args.duration + 15)
                data.close()
                res = ctl.recv(timeout=30)
                r.update({"mbps": round(total * 8 / 1e6 / secs, 1) if secs else 0.0, "bytes": total,
                          "sent_bytes": res["sent_bytes"], "intervals_mbps": iv,
                          "cpu_client_pct": round(cpu.percent(), 1), "cpu_server_pct": round(res["cpu_pct"], 1)})
        else:
            if t["dir"] == "c2s":
                sent, errors, secs = udp_send(udp, (args.server, args.port + 1), i, t["rate_mbps"] * 1e6,
                                              args.size, args.duration, t["pattern"], args.fps)
                res = ctl.recv(timeout=args.duration + 30)
                r.update(udp_result(spec, sent, errors, secs, res["rx"]))
            else:
                # Drain anything stale, then tell the server to start.
                udp.setblocking(False)
                try:
                    while True:
                        udp.recvfrom(65536)
                except (BlockingIOError, OSError):
                    pass
                udp.setblocking(True)
                # A few datagrams out first, so a stateful firewall on this side lets the
                # server's stream in. The server ignores them (wrong magic).
                for _ in range(3):
                    udp.sendto(b"punch", (args.server, args.port + 1))
                ctl.send({"op": "go"})
                rx = udp_receive(udp, i, args.size, args.duration + 3.0)
                res = ctl.recv(timeout=30)
                r.update(udp_result(spec, res["sent"], res["send_errors"], res["send_seconds"], rx))
            r["cpu_client_pct"] = round(cpu.percent(), 1)
            r["cpu_server_pct"] = round(res["cpu_pct"], 1)
        results.append(r)
        print_row(r)
    ctl.send({"op": "bye"})
    ctl_sock.close()
    print_summary(results, a, b)
    if args.json:
        with open(args.json, "w") as f:
            json.dump({"meta": meta, "results": results}, f, indent=2)
        print("wrote %s" % args.json)
    return 0


def print_row(r):
    direction = "%s->%s %s" % (r["from"][:5], r["to"][:5], r["dir"])
    if r["proto"] == "tcp":
        print("%-4s %-15s %-7s %-7s %10.1f %10s %8s %9s %11s" % (
            "tcp", direction, "max", "-", r["mbps"], "-", "-", "-",
            "%.0f/%.0f" % (r["cpu_client_pct"], r["cpu_server_pct"])))
    else:
        print("%-4s %-15s %-7g %-7s %10.1f %10.1f %8.3f %9.3f %11s" % (
            "udp", direction, r["target_mbps"], r["pattern"], r["mbps"], r["sender_mbps"], r["loss_pct"],
            r["jitter_ms"], "%.0f/%.0f" % (r["cpu_client_pct"], r["cpu_server_pct"])))
    sys.stdout.flush()


def print_summary(results, a, b):
    print("\nSummary (payload Mbit/s; UDP 'clean' = highest target with < 0.1% loss):")
    for d, frm, to in (("c2s", a, b), ("s2c", b, a)):
        tcp = [r for r in results if r["proto"] == "tcp" and r["dir"] == d]
        line = "  %s -> %s (%s): TCP %s" % (frm, to, d, ("%.0f" % tcp[0]["mbps"]) if tcp else "-")
        for pattern in ("smooth", "frames"):
            udp = [r for r in results if r["proto"] == "udp" and r["dir"] == d and r["pattern"] == pattern]
            if udp:
                clean = [r["target_mbps"] for r in udp if r["loss_pct"] < 0.1]
                line += "; UDP %s clean up to %s" % (pattern, ("%g" % max(clean)) if clean else "none")
        print(line)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    sub = ap.add_subparsers(dest="mode")
    s = sub.add_parser("server", help="run on the Steam Deck")
    s.add_argument("--bind", default="0.0.0.0", help="address to listen on (default all)")
    s.add_argument("--port", type=int, default=5201)
    s.add_argument("--once", action="store_true", help="exit after one client session")
    c = sub.add_parser("client", help="run on the Mac")
    c.add_argument("server", help="server address, e.g. the Deck's USB address")
    c.add_argument("--port", type=int, default=5201)
    c.add_argument("--bind", default="", help="local source address (forces the interface)")
    c.add_argument("--duration", type=float, default=10.0, help="seconds per test (default 10)")
    c.add_argument("--udp-rates", default=DEFAULT_RATES, help="Mbit/s list (default %s); '' for none" % DEFAULT_RATES)
    c.add_argument("--udp-pattern", default="smooth,frames", help="smooth, frames or both (default both)")
    c.add_argument("--size", type=int, default=1400, help="UDP payload bytes (default 1400, fits a 1500 MTU)")
    c.add_argument("--fps", type=float, default=90.0, help="frame rate for the 'frames' pattern (default 90)")
    c.add_argument("--no-tcp", action="store_true")
    c.add_argument("--client-name", default="", help="label for this machine (default hostname)")
    c.add_argument("--server-name", default="", help="label for the server (default its hostname)")
    c.add_argument("--label", default="", help="free text stored in the JSON, e.g. 'ncm super-speed'")
    c.add_argument("--json", default="", help="write results to this file")
    args = ap.parse_args()
    if args.mode == "server":
        return serve(args)
    if args.mode == "client":
        if args.duration < 10:
            print("note: durations under 10 s are for smoke tests only")
        if not (28 <= args.size <= 65000):
            ap.error("--size must be between 28 and 65000")
        return run_client(args)
    ap.print_help()
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, ValueError) as e:
        sys.stderr.write("error: %s\n" % e)
        sys.exit(1)
