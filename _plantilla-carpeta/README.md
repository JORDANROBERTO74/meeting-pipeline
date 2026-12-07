# Reunión — YYYY-MM-DD · <tema>

| Campo | Valor |
|---|---|
| Fecha | YYYY-MM-DD · hora `[CONFIRMAR]` |
| Tipo | Requerimientos / seguimiento / revisión / otro |
| Duración | `[CONFIRMAR]` |
| Asistentes | `[CONFIRMAR]` |
| Canal | `[CONFIRMAR]` |

## Estado del pipeline

| Etapa | Artefacto | Estado |
|---|---|---|
| 1. Prevuelo | — | ⬜ |
| 2. Transcripción | `transcripcion.md` | ⬜ |
| 3. Análisis | `analisis.md` | ⬜ |
| 4. Resumen | `resumen.md` | ⬜ |
| 4½. Entregable | `entregable-YYYY-MM-DD.docx` | ⬜ **opcional, deriva de resumen.md** |
| 5. Pendientes | `../_pendientes.md` | ⬜ |
| 6. Decisión de tickets | externo | ⬜ **a cargo del fundador** |

## Archivos

| Archivo | Qué es |
|---|---|
| `grabacion-YYYY-MM-DD.<ext>` | La evidencia. No se edita. Su SHA-256 queda acá. |
| `transcripcion.md` | Lo que se dijo. Inmutable, no interpreta. |
| `analisis.md` | Lo que se entendió. Organiza, no prioriza. |
| `resumen.md` | Lo que importa. Ejecutivo, con timestamps. |
| `entregable-YYYY-MM-DD.docx` | Opcional. **Generado** desde `resumen.md`, nunca editado a mano. |

## Verificación

```powershell
python _tools\verify_pipeline.py <esta carpeta> --raw _work\raw-YYYY-MM-DD-final.json
```

## Notas de esta reunión

- Cobertura: `[%]` · hueco máximo `[s]` · bucles detectados `[n]`
- Resultado de la verificación: `[OK / FALLA]`
