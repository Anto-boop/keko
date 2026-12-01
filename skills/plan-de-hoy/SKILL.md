---
name: plan-de-hoy
titulo: Plan de hoy
icono: ☀
descripcion: Tu agenda y los 3 focos del día, guardado como nota diaria.
orden: 1
entrada: ninguna
contexto: [fecha, entregas, tareas, diario_hoy]
agenda: true
guardar: diario
---
Arma el plan de hoy del usuario. Devuelve SOLO este markdown, sin nada antes ni después:

## Agenda
(Los eventos de hoy, uno por línea: `- 10:00–11:20 Nombre del evento`. Si no hay ninguno, `- Sin eventos hoy`.)

## Top 3 del día
1. ...
2. ...
3. ...

## Si sobra tiempo
- ...

Reglas:
- El Top 3 son tres cosas concretas y accionables, en este orden de prioridad: entregas vencidas o que vencen pronto, luego eventos fijos que requieren preparación, luego tareas abiertas.
- Cada punto va en una sola línea. Si corresponde a un ramo o proyecto, enlázalo con [[Nombre]].
- Usa SOLO lo que aparece en el contexto o en el calendario. No inventes eventos, entregas ni horarios.
- Si faltan datos (por ejemplo, no hay entregas anotadas), dilo en una línea dentro de "Si sobra tiempo".
- Si en la nota diaria de hoy ya hay un plan, tenlo en cuenta y actualízalo.

## Motor local
Devuelve SOLO esto, sin nada más:

## Top 3 del día
1. ...
2. ...
3. ...

Elige las 3 cosas más urgentes del contexto (las entregas primero). Una línea cada una, enlazando el ramo con [[Nombre]] si lo hay. No inventes nada que no esté en el contexto. Si no hay nada anotado, escribe en la primera línea que no hay nada anotado y propón anotar las entregas en [[Universidad]].
