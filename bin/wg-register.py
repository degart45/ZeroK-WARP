# -*- coding: utf-8 -*-
"""Регистрация запасного WireGuard-профиля Cloudflare WARP для этого ПК.

Профиль создаётся на компьютере пользователя (ключи генерируются локально)
и хранится только в usque\\wg.json. В репозиторий и архив личные данные
не попадают.
"""
import base64
import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.request

P = 2 ** 255 - 19
A24 = 121665


def _clamp(k):
    k = bytearray(k)
    k[0] &= 248
    k[31] &= 127
    k[31] |= 64
    return bytes(k)


def x25519(scalar, u):
    """RFC 7748 X25519 (нужен только для генерации ключа WireGuard)."""
    k = int.from_bytes(_clamp(scalar), "little")
    x1 = int.from_bytes(u, "little") & ((1 << 255) - 1)
    x2, z2, x3, z3 = 1, 0, x1, 1
    swap = 0
    for t in range(254, -1, -1):
        kt = (k >> t) & 1
        swap ^= kt
        if swap:
            x2, x3 = x3, x2
            z2, z3 = z3, z2
        swap = kt
        a = (x2 + z2) % P
        aa = a * a % P
        b = (x2 - z2) % P
        bb = b * b % P
        e = (aa - bb) % P
        c = (x3 + z3) % P
        d = (x3 - z3) % P
        da = d * a % P
        cb = c * b % P
        x3 = (da + cb) ** 2 % P
        z3 = x1 * (da - cb) ** 2 % P
        x2 = aa * bb % P
        z2 = e * (aa + A24 * e) % P
    if swap:
        x2, x3 = x3, x2
        z2, z3 = z3, z2
    return (x2 * pow(z2, P - 2, P) % P).to_bytes(32, "little")


def _b64(raw):
    return base64.b64encode(raw).decode("ascii")


def generate_keypair():
    priv = os.urandom(32)
    pub = x25519(priv, (9).to_bytes(32, "little"))
    return priv, pub


def register():
    priv, pub = generate_keypair()
    body = {
        "key": _b64(pub),
        "install_id": "",
        "fcm_token": "",
        "tos": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "model": "PC",
        "serial_number": "",
        "locale": "en_US",
    }
    data = json.dumps(body).encode()
    last_err = None
    for url in ("https://api.cloudflareclient.com/v0a2158/reg",
                "https://api.cloudflareclient.com/v0i1909051800/reg"):
        req = urllib.request.Request(url, data=data, method="POST", headers={
            "Content-Type": "application/json; charset=utf-8",
            "CF-Client-Version": "a-6.10-2158",
            "Accept": "application/json; charset=utf-8",
            "User-Agent": "okhttp/3.12.1",
        })
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                txt = r.read().decode("utf-8")
            resp = json.loads(txt)
            cfg = resp["config"]
            peer = cfg["peers"][0]
            addrs = cfg["interface"]["addresses"]
            ep = peer.get("endpoint") or {}
            return {
                "private_key": _b64(priv),
                "public_key": _b64(pub),
                "peer_public_key": peer["public_key"],
                "v4": addrs["v4"],
                "v6": addrs.get("v6", ""),
                "device_id": resp.get("id", ""),
                "host": ep.get("host", "engage.cloudflareclient.com"),
                "ports": ep.get("ports") or [2408, 500, 1701, 4500],
            }
        except Exception as e:
            last_err = e
    raise RuntimeError("Cloudflare registration failed: %r" % (last_err,))


def ensure_profile(root, log=print):
    path = os.path.join(root, "usque", "wg.json")
    if os.path.exists(path):
        return True
    try:
        prof = register()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(prof, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        log("Профиль WireGuard WARP создан: %s, адрес %s, peer %s..." % (
            prof["host"], prof["v4"], prof["peer_public_key"][:8]))
        return True
    except Exception as e:
        log("Профиль WireGuard WARP НЕ создан: %s" % e)
        return False


if __name__ == "__main__":
    root = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def console(msg):
        print(msg)
        try:
            logs = os.path.join(root, "logs")
            os.makedirs(logs, exist_ok=True)
            with open(os.path.join(logs, "zerok.log"), "a", encoding="utf-8") as f:
                f.write("%s [wg-register] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
        except Exception:
            pass

    sys.exit(0 if ensure_profile(root, console) else 1)
