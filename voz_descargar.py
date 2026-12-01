"""Descarga los modelos de voz de Keko (una sola vez). Se ejecuta con el Python del entorno voz/.venv.

  python voz_descargar.py --whisper base small --kokoro int8

Todo queda en voz/modelos/. Nada de esto envia tu audio a ningun lado: solo BAJA archivos.
"""
import argparse
import json
import sys
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
MODELOS = RAIZ / "voz" / "modelos"
RELEASE = "https://api.github.com/repos/thewh1teagle/kokoro-onnx/releases/tags/model-files-v1.0"
KOKORO = {"int8": "kokoro-v1.0.int8.onnx", "fp16": "kokoro-v1.0.fp16.onnx", "fp32": "kokoro-v1.0.onnx"}


def mb(n: int) -> str:
    return f"{n / 1e6:,.0f} MB"


def bajar_url(url: str, destino: Path, esperado: int) -> None:
    if destino.exists() and destino.stat().st_size == esperado:
        print(f"  ya estaba: {destino.name} ({mb(esperado)})")
        return
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_name(destino.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "keko-voz"})
    hecho = 0
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        while True:
            bloque = r.read(1 << 20)
            if not bloque:
                break
            f.write(bloque)
            hecho += len(bloque)
            print(f"\r  {destino.name}: {mb(hecho)} / {mb(esperado)} ({hecho * 100 // max(esperado, 1)}%)", end="", flush=True)
    print()
    if tmp.stat().st_size != esperado:
        tmp.unlink(missing_ok=True)
        raise SystemExit(f"Descarga incompleta de {destino.name}: reintenta.")
    tmp.replace(destino)


def whisper(nombre: str) -> None:
    from huggingface_hub import snapshot_download
    print(f"== Whisper {nombre} (Systran/faster-whisper-{nombre})")
    snapshot_download(repo_id=f"Systran/faster-whisper-{nombre}", local_dir=str(MODELOS / f"whisper-{nombre}"))
    print(f"  listo: {MODELOS / f'whisper-{nombre}'}")


def kokoro(variante: str) -> None:
    print(f"== Kokoro {variante} + voces (GitHub thewh1teagle/kokoro-onnx)")
    rel = json.load(urllib.request.urlopen(urllib.request.Request(RELEASE, headers={"User-Agent": "keko-voz"}), timeout=30))
    activos = {a["name"]: a for a in rel["assets"]}
    for nombre in (KOKORO[variante], "voices-v1.0.bin"):
        a = activos[nombre]
        bajar_url(a["browser_download_url"], MODELOS / "kokoro" / nombre, a["size"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--whisper", nargs="*", default=[], choices=["tiny", "base", "small", "medium"])
    ap.add_argument("--kokoro", nargs="*", default=[], choices=list(KOKORO))
    a = ap.parse_args()
    for w in a.whisper:
        whisper(w)
    for k in a.kokoro:
        kokoro(k)
    print("\nDescargas terminadas.")
