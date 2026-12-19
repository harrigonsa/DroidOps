# Migraciones de la base de datos

- `../schema.sql` es la **versión 1** (esquema inicial). No se modifica nunca después de publicada.
- Cada cambio posterior es un archivo nuevo aquí: `002_agregar_columna_x.sql`, `003_...sql`.
  - Prefijo de 3 dígitos, consecutivo y sin huecos; luego minúsculas, dígitos y `_`.
  - El prefijo `001` está reservado para `schema.sql`.
- Cada migración se aplica en **una sola transacción** junto con su registro en `schema_version`:
  si algo falla, la BD queda exactamente como estaba.
  - Por eso los archivos **no** deben contener `BEGIN`, `COMMIT` ni `ROLLBACK` (se rechazan).
  - `PRAGMA foreign_keys` no tiene efecto dentro de una transacción.
- Antes de migrar una BD existente se guarda una copia en `%LOCALAPPDATA%\DroidOps\respaldos\`.
- Si la BD tiene una versión mayor que la que conoce la app, se rechaza (no se degrada).
