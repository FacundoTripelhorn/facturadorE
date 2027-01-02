# Instalación en Windows y macOS

Cómo se instala, se actualiza y se desinstala la app de FacturadorE, dónde
guarda los datos y qué hacer si algo falla al abrirla. Para el certificado y
el primer uso, seguí [`setup-homologacion.md`](setup-homologacion.md); para
el backup y otras PCs, [`backups-y-pcs.md`](backups-y-pcs.md).

## Uso en Windows

1. Descargar `FacturadorE-Setup-<versión>.exe` del último **Release** del
   repo.
2. Abrir el instalador. Como no está firmado, SmartScreen puede mostrar
   "Windows protegió su PC": **Más información → Ejecutar de todas formas**.
   No pide administrador: instala para tu usuario en
   `%LOCALAPPDATA%\Programs\FacturadorE`.
3. Abrir **FacturadorE** desde el menú Inicio.

Al abrirlo aparece el selector Homologación / Producción y después la ventana
de la app. **Cerrar la ventana cierra todo**. Abrirlo de nuevo con la app en
marcha reabre la misma sesión, sin levantar otra copia.

- **Datos:** todo vive en `%LOCALAPPDATA%\FacturadorE` (un perfil por
  ambiente, más `launcher.log`). La carpeta del programa no guarda nada.
- **Actualizar:** ejecutar el instalador de la versión nueva encima. Cierra
  la app si está abierta. Los datos no se tocan.
- **Desinstalar:** desde Configuración → Aplicaciones. Borra solo el
  programa: `%LOCALAPPDATA%\FacturadorE` (certificados y base) queda como
  estaba. Hacé backup antes de borrar esa carpeta a mano.
- **Ventana:** usa Microsoft Edge WebView2, que viene con Windows 11 y con
  Edge actualizado. Si la ventana no puede abrir, la app avisa y se abre en
  el navegador: ver
  [La ventana no abre y se abre el navegador](#la-ventana-no-abre-y-se-abre-el-navegador).
- **Backups:** la app trae `age` y `age-keygen`; el recorrido está en
  [`backups-y-pcs.md`](backups-y-pcs.md).
- **Si algo falla al abrir:** un diálogo explica el error. El detalle queda
  en `%LOCALAPPDATA%\FacturadorE\launcher.log` y en los logs del perfil.

El instalador lo arma CI en Windows al publicar un tag `v*`
([`.github/workflows/windows.yml`](../.github/workflows/windows.yml)). Para
armarlo a mano en una PC con Windows, uv e
[Inno Setup](https://jrsoftware.org/isinfo.php):
`powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1`.
Prueba manual antes de usar una versión nueva:
[`smoke-test.md`](smoke-test.md).

### La ventana no abre y se abre el navegador

Si FacturadorE no puede abrir su ventana propia, muestra un aviso y abre la
app en el navegador (`http://127.0.0.1:8399/`). Funciona igual, con dos
diferencias: cerrar la pestaña **no** cierra la app (para cerrarla, finalizar
`FacturadorE.exe` desde el Administrador de tareas), y el motivo queda en
`%LOCALAPPDATA%\FacturadorE\launcher.log` (botón **Ver registro** del aviso).

Causas conocidas y qué hacer:

| Causa | Cómo se reconoce | Qué hacer |
|-------|------------------|-----------|
| Falta WebView2 | Windows 10 sin Edge actualizado. | Instalar [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/en-us/microsoft-edge/webview2/) y volver a abrir. |
| Archivos con la marca de internet | El registro dice `Failed to resolve Python.Runtime.Loader.Initialize`. Pasa si la carpeta del programa se copió a mano desde un zip descargado. | Instalar con `FacturadorE-Setup-<versión>.exe`: lo que escribe el instalador no lleva la marca. |
| Un antivirus bloqueó o puso en cuarentena una DLL | El registro nombra una DLL de `_internal` que no se pudo cargar, o el antivirus muestra una alerta. | Restaurar el archivo o agregar una excepción para `%LOCALAPPDATA%\Programs\FacturadorE`, y reinstalar. |
| Instalación incompleta o dañada | Faltan archivos en `_internal`. | Ejecutar el instalador de nuevo encima. |

Si ninguna aplica, **Copiar detalle técnico** en el aviso junta el motivo, el
ambiente y la versión para reportarlo. Revisalo antes de compartirlo: incluye
rutas con tu usuario de Windows.

## Uso en macOS

1. Descargar `FacturadorE-macOS-<versión>.dmg` del último **Release** del
   repo (Mac con Apple Silicon).
2. Abrir el `.dmg` y arrastrar **FacturadorE** sobre **Applications**.
3. Abrir **FacturadorE** desde Aplicaciones. Como no está firmada ni
   notarizada, la primera vez macOS avisa que no puede verificarla y no la
   abre: **Listo**, después **Ajustes del Sistema → Privacidad y seguridad
   → Abrir igual** y confirmar. Las veces siguientes abre directo.
   Descargándola con
   `gh release download <versión> --repo FacundoTripelhorn/facturadorE --pattern 'FacturadorE-macOS-*.dmg'`
   no aparece ese aviso (el archivo no queda marcado como venido de
   internet).

Funciona igual que en Windows: selector Homologación / Producción y después
la ventana de la app (WebKit). **Cerrar la ventana o Cmd+Q cierra todo**.

- **Datos:** todo vive en `~/Library/Application Support/FacturadorE` (un
  perfil por ambiente, más `launcher.log`). La app no guarda nada adentro
  de sí misma.
- **Actualizar:** con la app cerrada, arrastrar la versión nueva sobre
  **Applications** → **Reemplazar**. Los datos no se tocan.
- **Desinstalar:** arrastrar FacturadorE a la Papelera. Borra solo la app:
  `~/Library/Application Support/FacturadorE` queda como estaba.
- **Backups:** la app trae `age` y `age-keygen`; no hace falta instalarlos.
  La identidad de la Mac queda en
  `~/Library/Application Support/FacturadorE/age/key.txt`, solo legible
  por tu usuario.
- **Si algo falla al abrir:** un diálogo explica el error. El detalle queda
  en `~/Library/Application Support/FacturadorE/launcher.log` y en los logs
  del perfil.

El `.dmg` lo arma CI en macOS y un tag `v*` lo publica en el mismo Release
que el instalador de Windows
([`.github/workflows/macos.yml`](../.github/workflows/macos.yml)). Para armarlo
a mano en una Mac con Apple Silicon y uv: `packaging/macos/build.sh`. Prueba
manual antes de usar una versión nueva:
[`smoke-test.md`](smoke-test.md).

## Requisitos de la ventana al correr desde el código

El launcher (`just dev`) abre la misma ventana con pywebview. Si el webview
no está disponible, cae al navegador del sistema.

- **Windows:** [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/en-us/microsoft-edge/webview2/).
- **macOS:** WebKit vía el runtime de pywebview; no hace falta otro navegador.
- **Linux (desarrollo):** GTK o Qt según lo que haya; sin toolkit, el
  navegador.
