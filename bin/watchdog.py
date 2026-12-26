# -*- coding: utf-8 -*-
"""Сторож ZeroK-WARP: запуск, проверка и авто-переподключение туннеля.

Режимы (аргумент командной строки):
  on     — включить туннель и поддерживать его (выходит после OFF);
  guard  — автозапуск при входе в Windows: слушает, проверяет, переподключает;
           если игра запущена, а туннель выключен — включает туннель сам;
  off    — выключить туннель и остановить компоненты;
  best   — status check: перебрать все способы, проверить их,
           выбрать лучший и включить туннель им.

Что делает сторож:
  * запускает usque, warp-shim, sing-box скрытно (без окон cmd);
  * ждёт старт каждого компонента 12-15 с; если не поднялся — гасит и запускает снова;
  * после старта ждёт прогрева 5 с и повторяет проверку каждые 5 с (первый провал — не ошибка);
  * если способ обхода не отвечает (HTTPS через WARP или вход в лобби) — пробует
    следующий способ из bin\\strategies.json: запасные адреса/порты MASQUE,
    HTTP/3 (QUIC), затем обычный WireGuard;
  * раз в 30 с проверяет туннель и вход в лобби; при обрыве переподключается
    сам (сначала тем же способом, потом следующим);
  * после сна/гибернации (пауза часов > 45 с) сразу проверяет и чинит туннель;
  * пишет всё в один понятный лог logs\\zerok.log (какой шаг залип и почему).
"""
import json
import os
import socket
import subprocess
import sys
import time
import traceback

BIN = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BIN)
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import health  # noqa: E402

LOGS = os.path.join(ROOT, "logs")
STATE = os.path.join(ROOT, "state")
PY = os.path.join(ROOT, "python", "python.exe")
USQUE = os.path.join(ROOT, "usque", "usque.exe")
USQUE_CFG = os.path.join(ROOT, "usque", "config.json")
USQUE_RUN = os.path.join(ROOT, "usque", "run-config.json")
WG_PROFILE = os.path.join(ROOT, "usque", "wg.json")
SB = os.path.join(ROOT, "sing-box", "sing-box.exe")
SB_DIR = os.path.join(ROOT, "sing-box")
SB_TPL = os.path.join(SB_DIR, "config.template.json")
SB_CFG = os.path.join(SB_DIR, "config.json")
SB_WG_CFG = os.path.join(SB_DIR, "config.wg.json")
SHIM = os.path.join(SB_DIR, "warp-shim.py")
LOG_FILE = os.path.join(LOGS, "zerok.log")
DESIRED_FILE = os.path.join(STATE, "desired.txt")
STATUS_FILE = os.path.join(STATE, "status.json")
PREFS_FILE = os.path.join(STATE, "prefs.json")
LOCK_FILE = os.path.join(STATE, "watchdog.lock")
STRATEGIES_FILE = os.path.join(BIN, "strategies.json")
WG_REGISTER = os.path.join(BIN, "wg-register.py")
STOP_PS1 = os.path.join(BIN, "stop-ours.ps1")
CLEAN_TUN_PS1 = os.path.join(BIN, "cleanup-wintun.ps1")

SYSTEM_ROOT = os.environ.get("SystemRoot", r"C:\Windows")
POWERSHELL = os.path.join(SYSTEM_ROOT, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
NETSH = os.path.join(SYSTEM_ROOT, "System32", "netsh.exe")
TASKKILL = os.path.join(SYSTEM_ROOT, "System32", "taskkill.exe")
SCHTASKS = os.path.join(SYSTEM_ROOT, "System32", "schtasks.exe")
NETSTAT = os.path.join(SYSTEM_ROOT, "System32", "netstat.exe")

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200
GAME_NAMES = {"spring.exe", "zero-k.exe", "zerok.exe", "chobby.exe"}
# Собственные порты, контрол-порт и имя адаптера этой установки.
# Не совпадают с другой установкой обхода (например, её порты 1080/1085/10811/2080 и адаптер ZeroK-TUN),
# поэтому две установки могут работать на одном ПК одновременно.
USQUE_PORT = 11080
SHIM_PORT = 11085
CTRL_PORT = 11011
MIXED_PORT = 12080
TUN_NAME = "ZeroK-WARP"

children = {}      # name -> {"p": Popen, "log": file, "log_path": str}
_status = {}
_cfg = {}
_strategies = []
_active_idx = 0
_active_kind = "masque"
_own_pid = os.getpid()


# --------------------------------------------------------------------------
# Лог и файлы состояния
# --------------------------------------------------------------------------
def log(msg, component="сторож"):
    line = "%s [%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), component, msg)
    try:
        os.makedirs(LOGS, exist_ok=True)
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > 5 * 1024 * 1024:
            old = LOG_FILE + ".1"
            if os.path.exists(old):
                os.remove(old)
            os.replace(LOG_FILE, old)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    try:
        if sys.stdout is not None and sys.stdout.isatty():
            print(line, flush=True)
    except Exception:
        pass


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json_atomic(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def read_desired():
    try:
        with open(DESIRED_FILE, encoding="utf-8") as f:
            return f.read().strip().lower()
    except Exception:
        return "off"


def set_desired(value):
    os.makedirs(STATE, exist_ok=True)
    with open(DESIRED_FILE, "w", encoding="utf-8") as f:
        f.write("on" if value == "on" else "off")


def update_status(**kw):
    _status.update(kw)
    _status["updated"] = time.time()
    _status["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
    _status["desired"] = read_desired()
    _status["watchdog_pid"] = _own_pid
    try:
        write_json_atomic(STATUS_FILE, _status)
    except Exception:
        pass


def load_strategies():
    global _cfg, _strategies
    data = read_json(STRATEGIES_FILE, {}) or {}
    _cfg = data
    _strategies = [s for s in data.get("strategies", []) if isinstance(s, dict) and s.get("id")]
    return _strategies


def pref_index(strategies):
    prefs = read_json(PREFS_FILE, {}) or {}
    sid = prefs.get("strategy_id")
    for i, s in enumerate(strategies):
        if s.get("id") == sid:
            return i
    return 0


def save_prefs(sid):
    try:
        write_json_atomic(PREFS_FILE, {"strategy_id": sid, "saved": time.strftime("%Y-%m-%d %H:%M:%S")})
    except Exception:
        pass


# --------------------------------------------------------------------------
# Один экземпляр сторожа
# --------------------------------------------------------------------------
class InstanceLock:
    def __init__(self):
        os.makedirs(STATE, exist_ok=True)
        self.f = open(LOCK_FILE, "a+b")
        self.f.seek(0, os.SEEK_END)
        if self.f.tell() == 0:
            self.f.write(b"0")
            self.f.flush()
        self.f.seek(0)

    def acquire(self):
        try:
            import msvcrt
            msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except Exception:
            return False

    def release(self):
        try:
            import msvcrt
            self.f.seek(0)
            msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
        except Exception:
            pass
        try:
            self.f.close()
        except Exception:
            pass


# --------------------------------------------------------------------------
# Процессы и порты
# --------------------------------------------------------------------------
def port_open(port, host="127.0.0.1", timeout=0.5):
    try:
        s = socket.create_connection((host, port), timeout=timeout)
        s.close()
        return True
    except Exception:
        return False


def run_hidden(cmd, timeout=30):
    try:
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW,
                              timeout=timeout).returncode
    except Exception:
        return -1


def cleanup_tun():
    try:
        os.makedirs(LOGS, exist_ok=True)
        with open(os.path.join(LOGS, "wintun-cleanup.log"), "ab") as f:
            subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", CLEAN_TUN_PS1,
                            "-Name", TUN_NAME],
                           stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                           creationflags=CREATE_NO_WINDOW, timeout=25)
    except Exception as e:
        log("очистка адаптера %s: %s" % (TUN_NAME, e))


def stop_orphans():
    run_hidden([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", STOP_PS1,
                "-Root", ROOT, "-KeepPid", str(_own_pid)], timeout=25)


def spawn(name, cmd, cwd, log_path):
    os.makedirs(LOGS, exist_ok=True)
    out = open(log_path, "ab")
    p = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                         creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP, close_fds=True)
    children[name] = {"p": p, "log": out, "log_path": log_path, "started": time.time()}
    log("запущен %s (pid %d)" % (name, p.pid))
    return p


def alive(name):
    info = children.get(name)
    return bool(info) and info["p"].poll() is None


def exit_code(name):
    info = children.get(name)
    if not info:
        return "?"
    rc = info["p"].poll()
    return "?" if rc is None else str(rc)


def stop_child(name, reason=""):
    info = children.pop(name, None)
    if not info:
        return
    p = info["p"]
    pid = p.pid
    try:
        if p.poll() is None:
            subprocess.run([TASKKILL, "/PID", str(pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=CREATE_NO_WINDOW, timeout=10)
    except Exception:
        try:
            p.kill()
        except Exception:
            pass
    try:
        p.wait(timeout=5)
    except Exception:
        pass
    try:
        info["log"].close()
    except Exception:
        pass
    log("остановлен %s (pid %d)%s" % (name, pid, (": " + reason) if reason else ""))


def stop_components(reason="", cleanup=True):
    for name in ("shim", "usque", "sing-box"):
        stop_child(name, reason)
    stop_orphans()
    if cleanup:
        cleanup_tun()


def tun_exists():
    try:
        out = subprocess.run([NETSH, "interface", "show", "interface"], stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, errors="replace",
                             creationflags=CREATE_NO_WINDOW, timeout=10).stdout
        return TUN_NAME.lower() in out.lower()
    except Exception:
        return False


def set_tun_dns_none():
    for fam in ("ipv4", "ipv6"):
        run_hidden([NETSH, "interface", fam, "set", "dnsservers", "name=" + TUN_NAME,
                    "source=static", "address=none", "validate=no"], timeout=10)


def list_process_names():
    """Быстрый список имён процессов через WinAPI (без запуска tasklist)."""
    try:
        import ctypes
        import ctypes.wintypes as wt
        psapi = ctypes.WinDLL("psapi")
        kernel32 = ctypes.WinDLL("kernel32")
        psapi.EnumProcesses.argtypes = [ctypes.POINTER(wt.DWORD), wt.DWORD, ctypes.POINTER(wt.DWORD)]
        psapi.EnumProcesses.restype = wt.BOOL
        kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        kernel32.OpenProcess.restype = wt.HANDLE
        kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
        kernel32.QueryFullProcessImageNameW.restype = wt.BOOL
        kernel32.CloseHandle.argtypes = [wt.HANDLE]
        kernel32.CloseHandle.restype = wt.BOOL
        count = 2048
        arr = (wt.DWORD * count)()
        cb = wt.DWORD()
        if not psapi.EnumProcesses(arr, ctypes.sizeof(arr), ctypes.byref(cb)):
            return set()
        names = set()
        n = cb.value // ctypes.sizeof(wt.DWORD)
        for pid in arr[:n]:
            if pid == 0:
                continue
            h = kernel32.OpenProcess(0x1000, False, pid)
            if not h:
                continue
            try:
                buf = ctypes.create_unicode_buffer(1024)
                sz = wt.DWORD(1024)
                if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(sz)):
                    names.add(os.path.basename(buf.value).lower())
            finally:
                kernel32.CloseHandle(h)
        return names
    except Exception:
        return set()


def game_running():
    try:
        return bool(list_process_names() & GAME_NAMES)
    except Exception:
        return False


def wait_for(cond, timeout, tick=0.5):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(tick)
    return cond()


def wait_alive(name, cond, timeout, tick=0.5):
    """Wait until cond() is true; stop early if the process died."""
    end = time.time() + timeout
    while time.time() < end:
        if not alive(name):
            return False
        if cond():
            return True
        time.sleep(tick)
    return alive(name) and cond()


def wait_while_on(seconds):
    end = time.time() + seconds
    while time.time() < end:
        if read_desired() != "on":
            return False
        time.sleep(0.5)
    return read_desired() == "on"


# --------------------------------------------------------------------------
# Запуск компонентов выбранного способа
# --------------------------------------------------------------------------
def prepare_usque_config(strategy):
    with open(USQUE_CFG, encoding="utf-8") as f:
        cfg = json.load(f)
    if strategy.get("mode", "h2") == "h2":
        cfg["endpoint_h2_v4"] = strategy["endpoint"]
    else:
        cfg["endpoint_v4"] = strategy["endpoint"]
    with open(USQUE_RUN, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def write_wg_config(strategy):
    with open(WG_PROFILE, encoding="utf-8") as f:
        wg = json.load(f)
    tpl = read_json(SB_TPL)
    if not tpl:
        raise RuntimeError("нет %s" % SB_TPL)
    root_url = ROOT.replace("\\", "/").rstrip("/")
    tpl = json.loads(json.dumps(tpl).replace("__ROOT__", root_url))
    tpl["outbounds"] = [o for o in tpl.get("outbounds", []) if o.get("tag") != "warp"]
    addrs = [wg["v4"] + "/32"]
    if wg.get("v6"):
        addrs.append(wg["v6"] + "/128")
    tpl["endpoints"] = [{
        "type": "wireguard",
        "tag": "warp",
        "mtu": 1280,
        "address": addrs,
        "private_key": wg["private_key"],
        "peers": [{
            "address": strategy["endpoint"],
            "port": int(strategy["port"]),
            "public_key": wg["peer_public_key"],
            "allowed_ips": ["0.0.0.0/0", "::/0"],
            "persistent_keepalive_interval": 25,
        }],
    }]
    with open(SB_WG_CFG, "w", encoding="utf-8") as f:
        json.dump(tpl, f, indent=2)


def port_listener_pid(port):
    """PID процесса, который слушает 127.0.0.1:port (или 0.0.0.0:port), или None."""
    try:
        out = subprocess.run([NETSTAT, "-ano", "-p", "tcp"], stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, errors="replace",
                             creationflags=CREATE_NO_WINDOW, timeout=10).stdout
    except Exception:
        return None
    suffix = ":%d" % port
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0].upper() == "TCP" and parts[3].upper() == "LISTENING":
            local = parts[1]
            if local.endswith(suffix) and (local.startswith("127.0.0.1:") or local.startswith("0.0.0.0:")):
                try:
                    return int(parts[4])
                except Exception:
                    pass
    return None


def foreign_port_owner(port):
    """Если порт слушает не наш процесс — вернуть текст ошибки."""
    pid = port_listener_pid(port)
    if not pid:
        return ""
    own = {info["p"].pid for info in children.values() if info["p"].poll() is None}
    if pid in own:
        return ""
    return "порт 127.0.0.1:%d уже занят другим процессом (PID %d)" % (port, pid)


def wait_port_free(port, timeout=3.0):
    """Дождаться, пока порт освободится после остановки своих процессов."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        conflict = foreign_port_owner(port)
        if not conflict:
            return ""
        time.sleep(0.3)
    return foreign_port_owner(port)


def port_owned(name, port):
    """Порт слушает именно наш дочерний процесс name."""
    info = children.get(name)
    return bool(info) and port_listener_pid(port) == info["p"].pid


def start_usque(strategy):
    mode = strategy.get("mode", "h2")
    cmd = [USQUE, "socks"]
    if mode == "h2":
        cmd.append("--http2")
    cmd += ["-m", "1280", "--always-reconnect", "--udp-timeout", "5m",
            "-b", "127.0.0.1", "-p", str(USQUE_PORT), "-P", str(strategy["port"]), "-c", USQUE_RUN]
    spawn("usque", cmd, cwd=os.path.join(ROOT, "usque"), log_path=os.path.join(LOGS, "usque.log"))


def launch_usque(strategy):
    timeout = int(_cfg.get("start_timeout", 12))
    for attempt in (1, 2):
        conflict = wait_port_free(USQUE_PORT)
        if conflict:
            log("ШАГ usque-start: %s" % conflict)
            return False, "step=usque-start: %s" % conflict
        start_usque(strategy)
        if wait_alive("usque", lambda: port_owned("usque", USQUE_PORT), timeout):
            log("usque слушает 127.0.0.1:%d (попытка %d)" % (USQUE_PORT, attempt))
            return True, ""
        if alive("usque"):
            why = "usque не открыл порт %d за %d с" % (USQUE_PORT, timeout)
        else:
            why = "usque завершился с кодом %s (см. logs\\usque.log)" % exit_code("usque")
        log("ШАГ usque-start: %s (попытка %d) — гашу и запускаю снова" % (why, attempt))
        stop_child("usque", "не поднялся")
        if attempt == 1:
            time.sleep(1.5)
    return False, "step=usque-start: %s" % why


def launch_shim():
    for attempt in (1, 2):
        conflict = wait_port_free(SHIM_PORT)
        if conflict:
            log("ШАГ shim-start: %s" % conflict)
            return False, "step=shim-start: %s" % conflict
        spawn("shim", [PY, SHIM], cwd=SB_DIR, log_path=os.path.join(LOGS, "warp-shim.log"))
        if wait_alive("shim", lambda: port_owned("shim", SHIM_PORT), 8):
            log("warp-shim слушает 127.0.0.1:%d (попытка %d)" % (SHIM_PORT, attempt))
            return True, ""
        why = ("warp-shim не открыл порт %d за 8 с" % SHIM_PORT if alive("shim")
               else "warp-shim завершился с кодом %s (см. logs\\warp-shim.log)" % exit_code("shim"))
        log("ШАГ shim-start: %s (попытка %d) — гашу и запускаю снова" % (why, attempt))
        stop_child("shim", "не поднялся")
        if attempt == 1:
            time.sleep(1.5)
    return False, "step=shim-start: %s" % why


def launch_singbox(kind):
    cfg_path = SB_WG_CFG if kind == "wireguard" else SB_CFG
    timeout = max(12, int(_cfg.get("start_timeout", 12))) + 3
    why = ""
    for attempt in (1, 2):
        conflict = wait_port_free(MIXED_PORT)
        if conflict:
            log("ШАГ singbox-start: %s" % conflict)
            return False, "step=singbox-start: %s" % conflict
        spawn("sing-box", [SB, "run", "-c", cfg_path], cwd=SB_DIR,
              log_path=os.path.join(LOGS, "singbox-stdout.log"))
        if wait_alive("sing-box", lambda: tun_exists() and port_owned("sing-box", MIXED_PORT), timeout, tick=0.6):
            set_tun_dns_none()
            log("sing-box поднял адаптер %s и порт %d (попытка %d)" % (TUN_NAME, MIXED_PORT, attempt))
            return True, ""
        if alive("sing-box"):
            why = "TUN %s или порт %d не появились за %d с" % (TUN_NAME, MIXED_PORT, timeout)
        else:
            why = "sing-box завершился с кодом %s (см. logs\\singbox.log)" % exit_code("sing-box")
        log("ШАГ singbox-start: %s (попытка %d) — гашу и запускаю снова" % (why, attempt))
        stop_child("sing-box", "не поднялся")
        cleanup_tun()
        if attempt == 1:
            time.sleep(1.5)
    return False, "step=singbox-start: %s" % why


def verify_tunnel(attempts=3):
    """Прогрев 5 с уже выполнен; быстрые проверки с повтором каждые 5 с."""
    delay = float(_cfg.get("probe_retry_delay", 5))
    step, detail = "https-check", "нет ответа"
    for i in range(attempts):
        if read_desired() != "on":
            return False, "off", "выключено пользователем"
        if i > 0:
            log("первый провал не считается ошибкой: повторная проверка через %d с" % delay)
            time.sleep(delay)
            if read_desired() != "on":
                return False, "off", "выключено пользователем"
        ok, msg = health.warp_trace_probe(timeout=8)
        log("проверка туннеля (HTTPS 1.1.1.1/cdn-cgi/trace через WARP): %s — %s" % ("OK" if ok else "FAIL", msg))
        if not ok:
            step, detail = "https-check", msg
            update_status(step="https-check", message="Ожидание туннеля (HTTPS через WARP)…")
            continue
        ok2, msg2 = health.lobby_probe(timeout=10)
        log("проверка лобби Zero-K (вход через WARP): %s — %s" % ("OK" if ok2 else "FAIL", msg2))
        if not ok2:
            step, detail = "lobby-login", msg2
            update_status(step="lobby-login", message="Туннель есть, но лобби не логинится…")
            continue
        update_status(step="verify-ok")
        return True, "", msg2
    return False, step, detail


def try_strategy(strategy, attempt_no):
    """Одна попытка: запустить компоненты способа, прогреть, проверить."""
    global _active_idx, _active_kind
    sid = strategy["id"]
    label = strategy.get("label", sid)
    kind = strategy.get("kind", "masque")
    log("попытка %d: способ «%s» (%s)" % (attempt_no, label, sid))
    update_status(phase="connecting", up=False, strategy=sid, strategy_label=label,
                  attempt=attempt_no, step="stop-old",
                  message="Переключаюсь на способ: %s" % label,
                  https_ok=False, lobby_ok=False)
    stop_components("перед подключением")
    if read_desired() != "on":
        return False, "step=off: выключено пользователем"
    t0 = time.time()
    if kind == "masque":
        if not os.path.exists(USQUE_CFG):
            return False, "step=usque-profile: нет usque\\config.json (запустите Install.bat)"
        update_status(step="usque-config", message="Подготовка профиля usque…")
        try:
            prepare_usque_config(strategy)
        except Exception as e:
            return False, "step=usque-config: %s" % (e,)
        update_status(step="usque-start", message="Запуск usque (туннель MASQUE)…")
        ok, detail = launch_usque(strategy)
        if not ok:
            return False, detail
        update_status(step="shim-start", message="Запуск warp-shim…")
        ok, detail = launch_shim()
        if not ok:
            return False, detail
        update_status(step="singbox-start", message="Запуск sing-box (адаптер %s)…" % TUN_NAME)
        ok, detail = launch_singbox("masque")
        if not ok:
            return False, detail
    elif kind == "wireguard":
        if not os.path.exists(WG_PROFILE):
            update_status(step="wireguard-profile", message="Регистрация запасного WireGuard-профиля…")
            log("нет профиля WireGuard — регистрирую запасной профиль WARP")
            run_hidden([PY, WG_REGISTER, ROOT], timeout=50)
        if not os.path.exists(WG_PROFILE):
            return False, "step=wireguard-profile: не удалось создать профиль WireGuard (см. logs\\zerok.log)"
        try:
            write_wg_config(strategy)
        except Exception as e:
            return False, "step=wireguard-config: %s" % (e,)
        update_status(step="singbox-start", message="Запуск sing-box (запасной туннель WireGuard)…")
        ok, detail = launch_singbox("wireguard")
        if not ok:
            return False, detail
    else:
        return False, "step=strategy: неизвестный тип %r" % (kind,)

    ready = time.time() - t0
    update_status(step="warmup", message="Туннель поднят за %.0f с, прогрев и проверка…" % ready)
    log("компоненты запущены за %.1f с; жду прогрев 5 с перед первой проверкой" % ready)
    time.sleep(5)
    ok, step, detail = verify_tunnel()
    if not ok:
        stop_components("способ не ответил")
        return False, "step=%s: %s" % (step, detail)
    update_status(step="udp-check", message="Проверка UDP через WARP…")
    ok_udp, udp_msg = health.udp_probe(timeout=8)
    log("UDP через WARP: %s" % (("OK — " + udp_msg) if ok_udp else ("FAIL — " + udp_msg)))
    dt = time.time() - t0
    _active_idx = _strategies.index(strategy) if strategy in _strategies else 0
    _active_kind = kind
    update_status(phase="up", up=True, step="up", message="Туннель работает: %s" % label,
                  https_ok=True, lobby_ok=True, udp_ok=ok_udp,
                  up_since=time.strftime("%Y-%m-%d %H:%M:%S"))
    log("ТУННЕЛЬ РАБОТАЕТ способом «%s» за %.1f с (UDP: %s)" % (label, dt, "OK" if ok_udp else "нет"))
    return True, "ok"


def connect_cycle(start_idx, attempt_base=0):
    """Перебирает способы по кругу, пока какой-нибудь не заработает или не придёт OFF."""
    n = len(_strategies)
    if n == 0:
        log("ОШИБКА: список способов пуст (%s)" % STRATEGIES_FILE)
        update_status(phase="waiting", up=False, message="Нет списка способов подключения")
        wait_while_on(30)
        return False
    base = start_idx % n
    idx = base
    tried = 0
    while read_desired() == "on":
        tried += 1
        strategy = _strategies[idx]
        ok, detail = try_strategy(strategy, attempt_base + tried)
        if ok:
            save_prefs(strategy["id"])
            return True
        if read_desired() != "on":
            return False
        log("способ «%s» не сработал: %s" % (strategy.get("label", strategy["id"]), detail))
        update_status(phase="switching", up=False, step="switch",
                      message="Способ не отвечает (%s). Пробую следующий…" % strategy.get("label", strategy["id"]))
        idx = (idx + 1) % n
        if idx == base:
            pause = int(_cfg.get("cycle_pause", 15))
            log("перебраны все способы (%d), пауза %d с и начинаю круг заново" % (n, pause))
            update_status(phase="waiting", up=False, step="switch",
                          message="Ни один способ пока не отвечает. Новый круг через %d с…" % pause)
            wait_while_on(pause)
            return False
    return False


def quick_check():
    ok, msg = health.warp_trace_probe(timeout=8)
    if not ok:
        return False, "https-check", msg
    ok2, msg2 = health.lobby_probe(timeout=10)
    if not ok2:
        return False, "lobby-login", msg2
    return True, "", msg2


# --------------------------------------------------------------------------
# Главный цикл
# --------------------------------------------------------------------------
def main_loop(watch_game):
    global _active_idx, _active_kind
    load_strategies()
    n = len(_strategies)
    idx = pref_index(_strategies) if n else 0
    _active_idx = idx
    _active_kind = _strategies[idx].get("kind", "masque") if n else "masque"
    health_interval = int(_cfg.get("health_interval", 30))
    retry_delay = float(_cfg.get("probe_retry_delay", 5))
    mode = "guard" if watch_game else "on"
    log("сторож ZeroK-WARP 2.2 запущен (режим %s, способов в списке: %d)" % (mode, n))
    update_status(phase="starting", up=False, mode=mode, message="Сторож запущен")
    up = False
    next_health = 0.0
    last_tick = time.time()
    last_ok_log = time.time()
    game_prev = game_running() if watch_game else False
    while True:
        now = time.time()
        if up and now - last_tick > 45:
            gap = now - last_tick
            log("обнаружен выход из сна/гибернации (пауза %.0f с) — сразу проверяю туннель" % gap)
            next_health = 0.0
            update_status(message="Выход из сна: проверка туннеля…")
        last_tick = now
        desired = read_desired()
        if watch_game:
            game_now = game_running()
            if game_now and not game_prev:
                log("обнаружен запуск игры (spring.exe / Zero-K) — проверяю туннель")
                if desired != "on":
                    log("туннель был выключен: включаю автоматически для игры")
                    set_desired("on")
                    desired = "on"
                next_health = 0.0
            game_prev = game_now
        if desired != "on":
            if up or children:
                log("получена команда OFF — останавливаю туннель")
                update_status(phase="stopping", message="Выключение…")
                stop_components("команда OFF")
                up = False
                next_health = 0.0
            if not watch_game:
                update_status(phase="stopped", up=False, strategy="", strategy_label="",
                              step="off", message="Туннель выключен")
                log("желаемое состояние OFF — сторож завершает работу")
                return 0
            if _status.get("phase") != "idle":
                update_status(phase="idle", up=False, strategy="", strategy_label="", step="off",
                              message="Туннель выключен. Запуск игры включит его автоматически.")
            time.sleep(1.0)
            continue
        if not up:
            update_status(phase="connecting", up=False, message="Подключение…")
            ok = connect_cycle(_active_idx)
            if ok:
                up = True
                next_health = time.time() + health_interval
                last_ok_log = time.time()
            last_tick = time.time()
            continue
        # Туннель поднят: следим за процессами
        expected = ["sing-box"] + (["usque", "shim"] if _active_kind == "masque" else [])
        dead = [name for name in expected if not alive(name)]
        if not dead and not port_open(MIXED_PORT, timeout=0.4):
            dead = ["порт %d" % MIXED_PORT]
        if dead:
            log("компонент недоступен (%s) — переподключаюсь" % ", ".join(dead))
            up = False
            update_status(phase="reconnecting", up=False, step="component-down",
                          message="Компонент остановился (%s). Переподключаюсь…" % ", ".join(dead))
            ok, detail = try_strategy(_strategies[_active_idx], 0)
            if ok:
                up = True
                next_health = time.time() + health_interval
                last_ok_log = time.time()
            else:
                log("переподключение тем же способом не удалось (%s) — переключаюсь на следующий" % detail)
                _active_idx = (_active_idx + 1) % n
            last_tick = time.time()
            continue
        if time.time() >= next_health:
            if read_desired() != "on":
                continue
            ok, step, detail = quick_check()
            if not ok:
                log("проверка не прошла (%s: %s). Повтор через %d с — первый провал не считается ошибкой" % (
                    step, detail, retry_delay))
                update_status(phase="checking", message="Проверка не прошла (%s), повтор через %d с…" % (step, retry_delay))
                if not wait_while_on(retry_delay):
                    continue
                ok, step, detail = quick_check()
                if not ok:
                    log("повторная проверка тоже не прошла (%s: %s) — переподключаюсь" % (step, detail))
                    update_status(phase="reconnecting", up=False, step=step,
                                  message="Связь пропала (%s). Переподключаюсь…" % step)
                    up = False
                    ok, detail = try_strategy(_strategies[_active_idx], 0)
                    if ok:
                        up = True
                        next_health = time.time() + health_interval
                        last_ok_log = time.time()
                    else:
                        log("тот же способ не помог (%s) — переключаюсь на следующий" % detail)
                        _active_idx = (_active_idx + 1) % n
                    last_tick = time.time()
                    continue
                log("повторная проверка OK — туннель работает")
                update_status(phase="up", up=True, step="up",
                              message="Туннель работает: %s" % _strategies[_active_idx].get("label", ""))
            else:
                update_status(phase="up", up=True, step="up", https_ok=True, lobby_ok=True,
                              message="Туннель работает: %s" % _strategies[_active_idx].get("label", ""))
                if time.time() - last_ok_log >= 600:
                    log("плановая проверка OK (%s)" % detail)
                    last_ok_log = time.time()
            next_health = time.time() + health_interval
        time.sleep(1.0)


# --------------------------------------------------------------------------
# Команды
# --------------------------------------------------------------------------
def cmd_on():
    set_desired("on")
    lock = InstanceLock()
    if not lock.acquire():
        log("сторож уже запущен — передал команду ON", "watchdog.py")
        return 0
    try:
        return main_loop(watch_game=False)
    except KeyboardInterrupt:
        return 0
    finally:
        lock.release()


def cmd_guard():
    lock = InstanceLock()
    if not lock.acquire():
        log("сторож уже запущен — второй экземпляр не нужен", "watchdog.py")
        return 0
    try:
        return main_loop(watch_game=True)
    except KeyboardInterrupt:
        return 0
    finally:
        lock.release()


def cmd_off():
    set_desired("off")
    lock = InstanceLock()
    if not lock.acquire():
        # сторож уже работает: ждём, пока он сам остановит туннель
        end = time.time() + 35
        while time.time() < end:
            st = read_json(STATUS_FILE, {}) or {}
            if st.get("phase") in ("stopped", "idle") and not st.get("up"):
                return 0
            time.sleep(0.5)
        log("сторож не ответил на OFF за 35 с — останавливаю компоненты напрямую", "watchdog.py")
    try:
        log("команда OFF: останавливаю туннель", "watchdog.py")
        stop_components("команда OFF")
        update_status(phase="stopped", up=False, strategy="", strategy_label="", step="off",
                      message="Туннель выключен")
        return 0
    finally:
        lock.release()


# --------------------------------------------------------------------------
# Status check: перебор всех способов и выбор лучшего
# --------------------------------------------------------------------------
def _strategy_proto(strategy):
    kind = strategy.get("kind", "masque")
    if kind == "wireguard":
        return "WireGuard"
    mode = str(strategy.get("mode", "h2")).lower()
    return "MASQUE HTTP/3" if mode == "h3" else "MASQUE HTTP/2"


def _start_for_check(strategy):
    """Запустить компоненты способа для проверки (без проверки desired)."""
    kind = strategy.get("kind", "masque")
    t0 = time.time()
    if kind == "masque":
        if not os.path.exists(USQUE_CFG):
            return False, "нет usque\\config.json (запустите Install.bat)", 0.0
        try:
            prepare_usque_config(strategy)
        except Exception as e:
            return False, "usque-config: %s" % (e,), 0.0
        ok, detail = launch_usque(strategy)
        if not ok:
            return False, detail, time.time() - t0
        ok, detail = launch_shim()
        if not ok:
            return False, detail, time.time() - t0
        ok, detail = launch_singbox("masque")
        if not ok:
            return False, detail, time.time() - t0
    elif kind == "wireguard":
        if not os.path.exists(WG_PROFILE):
            run_hidden([PY, WG_REGISTER, ROOT], timeout=50)
        if not os.path.exists(WG_PROFILE):
            return False, "wireguard-profile: не удалось создать профиль WireGuard", 0.0
        try:
            write_wg_config(strategy)
        except Exception as e:
            return False, "wireguard-config: %s" % (e,), 0.0
        ok, detail = launch_singbox("wireguard")
        if not ok:
            return False, detail, time.time() - t0
    else:
        return False, "неизвестный тип %r" % (kind,), 0.0
    return True, "", time.time() - t0


def cmd_best():
    """Перебрать все способы из strategies.json, проверить и выбрать лучший."""
    load_strategies()
    n = len(_strategies)
    if n == 0:
        print("Нет списка способов: %s" % STRATEGIES_FILE)
        return 1
    prev_desired = read_desired()
    set_desired("on")
    log("=== STATUS CHECK: проверка всех способов (%d) ===" % n, "best")
    print("Проверка всех способов обхода (%d). Это может занять несколько минут..." % n, flush=True)
    results = []
    warm = 3.0
    for i, strategy in enumerate(_strategies, 1):
        proto = _strategy_proto(strategy)
        addr = "%s:%s" % (strategy.get("endpoint", "?"), strategy.get("port", "?"))
        stop_components("перед проверкой способа")
        print("[%2d/%d] %-15s %-22s ... " % (i, n, proto, addr), end="", flush=True)
        t0 = time.time()
        row = {"strategy": strategy, "proto": proto, "addr": addr,
               "start_ok": False, "https_ok": False, "lobby_ok": False, "udp_ok": False,
               "https_time": None, "lobby_time": None, "udp_time": None,
               "check_time": 0.0, "detail": ""}
        ok, detail, _start_sec = _start_for_check(strategy)
        row["start_ok"] = ok
        if ok:
            time.sleep(warm)
            t1 = time.time()
            h_ok, h_msg = health.warp_trace_probe(timeout=6)
            row["https_ok"] = h_ok
            row["https_time"] = time.time() - t1
            if h_ok:
                t2 = time.time()
                l_ok, l_msg = health.lobby_probe(timeout=8)
                row["lobby_ok"] = l_ok
                row["lobby_time"] = time.time() - t2
                if l_ok:
                    t3 = time.time()
                    u_ok, u_msg = health.udp_probe(timeout=6)
                    row["udp_ok"] = u_ok
                    row["udp_time"] = time.time() - t3
                    row["detail"] = "" if u_ok else u_msg
                else:
                    row["detail"] = l_msg
            else:
                row["detail"] = h_msg
        else:
            row["detail"] = detail
        row["check_time"] = time.time() - t0
        row["working"] = bool(ok and row["https_ok"] and row["lobby_ok"] and row["udp_ok"])
        results.append(row)
        print("%s (%.1f с)%s" % ("OK" if row["working"] else "FAIL", row["check_time"],
                                  "" if row["working"] else (" — " + row["detail"][:100])), flush=True)
        log("status-check %s %s: %s (запуск %s, https %s, лобби %s, udp %s, время %.1f с) %s" % (
            proto, addr, "OK" if row["working"] else "FAIL",
            "OK" if ok else "FAIL", "OK" if row["https_ok"] else "FAIL",
            "OK" if row["lobby_ok"] else "FAIL", "OK" if row["udp_ok"] else "FAIL",
            row["check_time"], row["detail"][:200]), "best")
    stop_components("конец проверки способов")

    print("", flush=True)
    hdr = "%-3s %-15s %-22s %-10s %-11s %-11s %-11s %s" % (
        "N", "Протокол", "Адрес:порт", "Время, с", "HTTPS", "Лобби", "UDP", "Итог")
    print(hdr, flush=True)
    print("-" * 100, flush=True)
    for i, r in enumerate(results, 1):
        print("%-3d %-15s %-22s %-10s %-11s %-11s %-11s %s" % (
            i, r["proto"], r["addr"], "%.1f" % r["check_time"],
            ("OK %.2f" % r["https_time"]) if r["https_ok"] else "FAIL",
            ("OK %.2f" % r["lobby_time"]) if r["lobby_ok"] else ("FAIL" if r["https_ok"] else "-"),
            ("OK %.2f" % r["udp_time"]) if r["udp_ok"] else ("FAIL" if r["lobby_ok"] else "-"),
            "OK" if r["working"] else "FAIL"), flush=True)

    working = [r for r in results if r["working"]]

    def probe_sum(r):
        return (r["https_time"] or 0) + (r["lobby_time"] or 0) + (r["udp_time"] or 0)

    best = min(working, key=probe_sum) if working else None
    print("", flush=True)
    if best is None:
        print("ИТОГ: ни один способ не прошёл все проверки (HTTPS + лобби + UDP).", flush=True)
        log("status-check: рабочих способов не найдено", "best")
        if prev_desired != "on":
            set_desired("off")
        else:
            update_status(phase="stopped", up=False, step="best-check",
                          message="Проверка способов: рабочих не найдено")
            run_hidden([SCHTASKS, "/Run", "/TN", "ZeroK-WARP-On"], timeout=15)
        return 1

    strategy = best["strategy"]
    sid = strategy["id"]
    save_prefs(sid)
    set_desired("on")
    print("ЛУЧШИЙ СПОСОБ: %s — %s:%s" % (best["proto"], strategy.get("endpoint"), strategy.get("port")), flush=True)
    print("  Время проверки (весь цикл): %.1f с; пробы: HTTPS %.2f с, лобби %.2f с, UDP %.2f с (сумма %.2f с)" % (
        best["check_time"], best["https_time"], best["lobby_time"], best["udp_time"], probe_sum(best)), flush=True)
    print("  HTTPS: OK; лобби: OK; UDP: OK", flush=True)
    print("  Способ сохранён как основной. Включаю туннель...", flush=True)
    log("status-check: ЛУЧШИЙ способ «%s» (%s %s:%s): всего %.1f с; HTTPS %.2f с, лобби %.2f с, UDP %.2f с" % (
        strategy.get("label", sid), best["proto"], strategy.get("endpoint"), strategy.get("port"),
        best["check_time"], best["https_time"], best["lobby_time"], best["udp_time"]), "best")
    update_status(phase="checking", up=False, strategy=sid, strategy_label=strategy.get("label", sid),
                  step="best-start", message="Запуск лучшего способа…")
    rc = run_hidden([SCHTASKS, "/Run", "/TN", "ZeroK-WARP-On"], timeout=15)
    if rc != 0:
        print("Не удалось запустить задание ZeroK-WARP-On (код %s). Выполните установку (пункт 1)." % rc, flush=True)
        return 1
    end = time.time() + 90
    ok_up = False
    while time.time() < end:
        st = read_json(STATUS_FILE, {}) or {}
        if st.get("up") and st.get("phase") == "up":
            ok_up = True
            break
        time.sleep(1.0)
    if ok_up:
        st = read_json(STATUS_FILE, {}) or {}
        print("Туннель включён: %s (%s)." % (st.get("strategy_label") or strategy.get("label", sid), best["addr"]), flush=True)
    else:
        print("Туннель поднимается в фоне; смотрите logs\\zerok.log.", flush=True)
    return 0


def cmd_status():
    st = read_json(STATUS_FILE, {}) or {}
    print(json.dumps(st, ensure_ascii=False, indent=2))
    return 0


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("on", "guard", "off", "status", "best"):
        print("usage: watchdog.py <on|guard|off|status|best>")
        return 2
    cmd = sys.argv[1]
    if cmd == "on":
        return cmd_on()
    if cmd == "guard":
        return cmd_guard()
    if cmd == "off":
        return cmd_off()
    if cmd == "best":
        return cmd_best()
    return cmd_status()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        try:
            log("КРИТИЧЕСКАЯ ОШИБКА сторожа:\n" + traceback.format_exc())
        except Exception:
            pass
        sys.exit(1)
