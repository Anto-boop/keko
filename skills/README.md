# Skills de Keko

Cada carpeta de `skills/` con un `SKILL.md` es una skill: aparece como un botón en la interfaz. **Solo tú editas esta carpeta**: Keko no puede modificarla (está bloqueada en `keko_config.json`).

## Formato

```
---
name: mi-skill            (igual al nombre de la carpeta: minúsculas, números y guiones)
titulo: Mi skill          (texto del botón)
icono: ✦                  (un símbolo corto)
descripcion: Qué hace.    (se ve al pasar el mouse)
orden: 4                  (posición del botón)
entrada: ninguna          (ninguna | texto: la interfaz te pide pegar un texto)
contexto: [fecha, entregas, tareas, diario_hoy, perfil]
agenda: false             (true: con el motor Claude también consulta tu Google Calendar)
guardar: ninguno          (diario | wiki | ninguno)
---
Aquí van las instrucciones para el modelo, en español.

## Motor local
(Opcional) Una versión más simple de las instrucciones para Ollama, que es un modelo chico.
```

## Qué trae cada opción
- **contexto**: lo que Keko lee de tus notas y le entrega al modelo junto con las instrucciones. `entregas` y `tareas` salen de las casillas `- [ ]` del vault.
- **guardar: diario** guarda el resultado en `memoria/diario/AAAA-MM-DD.md` (sin pisar lo que tú escribas ahí). **guardar: wiki** crea una nota en `memoria/wiki/` y la anota en [[Apuntes]]. **ninguno** solo responde en el chat.
- **lista: entregas** (opcional): la lista de entregas la arma el código, ordenada por fecha, y el modelo solo agrega un comentario corto.

## Seguridad
Las skills solo leen tus notas y escriben dentro de `memoria/`, igual que la memoria normal de Keko. Si una skill llegara a pedir una acción con efecto (enviar un correo, borrar algo, ejecutar un comando), aparece el botón **Permitir / Rechazar** como siempre.

Con el motor Claude una skill puede usar tus conectores de solo lectura (calendario, correo, Drive). Con Ollama y la API usa solo tus notas.
