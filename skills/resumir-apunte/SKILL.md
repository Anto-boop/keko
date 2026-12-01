---
name: resumir-apunte
titulo: Resumir apunte
icono: ✎
descripcion: Pega un texto y Keko lo resume y lo guarda en wiki/.
orden: 3
entrada: texto
contexto: []
guardar: wiki
---
Resume el texto del usuario. Devuelve SOLO este markdown, sin nada antes ni después:

# Título corto y descriptivo

## Resumen
- (3 a 5 viñetas con lo esencial)

## Ideas clave
- (2 a 4 ideas que valga la pena recordar)

## Conceptos
- [[Término]]: definición en una línea (máximo 6 términos importantes, cada uno escrito como [[Término]])

Reglas:
- Usa SOLO lo que dice el texto. No agregues datos, cifras ni definiciones que no estén en él.
- Escribe en español, claro y directo, sin relleno.
- Si el texto es muy corto o confuso, resume lo que haya y dilo en una línea.

## Motor local
Resume el texto. Devuelve SOLO esto, sin nada más:

# Título corto

## Resumen
- (3 viñetas)

## Conceptos
- [[Término]]: definición en una línea (máximo 3 términos)

Usa solo lo que dice el texto. No inventes nada.
