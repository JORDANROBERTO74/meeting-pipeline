# Contribuir

Gracias por mirar. Este proyecto es chico y las reglas también.

## Antes de abrir un PR

```bash
pip install -r requirements.txt
python -m compileall -q _tools examples
python -m unittest discover -s tests -v

# las verificaciones, sobre el ejemplo incluido
python _tools/verify_pipeline.py examples/reuniones/2026-01-15-inventario \
    --raw examples/raw-ejemplo.json

# las pruebas negativas: estas herramientas tienen que FALLAR cuando corresponde
python _tools/check_loops.py <un raw con una racha repetida>   # debe salir 1
python _tools/verify_coverage.py <un raw con un hueco grande>  # debe salir 1
```

Si tocás la lógica de verificación, **agregá el caso negativo correspondiente**. Una verificación
que no falla cuando debe fallar es peor que no tenerla: da una falsa sensación de control.

## Reglas del proyecto

1. **Nada de rutas absolutas en el código**, ni del tipo `C:\...` ni `/home/...`. Todo se resuelve
   con `pipeline_config.py`.
2. **Nada de nombres de clientes, proyectos o personas reales.** Ni en código, ni en docs, ni en
   ejemplos. Los términos confidenciales existen, pero se declaran por workspace en
   `pipeline.config.local.json`.
3. **La transcripción no interpreta.** No agregues corrección de nombres, completado de frases ni
   agrupación al flujo de transcripción.
4. **Las citas se copian, no se inventan.** Todo `[CITA HH:MM:SS]` tiene que existir en
   `transcripcion.md`; `verify_meeting.py` lo comprueba.
5. **`--raw` no se vuelve opcional.** Es la diferencia entre "verifiqué" y "dije que verifiqué".
6. **Tests offline, sin red ni credenciales reales.** El proveedor Groq se prueba con un
   transporte falso y reloj inyectable; nunca se suben audios desde la suite.
7. **El repo no conoce a quién sirve.** El default de `transcription_provider` es `local`; el
   proveedor, modelo y rutas de un workspace se configuran fuera de los archivos versionados.
   Nunca agregues una API key, un `.env` ni un config local de un cliente al repo.

## Estilo

- Python 3.9+, solo biblioteca estándar más las dependencias declaradas.
- `from __future__` no hace falta; evitá sintaxis que rompa 3.9.
- Mensajes de error en español, accionables: decir **qué hacer**, no solo qué falló.
- Los scripts nuevos deben funcionar en Linux, macOS y Windows.

## Cómo probar un cambio de modelo o de parámetros

No cambies el modelo por corazonada. Procesá el mismo audio con el modelo viejo y el nuevo y
compará con `verify_coverage.py` y `check_loops.py`: si la cobertura baja o aparecen bucles,
el cambio no es una mejora aunque sea más rápido.
