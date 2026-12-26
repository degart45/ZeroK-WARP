# -*- coding: utf-8 -*-
"""Small SOCKS5 relay between sing-box and usque v4.2.1.

usque v4.2.1 accepts SOCKS5 UDP datagrams only when their source port equals
the source port of the TCP control connection that created the UDP association.
sing-box uses a random UDP port. This relay keeps one usque UDP association
open from fixed local port CTRL_PORT (TCP + UDP) and exposes a normal SOCKS5
proxy on LISTEN_PORT (TCP + UDP) for sing-box.
"""
import socket
import struct
import select
import threading
import time

LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = 11085
USQUE_HOST = "127.0.0.1"
USQUE_PORT = 11080
CTRL_PORT = 11011


def log(*a):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)


def recv_exact(s, n):
    buf = b""
    while len(buf) < n:
        d = s.recv(n - len(buf))
        if not d:
            raise EOFError("closed")
        buf += d
    return buf


def read_addr_port(s):
    atyp = recv_exact(s, 1)[0]
    if atyp == 1:
        host = socket.inet_ntoa(recv_exact(s, 4))
    elif atyp == 4:
        host = socket.inet_ntop(socket.AF_INET6, recv_exact(s, 16))
    elif atyp == 3:
        n = recv_exact(s, 1)[0]
        host = recv_exact(s, n).decode()
    else:
        raise ValueError("bad atyp %d" % atyp)
    port = struct.unpack(">H", recv_exact(s, 2))[0]
    return atyp, host, port


def pack_addr(atyp, host, port):
    if atyp == 1:
        return b"\x01" + socket.inet_aton(host) + struct.pack(">H", port)
    if atyp == 4:
        return b"\x04" + socket.inet_pton(socket.AF_INET6, host) + struct.pack(">H", port)
    hb = host.encode()
    return b"\x03" + bytes([len(hb)]) + hb + struct.pack(">H", port)


lock = threading.Lock()
state = {"relay": None, "client": None}

sock_down = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock_down.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
sock_down.bind((LISTEN_HOST, LISTEN_PORT))

sock_up = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock_up.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
sock_up.bind((LISTEN_HOST, CTRL_PORT))


def udp_control_loop():
    """Keep the usque UDP association alive (TCP from CTRL_PORT), relay returns."""
    while True:
        tcp = None
        try:
            tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            tcp.bind((LISTEN_HOST, CTRL_PORT))
            tcp.settimeout(5)
            tcp.connect((USQUE_HOST, USQUE_PORT))
            tcp.sendall(b"\x05\x01\x00")
            if recv_exact(tcp, 2) != b"\x05\x00":
                raise RuntimeError("usque greeting failed")
            tcp.sendall(b"\x05\x03\x00\x01\x00\x00\x00\x00\x00\x00")
            head = recv_exact(tcp, 4)
            if head[1] != 0:
                raise RuntimeError("usque udp associate failed: %r" % head)
            atyp = head[3]
            if atyp == 1:
                ip = socket.inet_ntoa(recv_exact(tcp, 4))
            elif atyp == 4:
                ip = socket.inet_ntop(socket.AF_INET6, recv_exact(tcp, 16))
            else:
                n = recv_exact(tcp, 1)[0]
                ip = recv_exact(tcp, n).decode()
            port = struct.unpack(">H", recv_exact(tcp, 2))[0]
            with lock:
                state["relay"] = (ip, port)
            log("usque UDP association ready, relay %s:%d (control from %s:%d)" % (ip, port, LISTEN_HOST, CTRL_PORT))
            tcp.setblocking(False)
            while True:
                r, _, _ = select.select([tcp, sock_up], [], [], 1.0)
                if tcp in r:
                    try:
                        d = tcp.recv(1)
                    except Exception:
                        d = b""
                    if not d:
                        raise EOFError("usque control closed")
                if sock_up in r:
                    pkt, addr = sock_up.recvfrom(65535)
                    with lock:
                        relay = state["relay"]
                        cl = state["client"]
                    if relay and addr == relay and cl is not None:
                        try:
                            sock_down.sendto(pkt, cl)
                        except Exception as e:
                            log("udp -> client failed:", repr(e))
        except Exception as e:
            with lock:
                state["relay"] = None
            log("udp control:", repr(e))
        finally:
            try:
                if tcp:
                    tcp.close()
            except Exception:
                pass
        time.sleep(0.5)


def udp_client_loop():
    """Receive SOCKS5 UDP datagrams from sing-box and forward them to usque."""
    while True:
        try:
            pkt, cl = sock_down.recvfrom(65535)
        except Exception as e:
            log("udp recv failed:", repr(e))
            time.sleep(0.2)
            continue
        with lock:
            state["client"] = cl
            relay = state["relay"]
        if relay is None:
            continue
        try:
            sock_up.sendto(pkt, relay)
        except Exception as e:
            log("udp -> usque failed:", repr(e))


def pipe(a, b):
    try:
        while True:
            d = a.recv(65536)
            if not d:
                break
            b.sendall(d)
    except Exception:
        pass
    finally:
        try:
            b.shutdown(socket.SHUT_WR)
        except Exception:
            pass


def handle_tcp(cl):
    try:
        cl.settimeout(10)
        head = recv_exact(cl, 2)
        recv_exact(cl, head[1])
        cl.sendall(b"\x05\x00")
        ver, cmd, _ = recv_exact(cl, 3)
        atyp, host, port = read_addr_port(cl)
        if cmd == 1:
            up = socket.create_connection((USQUE_HOST, USQUE_PORT), timeout=8)
            up.settimeout(None)
            up.sendall(b"\x05\x01\x00")
            recv_exact(up, 2)
            up.sendall(b"\x05\x01\x00" + pack_addr(atyp, host, port))
            rep = recv_exact(up, 3)
            if rep[1] != 0:
                cl.sendall(b"\x05\x01\x00\x01\x00\x00\x00\x00\x00\x00")
                cl.close(); up.close(); return
            a2, h2, p2 = read_addr_port(up)
            cl.sendall(b"\x05\x00\x00" + pack_addr(a2, h2, p2))
            cl.settimeout(None)
            threading.Thread(target=pipe, args=(cl, up), daemon=True).start()
            pipe(up, cl)
        elif cmd == 3:
            cl.sendall(b"\x05\x00\x00\x01" + socket.inet_aton(LISTEN_HOST) + struct.pack(">H", LISTEN_PORT))
            cl.settimeout(None)
            while cl.recv(1024):
                pass
            cl.close()
        else:
            cl.sendall(b"\x05\x07\x00\x01\x00\x00\x00\x00\x00\x00")
            cl.close()
    except Exception as e:
        log("tcp handler:", repr(e))
        try:
            cl.close()
        except Exception:
            pass


def main():
    threading.Thread(target=udp_control_loop, daemon=True).start()
    threading.Thread(target=udp_client_loop, daemon=True).start()
    ls = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    ls.bind((LISTEN_HOST, LISTEN_PORT))
    ls.listen(64)
    log("warp-shim listening on %s:%d -> usque %s:%d" % (LISTEN_HOST, LISTEN_PORT, USQUE_HOST, USQUE_PORT))
    while True:
        c, _ = ls.accept()
        threading.Thread(target=handle_tcp, args=(c,), daemon=True).start()


if __name__ == "__main__":
    main()
