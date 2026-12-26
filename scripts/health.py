# -*- coding: utf-8 -*-
"""Сетевые проверки ZeroK-WARP.

Все проверки туннеля идут через локальный mixed-прокси sing-box 127.0.0.1:12080.
Он направляет трафик в выбранный способ обхода: MASQUE (usque -> warp-shim)
или запасной WireGuard (встроенный endpoint sing-box).
"""
import json
import socket
import ssl
import struct
import time
import urllib.error
import urllib.request

PROXY = ("127.0.0.1", 12080)
HOST = "zero-k.info"
LOBBY_PORT = 8200
TRACE_HOST = "1.1.1.1"


def socks_connect(host, port, timeout=10.0, proxy=PROXY):
    s = socket.create_connection(proxy, timeout=timeout)
    s.settimeout(timeout)
    s.sendall(b"\x05\x01\x00")
    r = s.recv(2)
    if len(r) != 2 or r[0] != 5 or r[1] != 0:
        raise RuntimeError("socks5 greeting failed: %r" % r)
    hb = host.encode()
    s.sendall(b"\x05\x01\x00\x03" + bytes([len(hb)]) + hb + port.to_bytes(2, "big"))
    r = s.recv(4)
    if len(r) < 4 or r[1] != 0:
        raise RuntimeError("socks5 connect failed: %r" % r)
    atyp = r[3]
    if atyp == 1:
        s.recv(4)
    elif atyp == 4:
        s.recv(16)
    elif atyp == 3:
        s.recv(s.recv(1)[0])
    s.recv(2)
    return s


def recv_line(s, limit=8192):
    buf = b""
    while b"\n" not in buf and len(buf) < limit:
        d = s.recv(4096)
        if not d:
            break
        buf += d
    return buf.split(b"\n", 1)[0].decode("utf-8", "replace").strip()


def _http_get_via_proxy(host, port, request_bytes, timeout, limit):
    s = socks_connect(host, port, timeout=timeout)
    ctx = ssl.create_default_context()
    t = ctx.wrap_socket(s, server_hostname=host)
    try:
        t.sendall(request_bytes)
        data = b""
        while len(data) < limit:
            d = t.recv(65536)
            if not d:
                break
            data += d
    finally:
        try:
            t.close()
        except Exception:
            pass
    head, _, body = data.partition(b"\r\n\r\n")
    code = head.split(b" ", 2)[1].decode() if head else "?"
    return code, body


def warp_trace_probe(timeout=8.0):
    """HTTPS на 1.1.1.1/cdn-cgi/trace через туннель: должен быть warp=on."""
    t0 = time.time()
    try:
        req = ("GET /cdn-cgi/trace HTTP/1.1\r\nHost: %s\r\nUser-Agent: zk-check/2.0\r\nConnection: close\r\n\r\n" % TRACE_HOST).encode()
        code, body = _http_get_via_proxy(TRACE_HOST, 443, req, timeout, 8192)
        vals = dict(line.split("=", 1) for line in body.decode("utf-8", "replace").splitlines() if "=" in line)
        dt = time.time() - t0
        if code == "200" and vals.get("warp") == "on":
            return True, "HTTP 200, warp=on, ip=%s (%.2f с)" % (vals.get("ip", "?"), dt)
        if code == "200":
            return False, "HTTP 200, но warp=%s (трафик идёт не через WARP)" % vals.get("warp", "?")
        return False, "HTTP %s" % code
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, e)


def https_zero_k_probe(timeout=10.0):
    """HTTPS на zero-k.info:443 через туннель (картинка лобби)."""
    t0 = time.time()
    try:
        req = ("GET /img/lobbynews/1239.png HTTP/1.1\r\nHost: %s\r\nUser-Agent: zk-check/2.0\r\nConnection: close\r\n\r\n" % HOST).encode()
        code, body = _http_get_via_proxy(HOST, 443, req, timeout, 200000)
        dt = time.time() - t0
        ok = code == "200" and len(body) > 1000
        return ok, "HTTPS через WARP: HTTP %s, body %d байт за %.2f с" % (code, len(body), dt)
    except Exception as e:
        return False, "HTTPS через WARP: %s: %s" % (type(e).__name__, e)


def lobby_probe(timeout=10.0):
    """Лобби zero-k.info:8200 через туннель: приветствие + пробный вход."""
    t0 = time.time()
    try:
        s = socks_connect(HOST, LOBBY_PORT, timeout=timeout)
        s.settimeout(timeout)
        line = recv_line(s)
        if not line.startswith("Welcome "):
            s.close()
            return False, "лобби: неожиданный ответ %r" % line[:60]
        w = json.loads(line[len("Welcome "):])
        payload = {
            "Name": "zz_probe_nonexistent_12345", "PasswordHash": "00", "UserID": 0,
            "InstallID": 0, "ClientType": 1, "LobbyVersion": "probe",
            "SteamAuthToken": None, "Dlc": None,
        }
        s.sendall(("Login " + json.dumps(payload, separators=(",", ":")) + "\n").encode())
        rline = recv_line(s)
        s.close()
        if rline.startswith("LoginResponse "):
            rc = json.loads(rline[len("LoginResponse "):]).get("ResultCode")
            ok = rc in (0, 2, 3)
            return ok, "лобби: Welcome(users=%s) + LoginResponse(code=%s) за %.2f с" % (
                w.get("UserCount"), rc, time.time() - t0)
        return False, "лобби: вход не обработан, ответ %r" % rline[:80]
    except Exception as e:
        return False, "лобби: %s: %s" % (type(e).__name__, e)


def udp_probe(timeout=8.0):
    """DNS-запрос на 1.1.1.1:53 через SOCKS5 UDP (тот же путь, что у игры)."""
    t0 = time.time()
    tcp = None
    udp = None
    try:
        tcp = socket.create_connection(PROXY, timeout=timeout)
        tcp.settimeout(timeout)
        tcp.sendall(b"\x05\x01\x00")
        r = tcp.recv(2)
        if len(r) != 2 or r[1] != 0:
            raise RuntimeError("socks greeting failed")
        tcp.sendall(b"\x05\x03\x00\x01\x00\x00\x00\x00\x00\x00")
        r = tcp.recv(4)
        if len(r) < 4 or r[1] != 0:
            raise RuntimeError("udp associate failed: %r" % r)
        atyp = r[3]
        if atyp == 1:
            relay_host = socket.inet_ntoa(tcp.recv(4))
        elif atyp == 4:
            relay_host = socket.inet_ntop(socket.AF_INET6, tcp.recv(16))
        else:
            relay_host = tcp.recv(tcp.recv(1)[0]).decode()
        relay_port = struct.unpack(">H", tcp.recv(2))[0]
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp.settimeout(timeout)
        q = b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x06zero-k\x04info\x00\x00\x01\x00\x01"
        hdr = b"\x00\x00\x00\x01" + socket.inet_aton("1.1.1.1") + struct.pack(">H", 53)
        udp.sendto(hdr + q, (relay_host, relay_port))
        deadline = time.time() + timeout + 2
        while time.time() < deadline:
            pkt, _ = udp.recvfrom(4096)
            if len(pkt) > 10 and pkt[3] == 1:
                dns = pkt[10:]
                if len(dns) >= 12 and dns[:2] == b"\x12\x34":
                    rcode = dns[3] & 0x0F
                    ancount = struct.unpack(">H", dns[6:8])[0]
                    ok = rcode == 0 and ancount > 0
                    return ok, "UDP через WARP: DNS-ответ rcode=%d answers=%d за %.2f с" % (
                        rcode, ancount, time.time() - t0)
        return False, "UDP через WARP: нет ответа за %.0f с" % timeout
    except Exception as e:
        return False, "UDP через WARP: %s: %s" % (type(e).__name__, e)
    finally:
        for s in (udp, tcp):
            try:
                if s:
                    s.close()
            except Exception:
                pass


def hold_probe(seconds=20.0, timeout=10.0):
    """Держим соединение с лобби открытым: сервер не должен его закрывать."""
    t0 = time.time()
    try:
        s = socks_connect(HOST, LOBBY_PORT, timeout=timeout)
        s.settimeout(timeout)
        recv_line(s)
        payload = {
            "Name": "zz_probe_nonexistent_12345", "PasswordHash": "00", "UserID": 0,
            "InstallID": 0, "ClientType": 1, "LobbyVersion": "probe",
            "SteamAuthToken": None, "Dlc": None,
        }
        s.sendall(("Login " + json.dumps(payload, separators=(",", ":")) + "\n").encode())
        recv_line(s)
        s.settimeout(1.0)
        total = 0
        closed = False
        while time.time() - t0 < seconds:
            try:
                d = s.recv(4096)
                if not d:
                    closed = True
                    break
                total += len(d)
            except socket.timeout:
                continue
        s.close()
        dt = time.time() - t0
        if closed and dt < seconds - 2:
            return False, "Hold: сервер закрыл соединение через %.1f с (получено %d байт)" % (dt, total)
        return True, "Hold: соединение живо %.1f с (доп. байт: %d)" % (dt, total)
    except Exception as e:
        return False, "Hold: %s: %s" % (type(e).__name__, e)


def direct_probe(timeout=10.0):
    """Обычный интернет без прокси. Возвращает (state, текст):
    state = "ok" | "cert" | "error".
    """
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request("https://1.1.1.1/cdn-cgi/trace", headers={"User-Agent": "zk-check/2.0"})
        with opener.open(req, timeout=timeout) as r:
            body = r.read(4096).decode("utf-8", "replace")
        vals = dict(line.split("=", 1) for line in body.splitlines() if "=" in line)
        return "ok", "HTTP %s, ip=%s, warp=%s" % (r.status, vals.get("ip", "?"), vals.get("warp", "?"))
    except Exception as e:
        text = "%s: %s" % (type(e).__name__, e)
        low = text.lower()
        cert = isinstance(e, ssl.SSLError) or "certificate_verify_failed" in low or "certificate verify failed" in low
        if isinstance(e, urllib.error.URLError) and isinstance(getattr(e, "reason", None), ssl.SSLError):
            cert = True
        return ("cert" if cert else "error"), text
