"""
BHAM – Componenti esterni: verifica, riparazione e installazione.

Un solo elenco per riga di comando (`--setup`), API e interfaccia. Gli installer
arrivano dal sito ufficiale e partono solo se la firma digitale è valida e del
produttore atteso. Solo libreria standard: lo usa anche il launcher, prima che
esista il .venv.

Npcap gratuito non ammette l'installazione silenziosa (esclusiva della versione
OEM) né la redistribuzione: BHAM lo scarica, lo avvia già configurato e controlla
l'esito, ma le finestre dell'installer le conferma l'operatore.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

from core import system_requirements as sysreq
from core.logger import logger

log = logger.getChild("companions")

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_MAX_INSTALLER_BYTES = 300 * 1024 * 1024
NPCAP_PUBLISHERS = ("Nmap Software LLC", "Insecure.Com LLC")
ROOT_DIR = Path(__file__).resolve().parent.parent


class InstallError(RuntimeError):
    """Installazione non riuscita; il messaggio è per l'operatore."""


@dataclass(frozen=True)
class Status:
    ok: Optional[bool]          # None = non verificabile
    detail: str
    version: str = ""
    update: str = ""            # versione più recente, se nota


@dataclass(frozen=True)
class Component:
    id: str
    name: str
    purpose: str
    required: bool
    action: str                 # testo del pulsante
    interactive: bool           # servono conferme oltre alla richiesta di Windows
    check: Callable[[], Status]
    install: Callable[[], None]
    applies: Callable[[], bool] = sysreq.is_windows


# ── Windows ───────────────────────────────────────────────────────────────────

def _powershell(script: str, *args: str, timeout: float = 60) -> str:
    """Gli argomenti passano dall'ambiente: nessun testo finisce nello script."""
    # Il PSModulePath di PowerShell 7 impedisce alla 5.1 di caricare i suoi moduli.
    # Su Windows os.environ ha i nomi in maiuscolo.
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    env.update({f"BHAM_ARG{i}": a for i, a in enumerate(args)})
    exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    res = subprocess.run(
        [str(exe), "-NoProfile", "-NonInteractive", "-Command",
         "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + script],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, creationflags=_NO_WINDOW, env=env)
    if res.returncode != 0:
        raise InstallError((res.stderr or res.stdout).strip()[:300] or "PowerShell non ha risposto.")
    return res.stdout.strip()


def signer_of(path: Path) -> str:
    """Organizzazione che ha firmato il file; stringa vuota se la firma non è valida."""
    out = _powershell(
        "$s=Get-AuthenticodeSignature -LiteralPath $env:BHAM_ARG0;"
        "if($s.Status -eq 'Valid'){$s.SignerCertificate.Subject}", str(path))
    match = re.search(r'(?:^|,\s*)O=("[^"]+"|[^,]+)', out)
    return match.group(1).strip('" ') if match else ""


def run_elevated(exe: str, params: str = "") -> int:
    """Avvia con la richiesta di Windows (UAC), attende e restituisce il codice d'uscita."""
    import ctypes
    from ctypes import wintypes

    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR), ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY), ("dwHotKey", wintypes.DWORD),
            ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE),
        ]

    info = ShellExecuteInfo(cbSize=ctypes.sizeof(ShellExecuteInfo), fMask=0x40, lpVerb="runas",
                            lpFile=exe, lpParameters=params, nShow=1)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        code = ctypes.get_last_error()
        raise InstallError("Autorizzazione di Windows negata: nulla è stato installato." if code == 1223
                           else f"Windows non ha avviato il programma (errore {code}).")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    exit_code = wintypes.DWORD()
    try:
        kernel32.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
        kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(exit_code))
    finally:
        kernel32.CloseHandle(info.hProcess)
    return exit_code.value


def installed_version(display_name: str) -> str:
    """Versione dichiarata in «App installate» di Windows."""
    if not sysreq.is_windows():
        return ""
    import winreg
    for base in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                 r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root:
                for i in range(winreg.QueryInfoKey(root)[0]):
                    try:
                        with winreg.OpenKey(root, winreg.EnumKey(root, i)) as key:
                            if str(winreg.QueryValueEx(key, "DisplayName")[0]).startswith(display_name):
                                return str(winreg.QueryValueEx(key, "DisplayVersion")[0])
                    except OSError:
                        continue
        except OSError:
            continue
    return ""


# ── Download ──────────────────────────────────────────────────────────────────

def _open(url: str, host: str, timeout: float = 30):
    """Solo HTTPS e solo sul dominio ufficiale, anche dopo i reindirizzamenti."""
    response = urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": "BHAM-Setup"}), timeout=timeout)
    final = urlsplit(response.geturl())
    name = final.hostname or ""
    if final.scheme != "https" or not (name == host or name.endswith("." + host)):
        response.close()
        raise InstallError(f"Il download è stato dirottato su {final.netloc}: annullato.")
    return response


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version))


def _find_latest(page: str, host: str, pattern: str) -> tuple[str, str]:
    """(indirizzo, versione) dell'installer più recente citato nella pagina ufficiale."""
    with _open(page, host) as response:
        html = response.read(2_000_000).decode("utf-8", "replace")
    found = [(m.group(0), m.group("v")) for m in re.finditer(pattern, html)]
    if not found:
        raise InstallError(f"Installer non trovato su {page}.")
    return max(found, key=lambda f: _version_key(f[1]))


def latest_npcap() -> tuple[str, str]:
    path, version = _find_latest("https://npcap.com/", "npcap.com", r"dist/npcap-(?P<v>\d+(?:\.\d+)+)\.exe")
    return f"https://npcap.com/{path}", version


def latest_wireshark() -> tuple[str, str]:
    _, version = _find_latest("https://www.wireshark.org/download.html", "wireshark.org",
                              r"Wireshark-(?P<v>\d+(?:\.\d+)+)-x64\.exe")
    return f"https://www.wireshark.org/download/win64/Wireshark-{version}-x64.exe", version


def install_signed(url: str, host: str, publishers: tuple[str, ...], params: str) -> int:
    """Scarica in una cartella nuova, controlla la firma, esegue, cancella."""
    folder = Path(tempfile.mkdtemp(prefix="bham_setup_"))
    try:
        target = folder / Path(urlsplit(url).path).name
        with _open(url, host, timeout=60) as response, open(target, "wb") as out:
            total = 0
            while chunk := response.read(1 << 20):
                total += len(chunk)
                if total > _MAX_INSTALLER_BYTES:
                    raise InstallError("File più grande del previsto: download annullato.")
                out.write(chunk)
        signer = signer_of(target)
        if signer not in publishers:
            raise InstallError(f"Firma digitale non valida ({signer or 'assente'}): file eliminato, non eseguito.")
        log.info("%s firmato da %s: avvio", target.name, signer)
        return run_elevated(str(target), params)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


# ── Componenti ────────────────────────────────────────────────────────────────

def _check_npcap() -> Status:
    if not sysreq.check_npcap_installed():
        return Status(False, "Non installato: niente ascolto ARP né verifica dei MAC in conflitto.")
    from core.priv_check import windows_npcap_admin_only
    detail = "Installato."
    if windows_npcap_admin_only():
        detail = "Installato in modalità riservata: per l'ascolto ARP avviare BHAM come Amministratore."
    return Status(True, detail, installed_version("Npcap"))


def _install_npcap() -> None:
    url, _ = latest_npcap()
    code = install_signed(url, "npcap.com", NPCAP_PUBLISHERS,
                          "/winpcap_mode=yes /admin_only=no /loopback_support=no")
    if code == 3010:
        raise InstallError("Npcap installato: riavviare Windows per completare.")
    if code != 0:
        raise InstallError("Installazione di Npcap annullata." if code == 1 else f"Npcap: errore {code}.")


def _check_wireshark() -> Status:
    if not sysreq.check_tshark_installed():
        return Status(False, "Non installato: serve solo ad analizzare le catture.")
    return Status(True, "Installato.", installed_version("Wireshark"))


def _install_wireshark() -> None:
    url, _ = latest_wireshark()
    code = install_signed(url, "wireshark.org", ("Wireshark Foundation",), "/S")
    if code != 0:
        raise InstallError(f"Wireshark: errore {code}.")


def _listen_port() -> int:
    try:
        return int(os.environ.get("BHAM_PORT") or 8765)
    except ValueError:
        return 8765


def _check_firewall() -> Status:
    present = sysreq.check_windows_firewall_rule()
    return Status(present, {True: "Accesso da tablet e telefoni consentito.",
                            False: "Tablet e telefoni sulla LAN potrebbero essere bloccati."}.get(
                                present, "Stato del firewall non leggibile."))


def _install_firewall() -> None:
    netsh = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/netsh.exe")
    # Solo rete locale, e non sulle reti pubbliche.
    code = run_elevated(netsh, f'advfirewall firewall add rule name="{sysreq.WINDOWS_FIREWALL_RULE_NAME}" dir=in '
                               f"action=allow protocol=TCP localport={_listen_port()} "
                               "profile=private,domain remoteip=localsubnet")
    if code != 0:
        raise InstallError(f"Regola del firewall non creata (errore {code}).")


#: Convertitori USB-RS485 diffusi: FTDI, WCH CH340, Silicon Labs, Prolific.
_USB_SERIAL = "VID_(0403|1A86|10C4|067B)"


def _check_usb_serial() -> Status:
    try:
        out = _powershell(
            "Get-CimInstance Win32_PnPEntity | Where-Object {$_.PNPDeviceID -match $env:BHAM_ARG0} | "
            "ForEach-Object {\"$($_.ConfigManagerErrorCode)|$($_.Name)\"}", _USB_SERIAL, timeout=20)
    except (InstallError, OSError, subprocess.SubprocessError):
        return Status(None, "Elenco dei dispositivi non leggibile.")
    devices = [line.split("|", 1) for line in out.splitlines() if "|" in line]
    if not devices:
        return Status(True, "Nessun convertitore USB-RS485 collegato.")
    broken = [name or "dispositivo sconosciuto" for code, name in devices if code != "0"]
    if broken:
        return Status(False, f"Senza driver funzionante: {', '.join(broken)}.")
    return Status(True, f"Driver attivo: {', '.join(dict.fromkeys(name for _, name in devices))}.")


def _install_usb_serial() -> None:
    pnputil = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/pnputil.exe")
    code = run_elevated(pnputil, "/scan-devices")
    if code not in (0, 3010):
        raise InstallError(f"Ricerca dei driver non riuscita (errore {code}).")
    if _check_usb_serial().ok is False:
        raise InstallError("Windows non ha trovato il driver da solo: aprire Windows Update, «Aggiornamenti "
                           "facoltativi», oppure scaricarlo dal produttore del convertitore.")


def _missing_packages() -> list[str]:
    from importlib import metadata
    missing = []
    for raw in (ROOT_DIR / "requirements.txt").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([A-Za-z0-9_.\-]+)(?:\[[^\]]*\])?\s*(?:==\s*([^\s;]+))?", raw.split("#", 1)[0].strip())
        if not match:
            continue
        try:
            have = metadata.version(match.group(1))
        except metadata.PackageNotFoundError:
            have = None
        if have is None or (match.group(2) and have != match.group(2)):
            missing.append(match.group(1))
    return missing


def _check_packages() -> Status:
    missing = _missing_packages()
    return Status(not missing, f"Mancanti o di versione diversa: {', '.join(missing)}." if missing
                  else "Tutte alla versione prevista.")


def _install_packages() -> None:
    res = subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(ROOT_DIR / "requirements.txt")],
                         capture_output=True, text=True, errors="replace", creationflags=_NO_WINDOW)
    if res.returncode != 0:
        raise InstallError("Librerie non installate: " + (res.stderr or res.stdout).strip()[-300:])


def _runs_in_venv() -> bool:
    return not getattr(sys, "frozen", False) and sysreq.is_in_venv()


COMPONENTS: dict[str, Component] = {c.id: c for c in (
    Component("python", "Librerie di BHAM", "Protocolli e verbali", True, "Ripara", False,
              _check_packages, _install_packages, _runs_in_venv),
    Component("npcap", "Npcap", "Ascolto ARP e verifica dei MAC in conflitto", True, "Installa", True,
              _check_npcap, _install_npcap),
    Component("firewall", "Regola del firewall", "Accesso da tablet e telefoni", True, "Aggiungi", False,
              _check_firewall, _install_firewall),
    Component("usb-serial", "Driver USB-RS485", "Convertitori seriali", True, "Cerca driver", False,
              _check_usb_serial, _install_usb_serial),
    Component("wireshark", "Wireshark", "Analisi delle catture (facoltativo)", False, "Installa", False,
              _check_wireshark, _install_wireshark),
)}

_LATEST: dict[str, Callable[[], tuple[str, str]]] = {"npcap": latest_npcap, "wireshark": latest_wireshark}


# ── Esecuzione ────────────────────────────────────────────────────────────────

_run_lock = threading.Lock()
_jobs_lock = threading.Lock()
_jobs: dict[str, dict[str, str]] = {}


def overview(check_updates: bool = False) -> list[dict[str, Any]]:
    """Stato di ogni componente adatto a questo PC."""
    rows = []
    for c in COMPONENTS.values():
        if not c.applies():
            continue
        try:
            status = c.check()
        except Exception as exc:
            status = Status(None, f"Verifica non riuscita: {exc}")
        update = ""
        if check_updates and status.ok and status.version and c.id in _LATEST:
            try:
                latest = _LATEST[c.id]()[1]
                update = latest if _version_key(latest) > _version_key(status.version) else ""
            except (InstallError, OSError) as exc:
                log.info("Aggiornamenti di %s non verificabili: %s", c.name, exc)
                status = replace(status, detail=f"{status.detail} Aggiornamenti non verificabili.")
        with _jobs_lock:
            job = dict(_jobs.get(c.id, {"state": "idle", "message": ""}))
        rows.append({"id": c.id, "name": c.name, "purpose": c.purpose, "required": c.required,
                     "action": c.action, "interactive": c.interactive, "ok": status.ok,
                     "detail": status.detail, "version": status.version, "update": update, "job": job})
    return rows


def install(component_id: str) -> str:
    """Installa o ripara, poi ricontrolla: riesce solo se il componente risulta a posto."""
    component = COMPONENTS[component_id]
    # Due installer insieme si ostacolano (Windows Installer, pip).
    with _run_lock:
        component.install()
        status = component.check()
        if status.ok is False:
            raise InstallError(f"{component.name}: al termine risulta ancora mancante. {status.detail}")
    from core import priv_check
    priv_check.forget_report()
    message = f"{component.name}: a posto."
    if component_id == "python" or (component_id == "npcap" and "scapy.arch" in sys.modules):
        message += " Riavviare BHAM per usarlo."
    log.info(message)
    return message


def start_install(component_id: str) -> bool:
    """Installa in background. False se è già in corso."""
    with _jobs_lock:
        if _jobs.get(component_id, {}).get("state") == "running":
            return False
        _jobs[component_id] = {"state": "running", "message": "In corso: rispondere alle finestre su questo PC."}

    def _work() -> None:
        try:
            result = {"state": "done", "message": install(component_id)}
        except Exception as exc:
            log.error("%s: %s", component_id, exc)
            result = {"state": "error", "message": str(exc)}
        with _jobs_lock:
            _jobs[component_id] = result

    threading.Thread(target=_work, name=f"setup-{component_id}", daemon=True).start()
    return True


def run_setup(ask: Callable[[str], bool], optional: bool = True, skip: tuple[str, ...] = ()) -> int:
    """Procedura da riga di comando. 0 se alla fine non manca nulla di necessario."""
    failed = 0
    for row in overview():
        if row["id"] in skip:
            continue
        mark = {True: "OK", False: "MANCA", None: "?"}[row["ok"]]
        print(f"  [{mark:^5}] {row['name']} {row['version']} – {row['detail']}")
        if row["ok"] is not False or not (row["required"] or optional):
            continue
        note = " (seguire le finestre dell'installer)" if row["interactive"] else ""
        if not ask(f"          {row['action']} {row['name']}{note}? [S/n]: "):
            failed += row["required"]
            continue
        try:
            print("          " + install(row["id"]))
        except Exception as exc:
            print(f"          [ERRORE] {exc}")
            failed += row["required"]
    return 1 if failed else 0
