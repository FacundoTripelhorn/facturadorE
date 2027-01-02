# Smoke test manual (Windows y macOS)

Prueba de FacturadorE en una PC con Windows o en una Mac antes de usar una
versión nueva. CI ya cubre lo que no necesita pantalla, en los dos sistemas
(`.github/workflows/windows.yml` y `macos.yml`): build, arranque sin ventana
de Homologación, `/health`, segundo launch sin backend duplicado,
`launcher.log`, `age` y Tcl/Tk dentro del bundle, un backup cifrado y abierto
con el `age` del bundle, y el puerto ocupado. En Windows, además, el
instalador en silencio (instalar, actualizar encima, desinstalar sin tocar
los datos); en macOS, que la app es solo arm64 y que el `.dmg` trae la app y
el acceso a Aplicaciones. Esta lista cubre el resto: la descarga real desde
el navegador, chooser, ventana, PDF, cambio de ambiente, cierre y errores.

Primero la preparación del sistema que vas a probar
([Windows](#windows) o [macOS](#macos)), después la
[checklist común](#checklist-común) y al final la checklist de ese sistema.
Tarda unos 15 minutos. Anotá el resultado en la tabla del final.

## Windows

### Preparación: una cuenta de Windows limpia

Para probar "en limpio" sin tocar tus datos reales, usá una **cuenta local
nueva** de Windows (Configuración → Cuentas → Otros usuarios → Agregar
cuenta → "No tengo los datos de inicio de sesión de esta persona" →
"Agregar un usuario sin cuenta Microsoft"). Una cuenta nueva no tiene
`%LOCALAPPDATA%\FacturadorE`, así que la app arranca desde cero. Al terminar
podés borrar la cuenta.

En esa cuenta:

1. Descargar `FacturadorE-Setup-<versión>.exe` del Release **desde el
   navegador** (así Windows lo marca como venido de internet, igual que le
   va a pasar a cualquier usuario). Para probar un build sin Release, usar el
   artifact `FacturadorE-Setup-…` del job **Windows** de CI.
2. Abrir el instalador tal como se descargó, sin desbloquearlo. Si aparece
   SmartScreen: Más información → Ejecutar de todas formas. No tiene que
   pedir administrador. Destildar "Ejecutar FacturadorE" al final.
3. Verificar que **FacturadorE** aparece en el menú Inicio y en
   Configuración → Aplicaciones, y que se instaló en
   `%LOCALAPPDATA%\Programs\FacturadorE`.
4. Tener a mano el Administrador de tareas (Ctrl+Shift+Esc) en la pestaña
   **Detalles**, ordenado por nombre: ahí se cuentan los procesos
   `FacturadorE.exe`.

En la checklist común: **abrir FacturadorE** es desde el menú Inicio,
**cerrar la ventana** es la X, **los procesos** son los `FacturadorE.exe` de
Detalles y **el app-data** es `%LOCALAPPDATA%\FacturadorE`.

### Checklist de Windows

| # | Paso | Esperado |
|---|------|----------|
| W1 | Abrir **FacturadorE** desde el menú Inicio. | No se abre ninguna consola. |
| W2 | Error entendible: en PowerShell, ocupar el puerto con `$l = [System.Net.Sockets.TcpListener]::new([ipaddress]::Loopback, 8399); $l.Start()` y abrir FacturadorE → Homologación. | Una ventana de error con los colores de la app explica que el puerto 8399 lo usa otro programa (sin traceback). **Copiar detalle técnico** copia el mensaje, el ambiente y la versión. `$l.Stop()` y **Reintentar**: abre Homologación. |
| W3 | Actualizar: con la app **abierta**, ejecutar el instalador de nuevo (el mismo o el de una versión más nueva). Después abrir FacturadorE. | El instalador cierra la app (no queda ningún `FacturadorE.exe` mientras instala) y termina sin errores. Al abrir, todo sigue como estaba: mismo paso de setup, mismo "Último usado". |
| W4 | Windows en tema oscuro (Configuración → Personalización → Colores → Oscuro) y abrir FacturadorE. | El selector, la confirmación de Producción, la ventana de error y el aviso del paso W5 salen en oscuro, con la barra de título oscura. |
| W5 | Aviso de navegador: con la app cerrada, renombrar `%LOCALAPPDATA%\Programs\FacturadorE\_internal\pythonnet` a `pythonnet.x` y abrir FacturadorE → Homologación. Al terminar, finalizar `FacturadorE.exe` desde el Administrador de tareas y devolverle el nombre a la carpeta. | En vez de la ventana de la app aparece un aviso amarillo con los colores de la app: "No se pudo abrir la ventana de FacturadorE". **Ver registro** abre `launcher.log`, **Copiar detalle técnico** copia el motivo, el ambiente y la versión, **Ver ayuda** abre la guía de instalación en la sección de la ventana; ninguno abre la app. **Abrir en el navegador** (o Enter, o Esc) cierra el aviso y abre la app en el navegador. Tab recorre los cuatro controles con el anillo de foco visible. |
| W6 | Desinstalar: cerrar la app y, en Configuración → Aplicaciones, desinstalar FacturadorE. | Desaparecen el acceso directo y `%LOCALAPPDATA%\Programs\FacturadorE`. `%LOCALAPPDATA%\FacturadorE` sigue con los perfiles y `launcher.log`. |

## macOS

La app es solo para Mac con Apple Silicon (M1 o posterior).

### Preparación: un usuario de macOS limpio

Para probar "en limpio" sin tocar tus datos reales, usá un **usuario nuevo**
de macOS (Ajustes del Sistema → Usuarios y grupos → Agregar usuario). Un
usuario nuevo no tiene `~/Library/Application Support/FacturadorE`, así que
la app arranca desde cero. Al terminar podés borrar el usuario.

En ese usuario:

1. Descargar `FacturadorE-macOS-<versión>.dmg` del Release **desde el
   navegador** (así macOS lo marca como venido de internet, igual que le va
   a pasar a cualquier usuario). Para probar un build sin Release, usar el
   artifact `FacturadorE-macOS-…` del job **macOS** de CI.
   Alternativa sin la marca de internet (no pasa por Gatekeeper):
   `gh release download <versión> --repo FacundoTripelhorn/facturadorE --pattern 'FacturadorE-macOS-*.dmg'`.
2. Abrir el `.dmg` y arrastrar **FacturadorE** sobre **Applications**.
   Expulsar el `.dmg`.
3. Tener a mano el Monitor de Actividad, buscando `FacturadorE`: ahí se
   cuentan los procesos.

En la checklist común: **abrir FacturadorE** es desde Aplicaciones o
Launchpad, **cerrar la ventana** es el botón rojo, **los procesos** son los
`FacturadorE` del Monitor de Actividad y **el app-data** es
`~/Library/Application Support/FacturadorE`.

### Checklist de macOS

| # | Paso | Esperado |
|---|------|----------|
| M1 | La primera vez, abrir **FacturadorE** desde Aplicaciones (descargado desde el navegador). | macOS avisa que no puede verificar la app y no la abre: **Listo**. En Ajustes del Sistema → Privacidad y seguridad, abajo, **Abrir igual** y confirmar con la contraseña. Se abre el selector; las aperturas siguientes no vuelven a preguntar. Con `gh release download` no aparece el aviso. No se abre ninguna Terminal. |
| M2 | Con la app abierta en Homologación, **Cmd+Q**. | La ventana se cierra y en unos segundos no queda **ningún** `FacturadorE` en el Monitor de Actividad. Lo mismo con clic derecho en el Dock → **Salir**. |
| M3 | Abrir, elegir **Homologación** y, mientras dice "Iniciando Homologación", **Cmd+Q**. | Igual que **Cancelar**: dice "Cancelando…" y vuelve al selector, sin backend en el Monitor de Actividad. Cmd+Q en el selector lo cierra. |
| M4 | Error entendible: en Terminal, ocupar el puerto con `nc -l 127.0.0.1 8399` y abrir FacturadorE → Homologación. | Una ventana de error con los colores de la app explica que el puerto 8399 lo usa otro programa (sin traceback). **Copiar detalle técnico** copia el mensaje, el ambiente y la versión. Ctrl+C en la Terminal y **Reintentar**: abre Homologación. |
| M5 | Backups (setup de homologación completo): Configuración → Backups → **Crear identidad de esta máquina**, **Agregar esta máquina** y **Hacer backup ahora**. Después, en Terminal: `ls -l ~/Library/Application\ Support/FacturadorE/age/key.txt`. | El backup sale bien con el `age` que trae la app (no hace falta instalarlo). `key.txt` existe con permisos `-rw-------`. |
| M6 | Mac en apariencia oscura (Ajustes del Sistema → Apariencia → Oscuro) y abrir FacturadorE. | El selector, la confirmación de Producción y la ventana de error salen en claro (en macOS el launcher no sigue el tema oscuro), legibles. La ventana de la app sigue la apariencia del sistema, como en un navegador. |
| M7 | Actualizar: con la app cerrada, abrir el `.dmg` de la versión nueva y arrastrar **FacturadorE** sobre **Applications** → **Reemplazar**. Abrir FacturadorE. | Todo sigue como estaba: mismo paso de setup, mismo "Último usado". |
| M8 | Desinstalar: cerrar la app y arrastrar **FacturadorE** de Aplicaciones a la Papelera. | `~/Library/Application Support/FacturadorE` sigue con los perfiles y `launcher.log`. |

## Checklist común

| # | Paso | Esperado |
|---|------|----------|
| 1 | Abrir **FacturadorE**. | Aparece el selector con los colores de la app (ícono y wordmark arriba) y las tarjetas **Homologación** y **Producción**; la primera vez, Homologación preseleccionada. |
| 2 | Elegir **Homologación**. | La misma ventana muestra "Iniciando Homologación" con la barra animada (nunca queda la pantalla sin ventana); después se abre la ventana **propia** "FacturadorE — Homologación" (no el navegador) en la configuración inicial (paso del certificado). Badge "Homologación — sin valor fiscal". Hay 2 procesos (launcher + backend). |
| 3 | Con la app abierta, abrir FacturadorE otra vez y elegir Homologación. En macOS, desde Terminal: `open -n /Applications/FacturadorE.app` (el Dock solo trae al frente la que ya está abierta). | Se abre otra ventana de la **misma** sesión (mismo paso de setup). Hay 3 procesos (2 launchers + **1** backend). Cerrar esa segunda ventana: vuelven a ser 2. |
| 4 | En la primera ventana: **Cambiar ambiente** (header). | Aparece el selector con la app todavía abierta, con **Producción** preseleccionada y Homologación marcada "Actual". **Cancelar**: todo sigue igual. |
| 5 | **Cambiar ambiente** → **Producción**. | La primera vez pide confirmar la validez fiscal, con el foco en **Cancelar**. **Cancelar** (o Enter, o Esc): no abre Producción y vuelve la ventana de Homologación. |
| 6 | **Cambiar ambiente** → **Producción** → confirmar. | En la misma ventana, "Cambiando a Producción": primero "Cerrando Homologación…", después "✓ Homologación cerrada" e "Iniciando Producción…". Luego, ventana "FacturadorE — Producción" con badge de validez fiscal, en su propia configuración inicial (no comparte nada con Homologación). Siguen siendo 2 procesos. |
| 7 | Cerrar la ventana. | En unos segundos no queda **ningún** proceso de FacturadorE. |
| 8 | Abrir de nuevo, **Producción**. | El selector preselecciona **Producción** con "Último usado". No vuelve a pedir la confirmación de validez fiscal (quedó guardada). |
| 9 | Cerrar. Abrir, **Homologación**, cargar el certificado de homologación en el setup y seguir hasta donde se pueda; cerrar y volver a abrir. | Reabre en el mismo paso: el perfil persiste entre aperturas en el app-data. |
| 10 | Menú **Diagnóstico** → **Verificar ARCA** (con el setup de homologación completo). | La conexión con ARCA y la numeración salen en verde; el resto, en verde o con avisos que explican qué hacer. |
| 11 | Revisar `launcher.log` en el app-data. | Tiene las líneas "listo en http://127.0.0.1:8399/" de las aperturas. |
| 12 | En el selector, solo con teclado: ↑/↓, Tab, Enter, Esc. | ↑/↓ cambian la tarjeta elegida; Tab recorre tarjetas, Cancelar y Abrir con el anillo de foco visible; Enter abre; Esc cancela. |
| 13 | Elegir **Homologación** y, mientras dice "Iniciando Homologación", **Cancelar**. | Dice "Cancelando…" y vuelve al selector. Queda un solo proceso (el del selector): el backend que se estaba levantando se cerró. |
| 14 | PDF (homologación con al menos una factura autorizada): abrir una factura autorizada, **Ver PDF** y, en el modal, **Descargar**. Cerrar el modal y **Descargar PDF**. | El PDF se ve en el modal dentro de la ventana. Cada descarga abre el diálogo de guardado nativo y el archivo guardado se abre bien. |
| 15 | Orden de pago (homologación con al menos una factura autorizada): menú **Orden de pago**, elegir el cliente y **Ver facturas**, tildar facturas, **Armar orden de pago**, **Unir** en la tarjeta de las facturas; después agregar un PDF de la recaudadora y **Unir** en la tarjeta de la recaudadora. Repetir con un archivo que no sea PDF. | Cada descarga abre el diálogo de guardado nativo con el nombre `e_invoices_….pdf` o `{cuenta}_invoices_….pdf` y el PDF se abre bien. Con el archivo inválido no se descarga nada: aparece arriba de la página un panel "No se pudieron unir…" que nombra el archivo. **Comprobantes → Autorizadas** lista las facturas sin casillas ni botón de orden de pago. |
| 16 | Engranaje → **Configuración**, después **Diagnóstico**. En Configuración, pasar por **Backup** y **Máquinas con acceso**. | No aparece ninguna ventana extra: solo la de FacturadorE, en su lugar y tamaño. En Windows, un marco vacío más grande y corrido es el fallo. El pie muestra la versión instalada, chica. |
| 17 | En **Diagnóstico**, no tocar nada y después **Buscar actualizaciones**. Si hay una versión nueva, **Ver la versión nueva**. Repetir con la máquina sin internet. | Al abrir la página no aparece un resultado. Después del botón: la versión instalada y la publicada con fecha, "Tenés la última versión", o la nueva y el botón. Ese botón abre el Release en el navegador del sistema, no adentro de la ventana. Sin internet: un error en el mismo bloque y el resto de la página sigue. |

Si algún paso falla, anotá el mensaje del diálogo y adjuntá `launcher.log` y
el log del perfil (`<app-data>/<homo|prod>/data/logs/`) al issue. Revisalos
antes de compartirlos: no deberían tener secretos, pero sí rutas de tu
usuario.

## Resultados

| Fecha | Versión | Sistema (build) | Resultado | Notas |
|-------|---------|-----------------|-----------|-------|
| | | | | |
