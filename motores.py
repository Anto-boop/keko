"""Motores alternativos de Keko: Ollama (local) y API compatible con OpenAI (capa gratuita).

Aplican las MISMAS reglas de seguridad que el motor Claude, pero con herramientas propias:
lectura directa, acciones con efecto solo tras confirmación, archivos sensibles bloqueados.
"""
import fnmatch
import json
import os
import re
import secrets
import socket
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path, PurePosixPath


class MotorError(Exception):
    """Fallo del motor: se le muestra al usuario como aviso, nunca rompe el servidor."""


# ----------------------------------------------------------------------------- HTTP

def _post(url: str, cuerpo: dict, headers=None, timeout=300, sin_proxy=False) -> dict:
    req = urllib.request.Request(url, json.dumps(cuerpo).encode("utf-8"),
                                 {"Content-Type": "application/json", **(headers or {})})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if sin_proxy else urllib.request.build_opener()
    try:
        with opener.open(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detalle = e.read().decode("utf-8", "replace")[:300]
        if e.code in (401, 403):
            raise MotorError("la clave de la API es inválida o no tiene permiso")
        if e.code == 429:
            raise MotorError("llegaste al límite de la capa gratuita; espera un rato o cambia de motor")
        raise MotorError(f"HTTP {e.code}: {detalle}")
    except (urllib.error.URLError, ConnectionError) as e:
        raise MotorError(f"no pude conectar ({getattr(e, 'reason', e)})")
    except (TimeoutError, socket.timeout):
        raise MotorError("tardó demasiado en responder")
    except json.JSONDecodeError:
        raise MotorError("respuesta ilegible del servidor")


def _get(url: str, timeout=2.0) -> dict:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))

# ----------------------------------------------------------------------------- estado de motores

def clave_api(cfg: dict) -> str:
    a = cfg.get("api", {})
    return (a.get("api_key") or os.environ.get(a.get("variable_entorno", "KEKO_API_KEY"), "")).strip()


def estado_ollama(cfg: dict):
    o = cfg["ollama"]
    try:
        modelos = [m["name"] for m in _get(o["url"].rstrip("/") + "/api/tags").get("models", [])]
    except Exception:
        return "caido", "Ollama no responde. Ábrelo (ícono de la llama) o ejecuta `ollama serve`."
    if o["modelo"] not in modelos:
        return "caido", f"Falta el modelo: ejecuta `ollama pull {o['modelo']}`."
    return "ok", f"{o['modelo']} listo"


def estado_api(cfg: dict):
    a = cfg["api"]
    if not clave_api(cfg):
        return "sin_configurar", "Falta la clave: ponla en keko_config.json → api.api_key."
    return "ok", f"{a['modelo']} en {a['proveedor']}"

# ----------------------------------------------------------------------------- herramientas

ESQUEMA = [
    ("leer_archivo", "Lee un archivo de texto del PC del usuario (solo lectura).", {"ruta": "Ruta del archivo"}, ["ruta"]),
    ("listar_carpeta", "Lista el contenido de una carpeta del PC del usuario (solo lectura).", {"ruta": "Ruta de la carpeta"}, ["ruta"]),
    ("buscar_archivos", "Busca archivos por nombre (ej: 'cv' o '*.pdf') en las carpetas del usuario (solo lectura).",
     {"patron": "Parte del nombre o patrón", "carpeta": "Carpeta donde buscar (opcional)"}, ["patron"]),
    ("guardar_recuerdo", "Guarda un recuerdo corto sobre el usuario (va a inbox/Recuerdos del vault).", {"texto": "El recuerdo, una línea"}, ["texto"]),
    ("guardar_nota", "Crea o reemplaza una nota markdown del vault. Usa [[enlaces]] a otras notas.",
     {"titulo": "Título corto (es el nombre de la nota)", "contenido": "Contenido en markdown", "carpeta": "inbox, proyectos, diario o wiki (por defecto inbox)"},
     ["titulo", "contenido"]),
    ("anadir_a_nota", "Agrega texto al final de una nota del vault (la crea si no existe). Título 'hoy' = la nota diaria de hoy.",
     {"titulo": "Título de la nota, o 'hoy'", "texto": "Texto a agregar", "carpeta": "Carpeta si hay que crearla (por defecto inbox)"}, ["titulo", "texto"]),
    ("leer_nota", "Lee una nota del vault por su título (ej: 'Perfil', 'Universidad', 'hoy').", {"titulo": "Título de la nota"}, ["titulo"]),
    ("escribir_archivo", "Crea o sobrescribe un archivo. Requiere confirmación del usuario.", {"ruta": "Ruta del archivo", "contenido": "Texto"}, ["ruta", "contenido"]),
    ("ejecutar_comando", "Ejecuta un comando de PowerShell. Requiere confirmación del usuario.", {"comando": "El comando"}, ["comando"]),
]

POLITICA_POR_DEFECTO = {
    "leer_archivo": "auto", "listar_carpeta": "auto", "buscar_archivos": "auto",
    "guardar_recuerdo": "auto", "guardar_nota": "auto", "anadir_a_nota": "auto", "leer_nota": "auto",
    "escribir_archivo": "confirmar", "ejecutar_comando": "confirmar",
}

CARPETAS_VAULT = ("inbox", "proyectos", "diario", "wiki")
ALIAS_HOY = ("hoy", "diario", "mi diario", "nota de hoy", "nota diaria", "diario de hoy")
NOMBRES_PROTEGIDOS = {"keko_config.json", "claude.md", "keko.py", "motores.py", "habilidades.py", "mcp_conectores.json", "iniciar_keko.bat",
                      "entorno.py", "voz_worker.py", "voz_cliente.py", "voz_descargar.py", "certs_local.py", "instalar_voz.ps1", "keko_ctl.ps1"}
DIRS_PROTEGIDOS_ESCRITURA = {"web", "skills", "logs", "voz", "certs"}  # el código y las skills solo los edita el usuario
PARTES_SENSIBLES = {".ssh", ".aws", ".claude", ".gnupg", "certs"}  # certs/ guarda la clave privada de la autoridad local


def esquema_openai() -> list:
    return [{"type": "function", "function": {
        "name": n, "description": d,
        "parameters": {"type": "object", "properties": {k: {"type": "string", "description": v} for k, v in props.items()}, "required": req}}}
        for n, d, props, req in ESQUEMA]


class Herramientas:
    def __init__(self, cfg: dict, base: Path, ejecutar_comando):
        self.cfg, self.base, self._cmd = cfg, base.resolve(), ejecutar_comando
        self.memoria = self.base / "memoria"

    def politica(self, nombre: str) -> str:
        return self.cfg.get("herramientas_locales", {}).get(nombre, POLITICA_POR_DEFECTO.get(nombre, "confirmar"))

    def resumen(self, nombre: str, args: dict) -> str:
        if nombre == "ejecutar_comando":
            return f"Ejecutar comando: {args.get('comando', '')}"
        if nombre == "escribir_archivo":
            return f"Crear/sobrescribir archivo: {args.get('ruta', '')}"
        return f"Usar la herramienta {nombre}: {json.dumps(args, ensure_ascii=False)[:300]}"

    # --- rutas
    def _raices(self):
        return [self.base] + [Path(d).resolve() for d in self.cfg.get("carpetas_lectura", []) if Path(d).exists()]

    def _patrones(self, prefijos):
        out = []
        for regla in self.cfg.get("bloqueado", []):
            m = re.fullmatch(r"(\w+)\((.*)\)", regla)
            if m and m.group(1) in prefijos:
                out.append(m.group(2))
        return out

    def _resolver(self, ruta: str, escritura=False) -> Path:
        if not ruta or not str(ruta).strip():
            raise MotorError("falta la ruta")
        p = Path(os.path.expandvars(str(ruta))).expanduser()
        p = (p if p.is_absolute() else self.base / p).resolve()
        bajo = [x.lower() for x in p.parts]
        if (p.name.lower() in NOMBRES_PROTEGIDOS and p.parent == self.base) or any(x in PARTES_SENSIBLES for x in bajo) \
                or p.name.lower().startswith(".env") or p.suffix.lower() in (".pem", ".key") or p.name.lower().startswith("id_rsa"):
            raise MotorError("ese archivo está protegido")
        if escritura and p.is_relative_to(self.base) and p.relative_to(self.base).parts[:1] and \
                p.relative_to(self.base).parts[0].lower() in DIRS_PROTEGIDOS_ESCRITURA:
            raise MotorError("ese archivo está protegido")
        for pat in self._patrones({"Read"} if not escritura else {"Edit", "Write"}):
            try:
                if p.full_match(pat) or (p.is_relative_to(self.base) and PurePosixPath(p.relative_to(self.base).as_posix()).full_match(pat)):
                    raise MotorError("ese archivo está bloqueado por tu configuración")
            except ValueError:
                pass
        if not any(p.is_relative_to(r) for r in self._raices()):
            raise MotorError("esa ruta está fuera de las carpetas permitidas (keko_config.json → carpetas_lectura)")
        return p

    # --- ejecución
    def ejecutar(self, nombre: str, a: dict) -> str:
        try:
            f = getattr(self, "_t_" + nombre, None)
            if not f or nombre not in {e[0] for e in ESQUEMA}:
                return f"Error: la herramienta {nombre!r} no existe."
            return f(**{k: str(v) for k, v in (a or {}).items()})
        except MotorError as e:
            return f"Error: {e}"
        except TypeError:
            return "Error: argumentos inválidos para esa herramienta."
        except OSError as e:
            return f"Error del sistema: {e.strerror or e}"

    def _t_leer_archivo(self, ruta):
        p = self._resolver(ruta)
        if not p.is_file():
            raise MotorError("no es un archivo")
        datos = p.read_bytes()[:200_000]
        if b"\0" in datos[:4000]:
            raise MotorError("es un archivo binario, no puedo leerlo como texto")
        t = datos.decode("utf-8-sig", "replace")
        return t[:12000] + ("\n[...recortado]" if len(t) > 12000 else "")

    def _t_listar_carpeta(self, ruta):
        p = self._resolver(ruta)
        if not p.is_dir():
            raise MotorError("no es una carpeta")
        items = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
        return "\n".join(x.name + ("/" if x.is_dir() else "") for x in items[:120]) or "(vacía)"

    def _t_buscar_archivos(self, patron, carpeta=""):
        pat = patron if any(c in patron for c in "*?[") else f"*{patron}*"
        raices = [self._resolver(carpeta)] if carpeta.strip() else [Path(d).resolve() for d in self.cfg.get("carpetas_lectura", []) if Path(d).exists()]
        res, fin = [], time.time() + 8
        for r in raices:
            for raiz, dirs, archivos in os.walk(r):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in ("node_modules", "appdata")]
                for n in archivos:
                    if fnmatch.fnmatch(n.lower(), pat.lower()):
                        try:
                            self._resolver(os.path.join(raiz, n))
                            res.append(os.path.join(raiz, n))
                        except MotorError:
                            pass
                if len(res) >= 40 or time.time() > fin:
                    break
        return "\n".join(res) or "No encontré archivos con ese nombre."

    # --- vault de Obsidian (memoria/)
    @staticmethod
    def _nombre_nota(titulo: str) -> str:
        n = re.sub(r'[\\/:*?"<>|#^\[\]]', " ", titulo)
        n = re.sub(r"\.md$", "", " ".join(n.split()), flags=re.I).strip(" .")
        return n[:80] or "Nota"

    def _carpeta_vault(self, carpeta: str) -> str:
        c = (carpeta or "inbox").strip().strip("/\\").lower()
        return c if c in CARPETAS_VAULT else "inbox"

    def _ruta_diaria(self) -> Path:
        return self.memoria / "diario" / f"{datetime.now():%Y-%m-%d}.md"

    def _buscar_nota(self, titulo: str):
        t = (titulo or "").strip()
        if t.lower() in ALIAS_HOY:
            p = self._ruta_diaria()
            return p if p.exists() else None
        n = self._nombre_nota(t).lower()
        for p in sorted(self.memoria.rglob("*.md")):
            if p.stem.lower() == n and not any(x.startswith(".") for x in p.relative_to(self.memoria).parts):
                return p
        return None

    def _t_guardar_recuerdo(self, texto):
        texto = " ".join(texto.split())[:400]
        if not texto:
            raise MotorError("recuerdo vacío")
        p = self.memoria / "inbox" / "Recuerdos.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        if not p.exists():
            p.write_text("---\ntipo: recuerdos\ntags: [inbox]\n---\n# Recuerdos\n\n", encoding="utf-8")
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"- {datetime.now():%Y-%m-%d}: {texto}\n")
        return "Recuerdo guardado en [[Recuerdos]]."

    def _t_guardar_nota(self, titulo, contenido, carpeta="inbox"):
        if titulo.strip().lower() in ALIAS_HOY:  # "guardar nota 'hoy'" = agregar a la nota diaria, nunca crear una llamada hoy
            return self._t_anadir_a_nota("hoy", contenido)
        nombre, car = self._nombre_nota(titulo), self._carpeta_vault(carpeta)
        if self._buscar_nota(nombre):  # un modelo chico podría pisar una nota valiosa: las existentes no se reemplazan
            raise MotorError(f"ya existe una nota llamada «{nombre}»; usa anadir_a_nota para agregarle contenido")
        destino = self.memoria / car / f"{nombre}.md"
        destino.parent.mkdir(parents=True, exist_ok=True)
        if not contenido.lstrip().startswith("#"):
            contenido = f"# {nombre}\n\n{contenido}"
        destino.write_text(contenido.rstrip() + "\n", encoding="utf-8")
        return f"Nota guardada: [[{nombre}]] (en {car}/)."

    def _t_anadir_a_nota(self, titulo, texto, carpeta="inbox"):
        existente = self._buscar_nota(titulo)
        if existente:
            p = existente
        elif titulo.strip().lower() in ALIAS_HOY:
            p = self._ruta_diaria()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f"---\nfecha: {datetime.now():%Y-%m-%d}\ntags: [diario]\n---\n# {datetime.now():%Y-%m-%d}\n\n## Notas\n\n", encoding="utf-8")
        else:
            p = self.memoria / self._carpeta_vault(carpeta) / f"{self._nombre_nota(titulo)}.md"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f"# {self._nombre_nota(titulo)}\n\n", encoding="utf-8")
        with open(p, "a", encoding="utf-8") as f:
            f.write(texto.strip() + "\n")
        return f"Agregado a [[{p.stem}]]."

    def _t_leer_nota(self, titulo):
        p = self._buscar_nota(titulo)
        if not p:
            raise MotorError(f"no existe una nota llamada {titulo!r}")
        t = p.read_text(encoding="utf-8-sig", errors="replace")
        return t[:12000] + ("\n[...recortado]" if len(t) > 12000 else "")

    def _t_escribir_archivo(self, ruta, contenido):
        p = self._resolver(ruta, escritura=True)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(contenido, encoding="utf-8")
        return f"Archivo escrito: {p}"

    def _t_ejecutar_comando(self, comando):
        return self._cmd("PowerShell", comando)

# ----------------------------------------------------------------------------- llamadas a los modelos

def _a_ollama(hist: list) -> list:
    out = []
    for m in hist:
        if m["role"] == "assistant" and m.get("tool_calls"):
            out.append({"role": "assistant", "content": m["content"],
                        "tool_calls": [{"function": {"name": c["name"], "arguments": c["args"]}} for c in m["tool_calls"]]})
        elif m["role"] == "tool":
            out.append({"role": "tool", "content": m["content"], "tool_name": m.get("name", "")})
        else:
            out.append({"role": m["role"], "content": m["content"]})
    return out


def _a_openai(hist: list) -> list:
    out = []
    for m in hist:
        if m["role"] == "assistant" and m.get("tool_calls"):
            out.append({"role": "assistant", "content": m["content"] or None,
                        "tool_calls": [{"id": c["id"], "type": "function",
                                        "function": {"name": c["name"], "arguments": json.dumps(c["args"], ensure_ascii=False)}}
                                       for c in m["tool_calls"]]})
        elif m["role"] == "tool":
            out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": m["content"]})
        else:
            out.append({"role": m["role"], "content": m["content"]})
    return out


def _llamar(motor: str, cfg: dict, sistema: str, ejemplos: list, hist: list, con_herramientas=True) -> dict:
    tools = esquema_openai() if con_herramientas else None
    if motor == "ollama":
        o = cfg["ollama"]
        cuerpo = {"model": o["modelo"], "stream": False, "options": {"temperature": 0.7, "num_ctx": o.get("num_ctx", 4096)},
                  "messages": [{"role": "system", "content": sistema}] + ejemplos + _a_ollama(hist)}
        if tools:
            cuerpo["tools"] = tools
        try:
            r = _post(o["url"].rstrip("/") + "/api/chat", cuerpo, timeout=cfg.get("timeout_segundos", 240) + 120, sin_proxy=True)
        except MotorError as e:
            if tools and "does not support tools" in str(e):
                return _llamar(motor, cfg, sistema, ejemplos, hist, con_herramientas=False)
            if "HTTP 404" in str(e):
                raise MotorError(f"Ollama no tiene el modelo {o['modelo']} (ejecuta `ollama pull {o['modelo']}`)")
            raise
        return r.get("message") or {}
    a = cfg["api"]
    clave = clave_api(cfg)
    if not clave:
        raise MotorError("falta la clave de la API (keko_config.json → api.api_key)")
    cuerpo = {"model": a["modelo"], "temperature": 0.7,
              "messages": [{"role": "system", "content": sistema}] + ejemplos + _a_openai(hist)}
    if tools:
        cuerpo["tools"] = tools
    r = _post(a["base_url"].rstrip("/") + "/chat/completions", cuerpo, {"Authorization": f"Bearer {clave}"},
              timeout=cfg.get("timeout_segundos", 240))
    try:
        return r["choices"][0]["message"]
    except (KeyError, IndexError):
        raise MotorError("la API devolvió una respuesta inesperada")

# ----------------------------------------------------------------------------- conversación

def _reparar(hist: list) -> list:
    """Todo tool_call debe tener su resultado, o los proveedores rechazan la conversación."""
    con_resultado = {m.get("tool_call_id") for m in hist if m["role"] == "tool"}
    out = []
    for m in hist:
        out.append(m)
        if m["role"] == "assistant":
            for c in m.get("tool_calls", []):
                if c["id"] not in con_resultado:
                    out.append({"role": "tool", "tool_call_id": c["id"], "name": c["name"],
                                "content": "El usuario no respondió a la confirmación; la acción no se ejecutó."})
    return out


def _recortar(hist: list, maximo=24) -> list:
    hist = hist[-maximo:]
    while hist and hist[0]["role"] != "user":
        hist = hist[1:]
    return hist


PIDE_RECORDAR = re.compile(r"\b(recuerda|recuérdame|recordar|acuérdate|anota|apunta|guarda|guárdame|no olvides|no te olvides|toma nota|"
                           r"agrega|agrégale|añade|añádele|agregar|añadir|escribe en|pon en)\b", re.I)
PIDE_HERRAMIENTAS = re.compile(
    r"\b(archivo|carpeta|documento|pdf|escritorio|descargas|busca|buscar|lee|leer|abre|abrir|crea|crear|escribe|escribir|ejecuta|ejecutar|comando|"
    r"lista|listar|borra|borrar|mueve|mover|instala|instalar|renombra|copia|recuerda|recuérdame|anota|apunta|guarda|no olvides|nota|notas|diario|agrega|añade|agregar|añadir)\b", re.I)


def _ultimo_mensaje_usuario(hist: list) -> str:
    for m in reversed(hist):
        if m["role"] == "user":
            return re.sub(r"^\[Ahora:[^\]]*\]\s*", "", m["content"])
    return ""


def necesita_herramientas(motor: str, cfg: dict, mensaje: str) -> bool:
    """Un modelo local chico usa herramientas sin que se le pidan; solo se las damos cuando el mensaje las sugiere."""
    if motor == "ollama" and cfg.get("ollama", {}).get("herramientas", "auto") == "auto":
        return bool(PIDE_HERRAMIENTAS.search(re.sub(r"^\[Ahora:[^\]]*\]\s*", "", mensaje)))
    return True


# Frases que la personalidad de Keko prohíbe (CLAUDE.md). Un modelo chico a veces las suelta igual: las quitamos por código.
GENERICAS = re.compile(
    r"[¿¡]?\s*(en qué (te )?(puedo|podría) ayudar(te)?|necesitas algo más|quieres (hacer|que haga) algo más|hay algo más en lo que (te )?pueda ayudarte|"
    r"puedo ayudarte en algo más|algo más en lo que (te )?pueda ayudar|te puedo ayudar en algo más)[^.?!¿]*[?.!]?|"
    r"espero (haber|que esto te haya) (ayudado|servido)[^.?!]*[.!]?", re.I)


def limpiar_respuesta(t: str) -> str:
    # Copian la marca de hora que va al inicio de cada mensaje: la quitamos.
    t = re.sub(r"^\s*(\[Ahora:[^\]]*\]\s*)+", "", t)
    t = GENERICAS.sub("", t)
    return re.sub(r"\s{2,}", " ", t).strip()


def _bucle(motor, cfg, sistema, ejemplos, hist, herr, max_it=5, con_tools=True) -> dict:
    for it in range(max_it):
        msg = _llamar(motor, cfg, sistema, ejemplos, hist, con_herramientas=(con_tools or it > 0))
        if not con_tools and it == 0:
            msg = {"content": msg.get("content", "")}  # sin herramientas: ignoramos cualquier llamada suelta
        llamadas = []
        for c in msg.get("tool_calls") or []:
            f = c.get("function", {})
            args = f.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            llamadas.append({"id": c.get("id") or "call_" + secrets.token_hex(4), "name": f.get("name", ""), "args": args if isinstance(args, dict) else {}})
        entrada = {"role": "assistant", "content": limpiar_respuesta(msg.get("content") or "")}
        if llamadas:
            entrada["tool_calls"] = llamadas
        hist.append(entrada)
        if not llamadas:
            return {"texto": entrada["content"]}
        pendiente = None
        for c in llamadas:
            if pendiente is not None:
                resultado = "No ejecutada: hay otra acción esperando confirmación. Pídela de nuevo después."
            elif herr.politica(c["name"]) == "confirmar":
                pendiente = c
                continue
            elif herr.politica(c["name"]) == "bloquear":
                resultado = "Esta herramienta está deshabilitada por el usuario."
            elif c["name"] in ("guardar_recuerdo", "guardar_nota", "anadir_a_nota") and not PIDE_RECORDAR.search(_ultimo_mensaje_usuario(hist)):
                resultado = "No guardado: el usuario no pidió recordar ni anotar nada. Solo guarda cuando te lo pida."
            else:
                resultado = herr.ejecutar(c["name"], c["args"])
            hist.append({"role": "tool", "tool_call_id": c["id"], "name": c["name"],
                         "content": resultado + "\n(Ahora responde al usuario en 1 o 2 frases, con tu tono, usando este resultado.)"})
        if pendiente:
            return {"texto": entrada["content"], "pendiente": pendiente}
    return {"texto": "Me enredé con las herramientas. Intenta pedírmelo de otra forma."}


def agregar_turno(hist_path: Path, usuario: str, asistente: str) -> None:
    """Deja en el historial del motor un intercambio resuelto por código (para que la charla siga coherente)."""
    hist = _reparar(_leer(hist_path))
    hist += [{"role": "user", "content": usuario}, {"role": "assistant", "content": asistente}]
    _guardar(hist_path, _recortar(hist))


def generar(motor: str, cfg: dict, sistema: str, mensaje: str) -> str:
    """Una sola respuesta, sin herramientas ni historial (para las skills en Ollama / API)."""
    msg = _llamar(motor, cfg, sistema, [], [{"role": "user", "content": mensaje}], con_herramientas=False)
    return (msg.get("content") or "").strip()


def turno(motor, cfg, sistema, ejemplos, hist_path: Path, herr, mensaje: str, sistema_sin_tools: str = "") -> dict:
    hist = _reparar(_leer(hist_path))
    antes = list(hist)
    hist.append({"role": "user", "content": mensaje})
    con = necesita_herramientas(motor, cfg, mensaje)
    try:
        r = _bucle(motor, cfg, sistema if con else (sistema_sin_tools or sistema), ejemplos, hist, herr, con_tools=con)
    except MotorError:
        _guardar(hist_path, antes)  # no dejamos a medias la conversación
        raise
    _guardar(hist_path, _recortar(hist))
    return r


def resolver(motor, cfg, sistema, ejemplos, hist_path: Path, herr, llamada: dict, aprobado: bool) -> dict:
    hist = _reparar_menos(_leer(hist_path), llamada["id"])
    antes = list(hist)
    if not aprobado:  # respuesta fija: no hace falta (ni conviene) preguntarle al modelo
        hist.append({"role": "tool", "tool_call_id": llamada["id"], "name": llamada["name"], "content": "El usuario rechazó esta acción."})
        hist.append({"role": "assistant", "content": "Ok, no lo hago."})
        _guardar(hist_path, _recortar(hist))
        return {"texto": "Ok, no lo hago."}
    resultado = herr.ejecutar(llamada["name"], llamada["args"])
    hist.append({"role": "tool", "tool_call_id": llamada["id"], "name": llamada["name"], "content": resultado})
    try:
        r = _bucle(motor, cfg, sistema, ejemplos, hist, herr)
    except MotorError:
        _guardar(hist_path, antes)
        raise
    if not r.get("texto") and not r.get("pendiente"):  # el modelo no dijo nada útil: informamos nosotros
        if resultado.startswith("Error"):
            r["texto"] = f"No salió bien: {resultado[7:].strip()}"
        elif llamada["name"] == "ejecutar_comando":
            r["texto"] = "Listo, ya ejecuté el comando.\n" + resultado[:500]
        else:
            r["texto"] = "Listo, ya quedó hecho."
        hist[-1]["content"] = r["texto"]  # el último mensaje es el del asistente, que venía vacío
    _guardar(hist_path, _recortar(hist))
    return r


def _reparar_menos(hist: list, id_pendiente: str) -> list:
    """Como _reparar, pero sin tocar la llamada que se está resolviendo ahora."""
    con_resultado = {m.get("tool_call_id") for m in hist if m["role"] == "tool"} | {id_pendiente}
    out = []
    for m in hist:
        out.append(m)
        if m["role"] == "assistant":
            for c in m.get("tool_calls", []):
                if c["id"] not in con_resultado:
                    out.append({"role": "tool", "tool_call_id": c["id"], "name": c["name"], "content": "No ejecutada."})
    return out


def _leer(p: Path) -> list:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return []


def _guardar(p: Path, hist: list) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(hist, ensure_ascii=False, indent=1), encoding="utf-8")
