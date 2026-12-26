# -*- coding: utf-8 -*-
"""Проверка связи Zero-K через WARP (портативная версия).

1. Обычный интернет без прокси (прямой). Провал из-за сертификата
   (HTTPS-фильтр антивируса или неверная дата) ошибкой НЕ считается.
2. HTTPS zero-k.info:443 через туннель 127.0.0.1:12080 (WARP).
3. Лобби zero-k.info:8200 через WARP: Welcome + пробный Login.
4. UDP через WARP: DNS-запрос через SOCKS5 UDP ASSOCIATE.
5. Hold: держим сокет лобби HOLD секунд.
После старта первый провал может быть из-за прогрева: быстрые проверки
повторяются один раз через 5 с.
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import health  # noqa: E402

HOLD = 20.0
RETRY_DELAY = 5.0


def tunnel_checks(with_hold=False):
    res = []
    ok, msg = health.https_zero_k_probe()
    res.append(("HTTPS via WARP", "ok" if ok else "fail", msg))
    ok, msg = health.lobby_probe()
    res.append(("Lobby 8200 via WARP", "ok" if ok else "fail", msg))
    ok, msg = health.udp_probe()
    res.append(("UDP via WARP", "ok" if ok else "fail", msg))
    if with_hold:
        ok, msg = health.hold_probe(HOLD)
        res.append(("Lobby 8200 hold %.0fs" % HOLD, "ok" if ok else "fail", msg))
    return res


def print_results(results):
    for name, state, msg in results:
        tag = {"ok": "OK  ", "warn": "WARN", "fail": "FAIL"}[state]
        print("[%s] %-25s %s" % (tag, name, msg), flush=True)


def main():
    results = []
    state, msg = health.direct_probe()
    if state == "ok":
        results.append(("Direct internet", "ok", msg))
    elif state == "cert":
        results.append(("Direct internet", "warn",
                        "проверка сертификата не прошла (%s). Обычно это HTTPS-фильтр антивируса "
                        "или неверная дата на ПК. На игру не влияет." % msg))
    else:
        results.append(("Direct internet", "warn",
                        "прямой доступ не отвечает (%s). На игру не влияет, если туннель работает." % msg))

    checks = tunnel_checks(with_hold=False)
    if any(s == "fail" for _, s, _ in checks):
        print("Первая проверка не прошла (после старта это бывает из-за прогрева) — повтор через %.0f с..." % RETRY_DELAY, flush=True)
        time.sleep(RETRY_DELAY)
        checks = tunnel_checks(with_hold=False)
    ok, msg = health.hold_probe(HOLD)
    checks.append(("Lobby 8200 hold %.0fs" % HOLD, "ok" if ok else "fail", msg))
    results.extend(checks)
    print_results(results)
    failed = [r for r in results if r[1] == "fail"]
    print("")
    if failed:
        print("ИТОГ: есть проблемы (%d). Причина и шаги — в логе: %s" % (
            len(failed), os.path.join(ROOT, "logs", "zerok.log")))
        return 1
    print("ИТОГ: туннель Zero-K работает. Можно запускать игру.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
