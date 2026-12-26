# -*- coding: utf-8 -*-
"""Ожидание состояния сторожа: up (туннель работает) или off (выключен)."""
import json
import os
import sys
import time


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def read_desired(root):
    try:
        with open(os.path.join(root, "state", "desired.txt"), encoding="utf-8") as f:
            return f.read().strip().lower()
    except Exception:
        return ""


def main():
    if len(sys.argv) < 3:
        print("usage: wait_state.py <root> <up|off> [timeout]")
        return 2
    root = os.path.abspath(sys.argv[1])
    target = sys.argv[2].lower()
    try:
        timeout = float(sys.argv[3])
    except Exception:
        timeout = 90.0
    status_file = os.path.join(root, "state", "status.json")
    log_file = os.path.join(root, "logs", "zerok.log")
    t_start = time.time()
    end = time.time() + timeout
    last_line = ""
    while time.time() < end:
        st = read_json(status_file, {}) or {}
        phase = str(st.get("phase", ""))
        up = bool(st.get("up"))
        updated = float(st.get("updated") or 0)
        fresh = updated >= t_start
        desired = read_desired(root)
        if target == "up" and fresh and phase == "up" and up:
            print("OK: туннель работает (%s)" % st.get("strategy_label", st.get("strategy", "")), flush=True)
            return 0
        if target == "off" and phase in ("stopped", "idle") and not up and desired == "off":
            return 0
        label = st.get("message") or st.get("step") or phase
        if label and label != last_line:
            print("  ... %s" % label, flush=True)
            last_line = label
        time.sleep(0.5)
    st = read_json(status_file, {}) or {}
    if target == "up":
        print("Туннель пока не готов. Последний шаг: %s" % (st.get("step") or "?"), flush=True)
        print("Сообщение: %s" % (st.get("message") or "-"), flush=True)
        print("Лог: %s" % log_file, flush=True)
        print("Сторож продолжает пытаться подключиться в фоне.", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
