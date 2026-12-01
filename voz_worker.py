"""Proceso de voz de Keko: reconocimiento (faster-whisper) y voz (Kokoro), 100% locales.

Corre con el Python de voz/.venv. Keko lo lanza cuando hace falta y habla con el por stdin/stdout
(tuberias): NO abre ningun puerto de red y NADA de lo que oye o dice sale de este PC.
Cada modelo se carga la primera vez que se usa. Keko apaga este proceso cuando lleva rato sin uso.

Protocolo (en ambos sentidos): [4 bytes big-endian: largo del JSON][JSON utf-8][4 bytes: largo de la carga][carga]
"""
import ctypes
import io
import json
import os
import struct
import sys
import time
import wave
from ctypes import wintypes
from pathlib import Path

# stdout queda reservado para el protocolo; cualquier otra cosa que se escriba (librerias, barras de progreso) va a stderr.
_SALIDA = os.fdopen(os.dup(1), "wb", buffering=0)
os.dup2(2, 1)
sys.stdout = sys.stderr
_ENTRADA = sys.stdin.buffer

RAIZ = Path(__file__).resolve().parent
MODELOS = RAIZ / "voz" / "modelos"
CFG = json.loads(os.environ.get("KEKO_VOZ_CFG", "{}"))
ESTADO = {"stt": None, "tts": None, "stt_nombre": "", "tts_nombre": ""}

ALUCINACIONES = ("amara.org", "subtítulos", "subtitulos", "gracias por ver", "suscríbete", "suscribete", "thanks for watching",
                 "sous-titres", "www.", ".com")


def rss_mb() -> int:
    """Memoria que este proceso usa ahora (working set), en MB."""
    class PMC(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
    k32, ps = ctypes.windll.kernel32, ctypes.windll.psapi
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    ps.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    ps.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
    return int(pmc.WorkingSetSize / 1048576)


def leer_exacto(n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        trozo = _ENTRADA.read(n - len(buf))
        if not trozo:
            raise EOFError
        buf += trozo
    return buf


def recibir():
    cab = json.loads(leer_exacto(struct.unpack(">I", leer_exacto(4))[0]).decode("utf-8"))
    n = struct.unpack(">I", leer_exacto(4))[0]
    return cab, (leer_exacto(n) if n else b"")


def enviar(cab: dict, carga: bytes = b"") -> None:
    j = json.dumps(cab, ensure_ascii=False).encode("utf-8")
    _SALIDA.write(struct.pack(">I", len(j)) + j + struct.pack(">I", len(carga)) + carga)


# ------------------------------------------------------------------ modelos (se cargan al primer uso)

def cargar_stt():
    nombre = CFG.get("whisper_modelo", "base")
    if ESTADO["stt"] is None or ESTADO["stt_nombre"] != nombre:
        ESTADO["stt"] = None
        if CFG.get("un_modelo_a_la_vez", True):
            descargar(["tts"])  # con poca RAM, solo un modelo a la vez
        from faster_whisper import WhisperModel
        ruta = MODELOS / f"whisper-{nombre}"
        if not (ruta / "model.bin").exists():
            raise RuntimeError(f"Falta el modelo Whisper {nombre}: ejecuta instalar_voz.ps1")
        ESTADO["stt"] = WhisperModel(str(ruta), device="cpu", compute_type="int8", cpu_threads=int(CFG.get("whisper_hilos", 4)), num_workers=1)
        ESTADO["stt_nombre"] = nombre
    return ESTADO["stt"]


def cargar_tts(pedido=None):
    fijo = CFG.get("kokoro_modelo") if CFG.get("kokoro_modelo") not in (None, "auto") else "kokoro-v1.0.onnx"
    nombre = pedido or (ESTADO["tts_nombre"] if ESTADO["tts"] is not None else None) or fijo
    if ESTADO["tts"] is None or ESTADO["tts_nombre"] != nombre:
        ESTADO["tts"] = None
        if CFG.get("un_modelo_a_la_vez", True):
            descargar(["stt"])
        import onnxruntime as ort
        from kokoro_onnx import Kokoro
        modelo, voces = MODELOS / "kokoro" / nombre, MODELOS / "kokoro" / "voices-v1.0.bin"
        if not modelo.exists() or not voces.exists():
            raise RuntimeError("Faltan los archivos de Kokoro: ejecuta instalar_voz.ps1")
        so = ort.SessionOptions()
        so.intra_op_num_threads = int(CFG.get("kokoro_hilos", 4))
        so.inter_op_num_threads = 1
        sesion = ort.InferenceSession(str(modelo), sess_options=so, providers=["CPUExecutionProvider"])
        ESTADO["tts"] = Kokoro.from_session(sesion, str(voces))
        ESTADO["tts_nombre"] = nombre
    return ESTADO["tts"]


def descargar(modelos) -> None:
    import gc
    for m in modelos:
        if m in ("stt", "tts"):
            ESTADO[m] = None
    gc.collect()


# ------------------------------------------------------------------ operaciones

def op_stt(cab: dict, carga: bytes):
    import numpy as np
    t0 = time.time()
    audio = np.frombuffer(carga, dtype="<i2").astype(np.float32) / 32768.0
    duracion = len(audio) / 16000.0
    if duracion < 0.3:
        return {"ok": True, "texto": "", "duracion_s": round(duracion, 2), "ms": 0, "motivo": "audio demasiado corto"}
    modelo = cargar_stt()
    t_carga = time.time() - t0
    segmentos, info = modelo.transcribe(
        audio, language=cab.get("idioma") or CFG.get("idioma", "es"), beam_size=int(CFG.get("whisper_beam", 1)), vad_filter=True,
        initial_prompt=CFG.get("whisper_prompt") or None,
        vad_parameters={"min_silence_duration_ms": 400}, condition_on_previous_text=False, without_timestamps=True,
        temperature=0.0, no_speech_threshold=0.6)
    partes = [s.text.strip() for s in segmentos if getattr(s, "no_speech_prob", 0) < 0.7]
    texto = " ".join(p for p in partes if p).strip()
    if any(a in texto.lower() for a in ALUCINACIONES) and len(texto) < 80:
        texto = ""  # Whisper a veces "oye" creditos de subtitulos en el silencio
    return {"ok": True, "texto": texto, "duracion_s": round(duracion, 2), "ms": int((time.time() - t0) * 1000),
            "ms_carga": int(t_carga * 1000), "modelo": ESTADO["stt_nombre"]}


def op_tts(cab: dict):
    import numpy as np
    t0 = time.time()
    texto = (cab.get("texto") or "").strip()
    if not texto:
        return {"ok": False, "error": "texto vacio"}, b""
    modelo = cargar_tts(cab.get("kokoro"))
    t_carga = time.time() - t0
    muestras, sr = modelo.create(texto, voice=cab.get("voz") or CFG.get("voz", "ef_dora"),
                                 speed=float(cab.get("velocidad") or CFG.get("velocidad", 1.0)), lang=CFG.get("lang_kokoro", "es"))
    pcm = (np.clip(muestras, -1.0, 1.0) * 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(sr))
        w.writeframes(pcm)
    seg = len(muestras) / float(sr)
    return {"ok": True, "duracion_s": round(seg, 2), "ms": int((time.time() - t0) * 1000), "ms_carga": int(t_carga * 1000),
            "rtf": round((time.time() - t0 - t_carga) / max(seg, 0.01), 2)}, buf.getvalue()


def main() -> None:
    enviar({"ok": True, "evento": "listo", "pid": os.getpid(), "rss_mb": rss_mb()})
    while True:
        try:
            cab, carga = recibir()
        except EOFError:
            return
        op, datos, bin_ = cab.get("op"), {}, b""
        try:
            if op == "salir":
                enviar({"ok": True})
                return
            elif op == "estado":
                datos = {"ok": True}
            elif op == "precargar":
                if "stt" in cab.get("modelos", []):
                    cargar_stt()
                if "tts" in cab.get("modelos", []):
                    cargar_tts(cab.get("kokoro"))
                datos = {"ok": True}
            elif op == "liberar":
                descargar(cab.get("modelos", ["stt", "tts"]))
                datos = {"ok": True}
            elif op == "stt":
                datos = op_stt(cab, carga)
            elif op == "tts":
                datos, bin_ = op_tts(cab)
            else:
                datos = {"ok": False, "error": f"operacion desconocida: {op}"}
        except Exception as e:  # un fallo de un modelo nunca debe matar al proceso
            import traceback
            traceback.print_exc()
            datos = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:300]}"}
        datos.update({"stt_cargado": ESTADO["stt"] is not None, "tts_cargado": ESTADO["tts"] is not None, "rss_mb": rss_mb(),
                      "kokoro": ESTADO["tts_nombre"] if ESTADO["tts"] is not None else ""})
        enviar(datos, bin_)


if __name__ == "__main__":
    main()
