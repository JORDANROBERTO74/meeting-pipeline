# Resumen ejecutivo — 2026-01-15 (ejemplo)

> **Toda afirmación lleva `[CITA 00:hh:mm]` o va marcada `[INFERENCIA]`.**
> Detalle completo en `analisis.md`; el audio en texto, en `transcripcion.md`.
> Este documento es la fuente del `entregable-*.docx`: editá acá, no el .docx.

| Campo | Valor |
|---|---|
| Duración | 00:00:52 |
| Temas | Flujo de inventario · Alertas de peso |
| Naturaleza | Requerimientos — definición de un módulo |

---

## En una línea

Se definió que el **inventario es un evento estacional manual** —dos veces al año, con pesaje y
reclasificación de todos los animales— [CITA 00:00:17] [CITA 00:00:22] y que el sistema debe
**calcular la ganancia diaria de peso** y **alertar cuando un grupo se disperse más de 30 kg**
[CITA 00:00:27] [CITA 00:00:31].

---

## Tema 1 · Flujo de inventario

**El problema.** El inventario se hace a mano y no queda un registro que permita comparar
periodos [INFERENCIA].

**Lo que hay que construir.**

| Pieza | Qué dice la reunión |
|---|---|
| Tropas configurables | "Cada tropa tiene que poder configurarse por rancho" [CITA 00:00:13] |
| Inventario estacional | "dos veces al año, antes del invierno y antes del verano" [CITA 00:00:17] |
| Pesaje y reclasificación | "pesamos a todos los animales y reclasificamos" [CITA 00:00:22] |

---

## Tema 2 · Alertas de peso

| Pieza | Qué dice la reunión |
|---|---|
| Ganancia diaria de peso | "el sistema calcule la ganancia diaria de peso" [CITA 00:00:27] |
| Alerta de dispersión | "avise cuando un grupo tenga más de 30 kilos de diferencia" [CITA 00:00:31] |

---

## Transversal

**1. Los umbrales se enuncian como ejemplo, no como regla.**
El valor de 30 kg aparece en una frase de ejemplo `[INFERENCIA]`.

---

## Quedó abierto

| ID | Pendiente | Por qué importa |
|---|---|---|
| **P-01** | ¿El peso se toma por muestreo o completo? | Define si hace falta pesar animal por animal [CITA 00:00:36] |
| **P-02** | ¿Quién entrega los datos de prueba? | Sin datos no se puede validar [CITA 00:00:43] |

---

## Próximo paso

| Qué | Quién | Cuándo |
|---|---|---|
| Resolver P-01 | Fundador | Próxima sesión |
| Entregar datos de prueba | `[QUIÉN]` | — |
| Continuar la reunión | Equipo | "el próximo jueves" [CITA 00:00:47] |
