# DroidOps: manual de usuario

DroidOps deja los celulares Android de la oficina más rápidos, con más batería y más seguros, sin root y
sin borrar nada de forma definitiva. Se conecta por cable USB, muestra qué trae cada celular y permite
quitar o congelar lo que sobra. Todo queda en un historial y se puede deshacer.

Creado por **Harrison González Santa**, ingeniero de sistemas, especialista en sistemas de información
gerencial. Hecho en Colombia.

---

## 1. Lo que necesita

- Un PC con **Windows 10 u 11** (64 bits).
- El archivo **`DroidOps.exe`**. No hay que instalar nada más: trae su propio `adb`.
- El celular con las **Opciones de desarrollador** y la **Depuración USB** activas (sección 3).
- Un **cable USB de datos**: muchos cables baratos solo sirven para cargar.
- En celulares **Samsung**, casi siempre hace falta el
  [driver USB de Samsung](https://developer.samsung.com/android-usb-driver) en el PC.

> **Antes de empezar:** haga una copia de seguridad del celular (Google One o la nube del fabricante).
> DroidOps no borra datos y todo es reversible, pero un respaldo nunca sobra.

## 2. Abrir DroidOps

### Método rápido (sin instalar y sin dejar rastro)

Sirve para usar DroidOps en un PC ajeno o compartido:

1. Abra **PowerShell** o **Terminal** (no hace falta ser administrador).
2. Copie y pegue este comando:

   ```powershell
   irm https://raw.githubusercontent.com/harrigonsa/DroidOps/main/run.ps1 | iex
   ```

3. Espere: descarga la última versión desde GitHub, **verifica su huella SHA-256** y abre DroidOps.
4. Úselo normalmente. Al cerrarlo, la ventana de PowerShell borra todo lo que DroidOps creó en el PC (el
   programa, sus datos, el historial, su copia de adb y los temporales) y muestra *"Listo: DroidOps no dejó
   nada en este equipo"*.

En este modo el título dice **"modo portátil"** y DroidOps avisa antes de cerrar si se aplicaron cambios:
**el historial se borra al cerrar**, así que deshaga lo que necesite antes. Los reportes se guardan donde
usted elija (se sugiere el Escritorio). El celular pedirá autorizar la depuración USB cada vez; en un PC
ajeno no marque *"Permitir siempre"*.

Opciones (se usan con la forma larga del comando):

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/harrigonsa/DroidOps/main/run.ps1))) -ConservarDatos
```

- `-ConservarDatos`: guarda el historial en `%LOCALAPPDATA%\DroidOps` para poder deshacer otro día.
- `-Version v0.3.0`: usa una versión concreta.
- `-Desde E:\DroidOps`: toma el programa de una memoria USB (con `DroidOps.exe` y `DroidOps.exe.sha256`)
  en un PC sin internet.

### Método tradicional

1. Copie `DroidOps.exe` a cualquier carpeta del PC (por ejemplo, el Escritorio).
2. Haga doble clic. Si Windows muestra "Windows protegió su PC", pulse **Más información > Ejecutar de
   todas formas**: el programa no está firmado digitalmente.
3. La primera vez, DroidOps descarga el catálogo de apps (unos 2 MB). Sin internet funciona igual, pero
   sin descripciones del catálogo hasta que haya conexión.

DroidOps guarda sus datos en `%LOCALAPPDATA%\DroidOps` (base de datos, registros, reportes, copia de
adb). Nunca escribe junto al `.exe`, así que puede llevarlo en una memoria USB.

## 3. Conectar el celular

En la vista **Dispositivo** está la guía paso a paso de cada marca (Samsung, Xiaomi, Motorola,
Oppo/Realme/OnePlus, Huawei/Honor y otras), con un dibujo en texto de lo que se ve en cada pantalla y los
problemas frecuentes. El resumen:

1. **Ajustes > Acerca del teléfono**: toque 7 veces **Número de compilación** (en Xiaomi, **Versión de
   MIUI** o **Versión del SO**).
2. Entre a **Opciones de desarrollador** y active **Depuración USB**.
   - **Xiaomi:** active también **Depuración USB (configuración de seguridad)**; sin ella no se pueden
     desactivar apps.
   - **Samsung con One UI 6 o superior:** si conecta pero no deja hacer nada, apague el **Bloqueador
     automático** mientras trabaja.
3. Conecte el cable, desbloquee el celular y acepte **¿Permitir depuración USB?** marcando
   **Permitir siempre desde este equipo**.

DroidOps detecta el celular solo (revisa cada 3 segundos). Si Windows ve el celular pero adb no, la vista
Dispositivo dice por qué: falta el driver, la depuración está apagada o el cable es solo de carga.

## 4. Escanear

Pulse **Escanear** en la vista Dispositivo. El escaneo guarda una foto del estado del celular: qué apps
tiene, cuáles están activas, batería y almacenamiento. **El primer escaneo de cada equipo queda como
línea base**: siempre se puede volver a él.

- **Escaneo completo:** incluye versión, fecha de instalación e instalador de cada app.
- **Escaneo rápido:** solo la lista y el estado de las apps (un segundo).

Si una actualización del fabricante reinstala apps que se habían quitado, DroidOps lo avisa al escanear
y ofrece volver a aplicarlo.

## 5. Proteger las apps de la empresa (hágalo primero)

Antes de optimizar un celular, **proteja las apps que usa la empresa** (nómina, ventas, CRM, MDM, banca,
correo, WhatsApp de trabajo...). Una app protegida:

- **Nunca** se desinstala, desactiva ni restringe: ni con los botones, ni con un perfil, ni con una
  propuesta de Claude. La vista previa la muestra **BLOQUEADA**. Solo el modo experto podría tocarla.
- Sale con el escudo 🛡 en la lista de Paquetes y se puede filtrar con **🛡 Solo protegidas**.
- Con **Dar prioridad**, Android deja de dormirla: funciona **sin restricciones de batería ni de segundo
  plano** y recibe sus notificaciones a tiempo.

**Pasos:**

1. Conecte el celular y pulse **Escanear** (vista Dispositivo).
2. Pulse el botón verde **🛡 Proteger apps de la empresa...** (está en Dispositivo y arriba en Paquetes).
3. Busque la app por nombre o paquete (por ejemplo `ventas` o `com.miempresa`), **márquela** y deje activada
   la casilla **Dar prioridad también (recomendado)**.
4. Pulse **🛡 Guardar protección**. Si el celular está conectado aparece la **vista previa** de *Dar
   prioridad*: revísela y confirme.

También puede hacerlo desde **Paquetes**: seleccione la app y, en el recuadro verde **¿Es una app de la
empresa?**, pulse **🛡 Proteger y dar prioridad**. Para varias a la vez, márquelas y use el botón verde de
abajo. **Quitar protección** la deja como cualquier otra app.

**Qué hace "Dar prioridad"** (lo mismo que *Ajustes > Apps > [la app] > Batería > Sin restricciones*):

| Cambio | Para qué | Se deshace |
|---|---|---|
| La saca de la **optimización de batería** | El ahorro de energía (Doze) no la duerme | Historial > Deshacer |
| **Permite el segundo plano** | Puede sincronizar y recibir mensajes con la pantalla apagada | Historial > Deshacer |
| La pone en el grupo de uso **activo** (Android 9+) | Android no la limita por usarse poco | Historial > Deshacer |

Notas:

- La protección se guarda **en este PC** y sirve para todos los celulares que atienda desde aquí. Para
  llevarla a otro PC, agregue la app a un perfil con la acción **Conservar** (y **Dar prioridad**) y exporte
  el perfil.
- Dar prioridad se aplica **en cada celular**. Si una actualización de Android la vuelve a limitar, pulse de
  nuevo **Proteger y dar prioridad**: la vista previa dirá si ya la tiene.
- En **Xiaomi** active además, en el celular, *Ajustes > Apps > [la app] > Inicio automático*; en algunos
  **Huawei/Honor**, *Batería > Inicio de aplicaciones > Gestionar manualmente*. Esas opciones no se pueden
  cambiar por ADB.

## 6. Paquetes: qué tiene el celular

La vista **Paquetes** muestra cada app con su nombre, riesgo, estado y descripción (en español para las
apps más comunes de Samsung, Xiaomi, Motorola y Google). Se puede filtrar por lista, riesgo, estado,
sistema/usuario o buscar por texto.

| Riesgo | Qué significa |
|---|---|
| **Recomendado** | Se puede quitar sin problemas en la mayoría de los casos. |
| **Avanzado** | Se puede quitar, pero se pierde alguna función visible. Lea la descripción. |
| **Experto** | Solo si sabe lo que hace: puede afectar funciones del sistema. |
| **Inseguro** | Puede dejar el celular inutilizable. Bloqueado salvo en modo experto. |

Al seleccionar una app, el panel derecho muestra su descripción, qué otras apps la necesitan y de qué
depende. Ahí mismo su empresa puede escribir su propia descripción, ajustar el riesgo o protegerla con
**🛡 Proteger y dar prioridad** (ver la sección 5).

### Acciones

| Botón | Qué hace | Cómo se deshace |
|---|---|---|
| **Desinstalar** | Quita la app para el usuario del celular (la copia del sistema queda intacta). | Restaurar |
| **Desactivar** | Congela la app: no corre ni aparece. | Reactivar |
| **Restringir 2.º plano** | La app abre normal, pero no corre en segundo plano. | Desde Historial |
| **🛡 Proteger y dar prioridad** | La protege y la deja funcionar sin restricciones (sección 5). | Quitar protección / Historial |
| **Dar prioridad** | Solo la parte de batería y segundo plano, sin protegerla. | Desde Historial |
| **Restaurar / Reactivar** | Devuelve la app. | — |

**Ninguna acción se aplica sin pasar por la vista previa**, que muestra qué se hará, qué se omite (ya
estaba así, no está instalada) y qué está **BLOQUEADO** por los guardarraíles.

## 7. Guardarraíles: lo que DroidOps no deja tocar

- Una lista **"nunca tocar"** con lo esencial de Android (sistema, teléfono, ajustes, Play Store, servicios
  de Google, instalador de apps, Bluetooth, etc.) y lo crítico de cada marca. **Nunca** se puede tocar, ni
  en modo experto.
- El **teclado, la pantalla de inicio, la app de SMS y la de teléfono** que estén en uso en ese celular.
- Las apps **Inseguro**, las listas de cada marca y las **protegidas de la empresa** (🛡, sección 5): solo en
  modo experto.
- DroidOps solo hace cambios reversibles: nada de root, desbloqueo de bootloader ni borrado de archivos
  del sistema.

**Modo experto** (Ajustes): pide escribir `EXPERTO` dos veces y dura hasta cerrar el programa.

## 8. Batería

La vista **Batería** muestra:

- Las apps que **más gastan** desde la última carga (en mAh).
- Las apps **sin uso** en los últimos N días.
- Las apps **congeladas** y las **restringidas**.

Se pueden seleccionar varias y restringirlas o congelarlas en lote. También se puede bajar la escala de
animaciones a 0.5x para que el celular se sienta más rápido.

## 9. Seguridad

La vista **Seguridad** revisa el celular y agrupa los hallazgos por severidad (alta, media, baja,
información), cada uno con su recomendación:

- Apps con **accesibilidad** o **administrador del dispositivo** activos.
- Apps que leen las **notificaciones** o se **superponen** a otras (posibles pantallas falsas).
- Apps instaladas **fuera de la tienda** y orígenes desconocidos permitidos.
- **Parche de seguridad** viejo, opciones de desarrollador activas, VPN o DNS privado configurados y apps
  predeterminadas (navegador, SMS, teléfono, asistente).
- Apps de una lista de **sospechosas** conocidas.

## 10. Flota y perfiles

- **Inventario:** todos los celulares que han pasado por DroidOps, con responsable, área, etiqueta de
  activo y notas.
- **Perfiles:** listas reutilizables de acciones (por ejemplo, "lo que se quita en todos los Samsung de
  ventas"). Se aplican al celular conectado, siempre con vista previa. Se pueden **exportar e importar en
  JSON** para usarlos en otro PC.
- **Perfiles de ejemplo:** DroidOps trae cuatro listos para revisar y adaptar: Samsung oficina básica,
  Xiaomi oficina básica, Motorola oficina básica y Ahorro de batería (cualquier marca). Si borra uno, el
  botón **Cargar perfiles de ejemplo** lo recupera.
- Desde Historial, **Guardar como perfil** convierte lo aplicado en un celular en un perfil para los demás.

## 11. Historial y deshacer

Cada vez que se aplica algo se crea una **sesión** con todas sus acciones y el valor anterior de cada una.

- **Deshacer acción:** revierte una sola.
- **Deshacer sesión:** revierte todo lo de esa sesión.
- **Restaurar al primer escaneo:** deja el celular como estaba la primera vez que se conectó.
- **Reanudar:** si se soltó el cable a mitad de un lote, la sesión queda incompleta; al reconectar se puede
  terminar o deshacer.
- **Lista de pruebas:** después de optimizar, marque si llamadas, SMS, WhatsApp, cámara, etc. funcionan.
  Queda en el reporte.
- **Exportar a CSV** el historial de un equipo.

## 12. Reportes

- **Reporte del equipo (PDF o HTML):** ficha, antes y después (apps activas, espacio libre, batería), apps
  que cambiaron, acciones aplicadas, hallazgos de seguridad y lista de pruebas. Ideal para entregar el
  celular con soporte.
- **Reporte de flota (Excel):** una fila por celular con estado, parche de seguridad (en rojo si tiene más
  de un año), hallazgos altos y última optimización, y una hoja con todos los hallazgos.

Los reportes se guardan por defecto en `%LOCALAPPDATA%\DroidOps\reportes` (se cambia en Ajustes).

## 13. Análisis con IA (Claude)

En **Ajustes > Análisis con IA**, Claude revisa las apps del equipo y propone los cambios en un perfil que
DroidOps importa. Claude **no se conecta al celular**: trabaja sobre un informe que exporta DroidOps.

1. Conecte el celular y **escanéelo** (mejor el escaneo completo). **Déjelo conectado** para el paso 2.
2. Pulse **Exportar equipo para IA** y guarde el archivo JSON. Es un informe completo: todas las apps con
   estado, riesgo, descripción con sus advertencias y si están protegidas, los hallazgos de seguridad y **el
   prompt para Claude ya incluido**. No lleva la serie del equipo ni los datos del responsable.
   - Con el celular conectado, DroidOps **audita la seguridad en ese momento** (unos segundos): no hace falta
     ir antes a Seguridad.
   - Sin el celular, el informe lleva la última auditoría guardada y siempre el atraso del parche. Si falta
     algo por revisar, DroidOps se lo dice a usted y también a Claude.
3. Abra Claude ([claude.ai](https://claude.ai) o la app de escritorio), inicie una conversación nueva,
   **adjunte el archivo** y pegue el **mensaje corto** (botón *Copiar mensaje corto*): "Analiza este
   archivo de DroidOps y sigue las instrucciones que trae".
4. Claude responde con un análisis y un bloque JSON con el perfil propuesto, con el motivo de cada cambio.
5. Copie la respuesta (o guárdela como `.json`), péguela en el cuadro **Importar la respuesta de Claude** y
   pulse **Importar respuesta**. Se crea un perfil nuevo en Flota y perfiles; los motivos quedan en su
   descripción.
6. Pulse **Aplicar al celular conectado**. La **vista previa** muestra cada cambio; lo protegido sale
   BLOQUEADO y no se aplica aunque Claude lo haya propuesto.
7. Pruebe el celular con la lista de pruebas. Si algo falla: **Historial > Deshacer sesión**.

## 14. Ajustes

- **adb:** qué adb se usa (el incluido es el recomendado), descargarlo de Google, reiniciarlo.
- **Catálogo:** actualizarlo ahora o cada cuántos días.
- **Modo experto**, **tema oscuro o claro** y **carpeta de reportes**.
- **Análisis con IA:** ver la sección 13.
- **Acerca de:** versión, creador y créditos.

## 15. Al terminar con un celular

1. Revise la **lista de pruebas** en Historial.
2. Genere el **reporte del equipo** si lo va a entregar.
3. En el celular, apague la **Depuración USB** (y vuelva a activar el Bloqueador automático en Samsung).

## 16. Problemas frecuentes

| Síntoma | Solución |
|---|---|
| "No autorizado" | Acepte el aviso en el celular con "Permitir siempre". Si no aparece: Opciones de desarrollador > Revocar autorizaciones, y reconecte. |
| "Sin conexión" (offline) | Desconecte, Ajustes > adb > Reiniciar adb, reconecte. |
| Windows no ve nada | Cambie el cable (puede ser solo de carga) y elija "Transferencia de archivos" en el celular. |
| Samsung no aparece | Instale el driver USB de Samsung. |
| Xiaomi: "permiso denegado" al desactivar | Active "Depuración USB (configuración de seguridad)". |
| Una app volvió tras una actualización | Escanee: DroidOps lo avisa y ofrece reaplicar. |
| Algo dejó de funcionar | Historial > Deshacer sesión (o Restaurar al primer escaneo). |
| Una app de la empresa deja de recibir notificaciones o se cierra sola | Paquetes > selecciónela > **🛡 Proteger y dar prioridad**. En Xiaomi active también su *Inicio automático*. |

## 17. Línea de comandos (para soporte técnico)

`DroidOps.exe` también acepta comandos. Desde PowerShell, agregue `| Out-Host` para ver la salida:

```powershell
.\DroidOps.exe status | Out-Host                      # adb, celulares, catálogo
.\DroidOps.exe guia samsung | Out-Host                # guía de conexión por marca
.\DroidOps.exe scan | Out-Host
.\DroidOps.exe proteger com.miempresa.ventas | Out-Host        # proteger una app de la empresa
.\DroidOps.exe apply --prioritize com.miempresa.ventas | Out-Host   # darle prioridad (con vista previa)
.\DroidOps.exe apply --profile "Ejemplo - Xiaomi oficina básica" --dry-run | Out-Host
.\DroidOps.exe undo --session 3 | Out-Host
.\DroidOps.exe report --formato pdf | Out-Host
.\DroidOps.exe report --flota | Out-Host
.\DroidOps.exe --help | Out-Host                      # todos los comandos
```

## 18. Créditos

- **DroidOps:** creado por Harrison González Santa, ingeniero de sistemas, especialista en sistemas de
  información gerencial. Hecho en Colombia.
- **Catálogo de apps:** listas de [Universal Android Debloater Next Generation](https://github.com/Universal-Debloater-Alliance/universal-android-debloater-next-generation)
  (GPL-3.0), descargadas al usar el programa; no van dentro de DroidOps.
- **adb:** Android SDK Platform-Tools de Google, incluido en el ejecutable.
- DroidOps es código propio. Se inspira en ideas de herramientas libres como UAD-ng, Canta, Hail, Blocker,
  App Manager y SD Maid SE, sin copiar su código.
