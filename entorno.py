"""Lee el archivo .env (si existe) y deja sus valores como variables de entorno. Solo librería estándar.

Una variable que ya exista en el sistema tiene prioridad sobre la del archivo.
"""
import os
from pathlib import Path

SECRETAS = ("KEKO_PASSWORD", "KEKO_API_KEY")  # nunca se heredan a los comandos ni a la CLI


def cargar(base: Path) -> None:
    f = base / ".env"
    if not f.exists():
        return
    for linea in f.read_text(encoding="utf-8-sig").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, _, valor = linea.partition("=")
        valor = valor.strip().strip("'\"")
        if valor:
            os.environ.setdefault(clave.strip(), valor)


def limpio(*quitar) -> dict:
    """Entorno para procesos hijos, sin los secretos de Keko."""
    fuera = set(SECRETAS) | set(quitar)
    return {k: v for k, v in os.environ.items() if k not in fuera}
