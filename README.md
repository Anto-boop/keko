# Keko

Asistente personal estilo Jarvis que corre en tu propio PC: interfaz web con un orbe animado, chat y voz, memoria en un vault de Obsidian y acciones que piden tu confirmación.

![Orbe de Keko](docs/gift_orbe.gif)

## Qué hace

- **Tres motores intercambiables:** Claude (CLI `claude` con tu suscripción, sin API key), Ollama (local) o una API compatible con OpenAI.
- **Voz 100 % local:** reconocimiento con faster-whisper y voz con Kokoro.
- **Memoria en Markdown:** un vault de Obsidian en `memoria/`.
- **Skills de un clic:** plan de hoy, entregas pendientes y resumir un apunte (`skills/`).
- **Interfaz:** modos voz, chat y celular, con tres temas de color.
- **Seguridad:** solo red local, contraseña con límite de intentos, HTTPS con autoridad certificadora propia y botón de confirmación para las acciones con efecto.

## Requisitos

- Windows 10 u 11 (la voz, el HTTPS y los scripts de control están hechos para Windows).
- Python 3.13 o superior, disponible como `python` (probado con 3.14).
- Al menos un motor:
  - [Claude Code](https://claude.com/claude-code) instalado y con sesión iniciada (`claude`), o
  - [Ollama](https://ollama.com) con `ollama pull llama3.2:3b`, o
  - la clave de una API compatible con OpenAI.
- Para la voz: unos 8 GB de RAM y cerca de 400 MB de descarga.

## Instalación

1. Descarga o clona este repositorio y abre PowerShell dentro de la carpeta.
2. Crea tu configuración y edítala (todo es opcional):

   ```powershell
   Copy-Item .env.example .env
   notepad .env
   ```

3. Voz local y HTTPS (recomendado). Crea `voz\.venv`, instala las dependencias y descarga los modelos:

   ```powershell
   powershell -ExecutionPolicy Bypass -File instalar_voz.ps1 -Whisper base
   ```

   Sin este paso Keko funciona por texto, pero sin voz local y sin HTTPS (el micrófono del celular no funcionará).

4. Primer arranque, con consola:

   ```powershell
   .\iniciar_keko.bat
   ```

   La consola muestra las direcciones y la contraseña. Si Windows pregunta por el firewall, permite solo **redes privadas**.

5. Abre `http://localhost:8765` en el PC.

### Desde el celular

1. Conéctalo al mismo Wi-Fi y abre la dirección `https://...:8765` que muestra la consola.
2. Para quitar el aviso del certificado, descarga `/keko-ca.crt` desde esa dirección e instálalo como autoridad de confianza. Está limitada a localhost, nombres `.local` y redes privadas.

### En segundo plano

| Archivo | Hace |
|---|---|
| `iniciar_keko_oculto.bat` | Arranca sin ventana |
| `detener_keko.bat` | Lo apaga |
| `estado_keko.bat` | Muestra si está corriendo y dónde |
| `autoinicio_activar.bat` / `autoinicio_desactivar.bat` | Inicio automático al iniciar sesión |
| `ver_log_keko.bat` | Registro en vivo |

## Configuración

- `.env`: nombre, contraseña, puerto, dirección, zona horaria y clave de API.
- `keko_config.json`: se crea solo en el primer arranque. Ahí están el modelo de cada motor, la voz, las carpetas de lectura y las reglas de permisos. No se sube a GitHub.
- `CLAUDE.md`: la personalidad de Keko (por defecto, español de Chile).
- `mcp_conectores.example.json`: cópialo como `mcp_conectores.json` para agregar conectores MCP propios.

## Memoria y skills

La carpeta `memoria/` es privada y no se publica. Usa las subcarpetas `inbox/`, `proyectos/`, `diario/` y `wiki/`; ábrela como vault en Obsidian. Las entregas se anotan como casillas en una nota `Universidad`:

```markdown
- [ ] Informe de ejemplo 📅 2030-01-15
```

El formato de las skills está en [skills/README.md](skills/README.md).

## Modo demostración

`http://localhost:8765/?demo` agrega botones para ver los estados del orbe y muestra datos ficticios en las tarjetas (también pide la contraseña).

## Seguridad

Keko está pensado para tu red local. No lo expongas a internet ni abras el puerto en tu router. Revisa las reglas `permitido` y `bloqueado` antes de ampliar lo que puede hacer sin preguntar.

## Créditos

Fuentes [Space Grotesk](https://github.com/floriankarsten/space-grotesk) y [JetBrains Mono](https://github.com/JetBrains/JetBrainsMono), bajo SIL Open Font License.
