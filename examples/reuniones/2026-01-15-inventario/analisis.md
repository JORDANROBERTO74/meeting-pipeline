# Análisis — 2026-01-15 (ejemplo)

> **Organiza, no prioriza.** Qué temas aparecieron, qué se dijo de cada uno, qué quedó abierto.

> **Marcas de procedencia:**
> `[CITA 00:hh:mm]` = está literalmente en el audio · `[INFERENCIA]` = lo deduce el analista.

| Campo | Valor |
|---|---|
| Duración | 00:00:52 |
| Transcripción | `transcripcion.md` · 12 segmentos · cobertura 91 % |

---

## Temas detectados

| # | Tema | Tramo |
|---|---|---|
| 1 | Flujo de inventario | [00:00:04 – 00:00:26] |
| 2 | Alertas de peso por grupo | [00:00:27 – 00:00:35] |
| 3 | Cierre y pendientes | [00:00:36 – 00:00:50] |

---

## 1. Flujo de inventario

### Qué se dijo

| # | Cita literal | Ref |
|---|---|---|
| 1.1 | "El objetivo de hoy es definir el flujo de inventario" | [CITA 00:00:04] |
| 1.2 | "Tenemos dos grupos de animales, uno de 100 y otro de 250" | [CITA 00:00:08] |
| 1.3 | "Cada tropa tiene que poder configurarse por rancho" | [CITA 00:00:13] |
| 1.4 | "El inventario se hace dos veces al año, antes del invierno y antes del verano" | [CITA 00:00:17] |
| 1.5 | "En cada inventario pesamos a todos los animales y reclasificamos" | [CITA 00:00:22] |

### Agrupación

El inventario es un evento **estacional y manual**: dos veces al año, con pesaje y
reclasificación de todos los animales [CITA 00:00:17] [CITA 00:00:22].
Las tropas son configurables por rancho [CITA 00:00:13].

---

## 2. Alertas de peso por grupo

### Qué se dijo

| # | Cita literal | Ref |
|---|---|---|
| 2.1 | "Yo propongo que el sistema calcule la ganancia diaria de peso" | [CITA 00:00:27] |
| 2.2 | "De acuerdo, y que avise cuando un grupo tenga más de 30 kilos de diferencia" | [CITA 00:00:31] |

### Agrupación

Dos requerimientos: **cálculo de ganancia diaria de peso** y **alerta por dispersión**
del grupo. El umbral de 30 kg se enuncia como ejemplo, no como regla cerrada `[INFERENCIA]`.

---

## 3. Cierre y pendientes

### Qué se dijo

| # | Cita literal | Ref |
|---|---|---|
| 3.1 | "queda abierto si el peso se toma por muestreo o completo" | [CITA 00:00:36] |
| 3.2 | "Nos falta definir quién entrega los datos de prueba" | [CITA 00:00:43] |

### Agrupación

Dos pendientes explícitos, ninguno con dueño asignado.

---

## Vocabulario local detectado

| Término | Ref | Qué probablemente es | Confirmar |
|---|---|---|---|
| tropa | [CITA 00:00:13] | Grupo de animales que se maneja junto | No |
| reclasificar | [CITA 00:00:22] | Cambiar de categoría según peso y edad | No |

---

## Fuera de alcance / pospuesto

| Tema | Ref |
|---|---|
| Método de pesaje (muestreo vs. completo) | [CITA 00:00:36] |

---

## Quedó abierto

| # | Duda | Qué falta definir | Ref |
|---|---|---|---|
| 1 | ¿El peso se toma por muestreo o completo? | Decisión de alcance | [CITA 00:00:36] |
| 2 | ¿Quién entrega los datos de prueba? | Responsable y fecha | [CITA 00:00:43] |

**Las 2 filas están registradas en `_pendientes-ejemplo.md` como P-01 y P-02.**
