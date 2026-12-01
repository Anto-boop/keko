"""Administra el proceso de voz local de Keko (voz_worker.py): lo lanza al primer uso, lo apaga tras un rato sin uso
para liberar RAM, y se niega a cargar modelos si casi no queda memoria. Solo libreria estandar (corre en el Python de Keko).
"""
import ctypes
import json
import os
import struct
import subprocess
import threading
import time
from ctypes import wintypes
from pathlib import Path


# RAM que ocupa cada modelo al cargarse (medido en este PC, en MB)
NECESITA_STT = {"tiny": 200, "base": 450, "small": 650, "medium": 1500}
NECESITA_TTS = {"kokoro-v1.0.onnx": 560, "kokoro-v1.0.fp16.onnx": 380, "kokoro-v1.0.int8.onnx": 360}
KOKORO_RAPIDO, KOKORO_LIVIANO = "kokoro-v1.0.onnx", "kokoro-v1.0.int8.onnx"


class VozError(Exception):
    """La voz local no pudo hacer lo pedido: la interfaz avisa y usa la voz del navegador como plan B."""


def ram_mb() -> tuple:
    """(total, disponible) en MB. 'Disponible' incluye la cache que Windows libera al instante."""
    class MEM(ctypes.Structure):
        _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD), ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong), ("sx", ctypes.c_ulonglong)]
    m = MEM()
    m.dwLength = ctypes.sizeof(MEM)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return int(m.ullTotalPhys / 1048576), int(m.ullAvailPhys / 1048576)


class Voz:
    def __init__(self, cfg: dict, base: Path, log):
        self.cfg, self.base, self.log = cfg, base, log
        self.proc = None
        self.lock = threading.Lock()
        self.ultimo = 0.0
        self.info = {"stt_cargado": False, "tts_cargado": False, "rss_mb": 0}
        self.aviso = ""
        self.kokoro_actual = ""
        threading.Thread(target=self._vigilar, daemon=True).start()

    # ------------------------------------------------------------ disponibilidad
    def _py(self) -> Path:
        return self.base / self.cfg.get("python", "voz/.venv/Scripts/python.exe")

    def disponible(self):
        c = self.cfg
        if not c.get("activa", True):
            return False, "La voz local está desactivada en keko_config.json (voz.activa)."
        if not self._py().exists():
            return False, "La voz local no está instalada: ejecuta instalar_voz.ps1."
        mod = self.base / "voz" / "modelos"
        if not (mod / f"whisper-{c.get('whisper_modelo', 'base')}" / "model.bin").exists():
            return False, f"Falta el modelo Whisper {c.get('whisper_modelo', 'base')}: ejecuta instalar_voz.ps1."
        pedido = c.get("kokoro_modelo", "auto")
        existe = any((mod / "kokoro" / n).exists() for n in ((KOKORO_RAPIDO, KOKORO_LIVIANO) if pedido == "auto" else (pedido,)))
        if not existe or not (mod / "kokoro" / "voices-v1.0.bin").exists():
            return False, "Faltan los archivos de la voz (Kokoro): ejecuta instalar_voz.ps1."
        return True, "lista"

    # ------------------------------------------------------------ proceso
    def _vivo(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _arrancar(self) -> None:
        ok, motivo = self.disponible()
        if not ok:
            raise VozError(motivo)
        entorno = {**os.environ, "PYTHONUTF8": "1", "KEKO_VOZ_CFG": json.dumps(self.cfg), "HF_HUB_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1"}
        logs = self.base / "logs"
        logs.mkdir(exist_ok=True)
        err = open(logs / "voz_worker.log", "ab")
        self.proc = subprocess.Popen([str(self._py()), str(self.base / "voz_worker.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=err, env=entorno, cwd=self.base, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        cab, _ = self._recibir()  # {"evento": "listo"}
        if not cab.get("ok"):
            raise VozError("el proceso de voz no arrancó bien")
        self.log.info("Proceso de voz arrancado (pid %s, %s MB)", cab.get("pid"), cab.get("rss_mb"))

    def _enviar(self, cab: dict, carga: bytes = b"") -> None:
        j = json.dumps(cab, ensure_ascii=False).encode("utf-8")
        self.proc.stdin.write(struct.pack(">I", len(j)) + j + struct.pack(">I", len(carga)) + carga)
        self.proc.stdin.flush()

    def _leer(self, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            t = self.proc.stdout.read(n - len(buf))
            if not t:
                raise EOFError
            buf += t
        return buf

    def _recibir(self):
        try:
            cab = json.loads(self._leer(struct.unpack(">I", self._leer(4))[0]).decode("utf-8"))
            n = struct.unpack(">I", self._leer(4))[0]
            return cab, (self._leer(n) if n else b"")
        except (EOFError, struct.error, OSError, ValueError):
            raise VozError("el proceso de voz se cerró de forma inesperada (mira logs/voz_worker.log)")

    def _preparar(self, op: str, cab: dict) -> dict:
        """Antes de cargar un modelo: comprueba que haya RAM (se niega con un aviso claro si no) y elige la variante de Kokoro."""
        cab = dict(cab or {})
        c = self.cfg
        pide = {"stt": ["stt"], "tts": ["tts"], "precargar": cab.get("modelos", [])}.get(op, [])
        total, libre = ram_mb()
        propio = self.info.get("rss_mb", 0) if self._vivo() else 0   # lo que ya ocupa el proceso de voz se libera al cambiar de modelo
        efectivo = libre + (propio if c.get("un_modelo_a_la_vez", True) else 0)
        rechazo, aviso = int(c.get("ram_margen_rechazo_mb", 100)), int(c.get("ram_margen_aviso_mb", 400))
        for m in pide:
            if self._vivo() and self.info.get(m + "_cargado"):
                continue  # ya está en memoria
            if m == "stt":
                nombre, need = f"Whisper {c.get('whisper_modelo', 'base')}", NECESITA_STT.get(c.get("whisper_modelo", "base"), 600)
            else:
                elegido = c.get("kokoro_modelo", "auto")
                if elegido == "auto":  # rápido si sobra RAM, liviano si no
                    elegido = KOKORO_RAPIDO if efectivo >= NECESITA_TTS[KOKORO_RAPIDO] + aviso else KOKORO_LIVIANO
                    carpeta = self.base / "voz" / "modelos" / "kokoro"
                    if not (carpeta / elegido).exists():  # solo está descargada la otra variante
                        elegido = KOKORO_LIVIANO if elegido == KOKORO_RAPIDO else KOKORO_RAPIDO
                cab["kokoro"] = elegido
                nombre, need = f"la voz de Kokoro ({'rápida' if elegido == KOKORO_RAPIDO else 'liviana'})", NECESITA_TTS.get(elegido, 560)
            if efectivo < need + rechazo:
                msg = (f"No hay memoria para cargar {nombre}: necesita ~{need} MB libres y hay {efectivo} MB (tu PC tiene {total} MB en total). "
                       f"Cierra algún programa pesado (por ejemplo el navegador) y reintenta.")
                self.log.warning("RAM insuficiente: %s", msg)
                raise VozError(msg)
            if efectivo < need + aviso:
                self.aviso = f"Queda poca RAM libre ({efectivo} MB): cargué {nombre} ({need} MB), pero tu PC puede ir lento mientras la voz está en uso."
        return cab

    def llamar(self, op: str, cab: dict = None, carga: bytes = b"", timeout: int = 120):
        """Envía una operación al proceso de voz. Devuelve (datos, binario)."""
        with self.lock:
            self.ultimo = time.time()
            cab = self._preparar(op, cab)
            if not self._vivo():
                self._arrancar()
            temporizador = threading.Timer(timeout, self._matar)  # si se cuelga, lo cortamos
            temporizador.start()
            try:
                self._enviar({"op": op, **(cab or {})}, carga)
                datos, bin_ = self._recibir()
            except (OSError, ValueError) as e:
                raise VozError(f"fallo hablando con el proceso de voz ({e})")
            finally:
                temporizador.cancel()
            self.ultimo = time.time()
            self.info = {k: datos.get(k, self.info.get(k)) for k in ("stt_cargado", "tts_cargado", "rss_mb")}
            self.kokoro_actual = datos.get("kokoro") or (self.kokoro_actual if self.info.get("tts_cargado") else "")
            self._evaluar_ram()
            if not datos.get("ok"):
                raise VozError(datos.get("error", "error desconocido"))
            return datos, bin_

    def _evaluar_ram(self) -> None:
        total, libre = ram_mb()
        mb = self.info.get("rss_mb", 0) or 0
        aviso = self.aviso if self.aviso.startswith("Queda poca RAM libre (") else ""
        if mb > int(self.cfg.get("aviso_worker_mb", 1600)):
            aviso = f"La voz local está usando {mb} MB de RAM (tu PC tiene {total} MB). Si notas lentitud, usa el modelo Whisper «base»."
        elif libre < 500:
            aviso = f"Queda muy poca RAM libre ({libre} MB). Cierra programas pesados o descarga la voz local."
        if aviso and aviso != self.aviso:
            self.log.warning("RAM: %s", aviso)
        self.aviso = aviso

    # ------------------------------------------------------------ ciclo de vida
    def _matar(self) -> None:
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            try:
                p.kill()
            except OSError:
                pass

    def liberar(self) -> None:
        """Apaga el proceso de voz y devuelve toda su memoria."""
        with self.lock:
            if self._vivo():
                try:
                    self._enviar({"op": "salir"})
                    self.proc.wait(timeout=5)
                except Exception:
                    pass
                self._matar()
                self.log.info("Proceso de voz apagado; memoria liberada")
            self.proc = None
            self.info = {"stt_cargado": False, "tts_cargado": False, "rss_mb": 0}
            self.aviso = ""

    def _vigilar(self) -> None:
        while True:
            time.sleep(15)
            espera = int(self.cfg.get("descargar_tras_s", 180))
            if self._vivo() and time.time() - self.ultimo > espera and not self.lock.locked():
                self.log.info("Voz sin uso hace %d s: la apago para liberar RAM", espera)
                self.liberar()

    def estado(self) -> dict:
        ok, detalle = self.disponible()
        total, libre = ram_mb()
        c = self.cfg
        return {"disponible": ok, "detalle": detalle, "stt": f"faster-whisper {c.get('whisper_modelo', 'base')} (int8, CPU)",
                "tts": f"Kokoro {c.get('voz', 'ef_dora')} ({self.kokoro_actual or c.get('kokoro_modelo', 'auto')})", "activo": self._vivo(), "stt_cargado": bool(self.info.get("stt_cargado")) and self._vivo(),
                "tts_cargado": bool(self.info.get("tts_cargado")) and self._vivo(), "worker_mb": self.info.get("rss_mb", 0) if self._vivo() else 0,
                "ram_total_mb": total, "ram_libre_mb": libre, "aviso": self.aviso, "descargar_tras_s": int(c.get("descargar_tras_s", 180))}
