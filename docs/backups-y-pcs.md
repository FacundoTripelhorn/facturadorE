# Backups y PCs con Windows

Guía para tener FacturadorE en una o más PCs con Windows, con el backup en
S3, y para recuperarse si se pierde una PC.

Esta guía es para la app instalada con el Setup. El trámite del certificado
en ARCA está detallado en [`setup-homologacion.md`](setup-homologacion.md) y
[`setup-produccion.md`](setup-produccion.md). Qué entra en el backup y por
qué está en [`design.md`](design.md).

La clave privada del certificado y la identidad de backup de cada PC no
salen de esa PC. Lo que se copia es la clave pública, o la clave de
recuperación que guardaste aparte. El backup lleva la configuración
(emisor, puntos de venta, clientes, ajustes). La base, los PDF y los
certificados se vuelven a armar en la PC nueva.

Homologación y Producción son dos perfiles. La identidad de la PC se crea
una sola vez y sirve para los dos. El bucket, la clave de recuperación y
la lista de máquinas se cargan en cada ambiente que uses. Un perfil queda
sellado a un solo CUIT: el del certificado. Un certificado de otro CUIT
no entra.

## 1. Primera PC

### Instalar

1. Descargá `FacturadorE-Setup-<versión>.exe` del último Release.
2. Si SmartScreen muestra "Windows protegió su PC": **Más información →
   Ejecutar de todas formas**. No pide administrador.
3. Abrí **FacturadorE** desde el menú Inicio y elegí el ambiente. En
   Producción, la primera vez hay que confirmar que los comprobantes son
   reales.

El detalle del instalador, de WebView2 y de dónde quedan los datos está
en el [README, Uso en Windows](../README.md#uso-en-windows-recomendado).

### Certificado

Hace falta OpenSSL en una terminal (por ejemplo la de Git para Windows).
Reemplazá el CUIT. Generá el par en esta PC:

```bash
openssl genrsa -out cert.key 2048
openssl req -new -key cert.key \
  -subj "/C=AR/O=MiEmpresa/CN=facturador/serialNumber=CUIT 20XXXXXXXXX" \
  -out pedido.csr
```

`cert.key` no se sube a ningún lado y no lleva passphrase. Solo viaja el
CSR.

**Homologación.** Con clave fiscal, entrá a WSASS:

1. **Nuevo Certificado.** El alias es el nombre de esta PC. Pegá
   `pedido.csr` y descargá el certificado como `cert.crt`.
2. **Crear Autorización a Servicio.** Elegí ese alias, el mismo CUIT como
   CUIT representado, y el servicio `wsfex`.
3. Repetí la autorización para `wscdc` si vas a usar Constatar CAE.

Manual de WSASS: <https://www.arca.gob.ar/ws/WSASS/WSASS_manual.pdf>.

**Producción.** Generá otra clave y otro CSR (no reutilices los de
homologación). En **Administración de Certificados Digitales**, creá un
alias, subí el CSR y descargá `cert.crt`. En el **Administrador de
Relaciones de Clave Fiscal**, asociá ese computador a **Facturación
Electrónica de Exportación** y, para Constatar CAE, a **Constatación de
Comprobantes**. El punto de venta es uno nuevo, sistema **RECE para
aplicativos y web services**. El detalle está en
[`setup-produccion.md`](setup-produccion.md).

En la app, la configuración inicial pide el par. **Instalar certificado**
con `cert.crt` y `cert.key`. Después **Crear emisor** y, si falta, el
punto de venta. Hasta terminar eso, Emitir vuelve a esa pantalla.
Configuración sigue disponible desde el engranaje.

### Bucket en AWS

Un bucket privado, en la región del bucket (la app sugiere `sa-east-1`).
Documentación de AWS:

- [Crear un bucket](https://docs.aws.amazon.com/AmazonS3/latest/userguide/create-bucket.html)
- [Bloquear el acceso público](https://docs.aws.amazon.com/AmazonS3/latest/userguide/access-control-block-public-access.html)
- [Versionado](https://docs.aws.amazon.com/AmazonS3/latest/userguide/Versioning.html)
- [Crear un usuario de IAM](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_users_create.html)
- [Access keys](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_credentials_access-keys.html)
- [Políticas de IAM](https://docs.aws.amazon.com/IAM/latest/UserGuide/access_policies.html)

En el bucket:

1. Bloqueá todo el acceso público (Block all public access).
2. Activá el versionado (Bucket Versioning: Enable). Cada backup pisa el
   archivo anterior; las versiones viejas quedan en el bucket.

Creá un usuario de IAM solo para esto y generá su access key. Pegá esta
política y reemplazá el nombre del bucket.
`facturador` es el prefijo que trae la app; si lo cambiás, cambialo acá
también. `s3:DeleteObject` se puede sacar: sin ese permiso, **Probar
conexión** igual escribe y lee, y deja un archivo chico que la prueba
siguiente vuelve a escribir en el mismo lugar.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
      "Resource": "arn:aws:s3:::NOMBRE-DEL-BUCKET/facturador/*"
    }
  ]
}
```

### En la app

Configuración → **S3**:

1. **Bucket S3**, **Prefijo en el bucket** (`facturador` si no lo cambiaste)
   y **Región** (la del bucket). **Guardar backups**.
2. **Access key ID** y **Secret**, **Guardar credenciales**. El secret
   queda en esta PC, en el perfil `facturadore`. No entra a la base ni al
   backup, y no se vuelve a mostrar. Los dos ambientes de esta PC usan
   esas credenciales; el bucket, el prefijo y la región se cargan en cada
   ambiente.
3. **Probar conexión.** Tiene que decir «Conexión con S3 correcta.»

### Identidad, clave de recuperación y primer backup

En Configuración → **Backup**:

1. **Crear identidad de esta máquina.** Aparece la clave pública. Es
   pública: se puede copiar.
2. **Agregar esta máquina**, si la pantalla avisa que esta PC no puede
   restaurar el backup.

En Configuración → **Máquinas con acceso**:

3. **Crear clave de recuperación.** La clave privada se muestra una sola
   vez. **Copiar**, guardarla en el gestor de contraseñas (o impresa, fuera
   de esta PC), marcar **La guardé en un lugar seguro** y **Cerrar**. La
   app no la guarda. Sin ella, perder esta PC deja el backup sin poder
   abrirse.

Volvé a **Backup** y tocá **Hacer backup ahora**. El estado tiene que
quedar **Al día**, con «subido a S3».

Si también usás el otro ambiente, repetí el certificado de ese ambiente,
la solapa S3, **Agregar esta máquina**, la clave de recuperación y el
backup. La identidad de la PC ya está creada.

## 2. Recuperarse o mudarse de PC

En la PC nueva. La clave privada de la PC anterior no se copia.

1. Instalá FacturadorE (paso 1).
2. En el selector, **Restaurar desde backup**. Si la app ya estaba
   abierta en ese ambiente, cerrala antes: la restauración corre con el
   perfil detenido.
3. Elegí el ambiente y **Continuar**.
4. **Desde S3.** Completá Bucket, Prefijo, Región, CUIT, Access key y
   Secret, y **Continuar**. Si tenés el archivo `seed.age`, **Desde un
   archivo** → **Elegir archivo**.
5. Pegá la clave de recuperación y **Continuar**. Se usa para abrir el
   backup y no se guarda.
6. Si el ambiente ya tenía datos, la pantalla pide escribir
   `Homologación` o `Producción`. Antes se guarda una copia del perfil.
7. **Backup restaurado** muestra el CUIT, el emisor y los puntos de venta,
   y dice que falta el certificado de esta PC. **Abrir Homologación** o
   **Abrir Producción**.
8. Generá y autorizá un certificado nuevo de esta PC, del mismo CUIT,
   con un alias propio (paso [Certificado](#certificado)).
   En la configuración inicial, el CUIT sellado es el del backup. **Instalar
   certificado** con el par de esta PC.
9. La app recupera el registro desde ARCA y muestra cuántos comprobantes
   volvieron y si hay huecos. Si queda «Falta recuperar el registro de
   comprobantes desde ARCA», tocá **Recuperar comprobantes**.

Comprobá en **Diagnóstico → Verificar ARCA** que el registro está al día.
En homologación, emití una factura de prueba (Emitir → Revisar →
Confirmar) y fijate que el detalle tenga CAE. En producción, Verificar
ARCA alcanza: cada factura que emitas es real.

Si la PC vieja sigue existiendo, retirala (paso 4). Hasta retirarla, no
emitas desde las dos.

## 3. Sumar una segunda PC

Cada PC tiene su certificado y su identidad. En WSASS, **Nuevo
Certificado** crea un alias nuevo para el mismo CUIT, y **Crear
Autorización a Servicio** autoriza ese alias a `wsfex` (y a `wscdc`) con
el mismo CUIT representado. **Agregar Certificado a Alias** suma un
certificado al alias que ya existe: para otra PC hace falta un alias
propio, así se puede retirar esa PC sola. En producción, un alias nuevo
en Administración de Certificados Digitales y una relación nueva para ese
computador. El certificado de la primera PC sigue autorizado.

En la PC nueva:

1. Instalá y abrí el ambiente. Desde el engranaje, Configuración →
   **Backup** → **Crear identidad de esta máquina**. **Copiar** la clave
   pública. Podés hacerlo antes de cargar el certificado.
2. Generá y autorizá el certificado de esta PC (alias nuevo, mismo CUIT).
   Dejá `cert.crt` y `cert.key` en esta PC. Cargalos después de restaurar.

En la PC que ya tiene el perfil, y solo en esa:

3. Configuración → **Máquinas con acceso**. Nombre de la PC nueva, la
   clave pública, **Agregar máquina**. Esperá a que el estado vuelva a
   **Al día**, «subido a S3». Si queda **Pendiente**, **Hacer backup
   ahora**.

En la PC nueva:

4. Cerrá FacturadorE. Abrilo de nuevo y **Restaurar desde backup** (paso
   2). En la clave, pegá la de recuperación o tocá **Usar la identidad de
   esta PC**: el backup nuevo ya la incluye.
5. **Abrir** el ambiente e **Instalar certificado** con el par de esta PC.
   Tiene que aparecer **Registro recuperado**.
6. **Diagnóstico → Verificar ARCA.** En homologación, una emisión de
   prueba con CAE. El listado de Comprobantes tiene que incluir lo que ya
   estaba autorizado.

Si habías instalado el certificado antes de restaurar, la configuración
inicial ofrece **Recuperar comprobantes**: es el mismo cierre del
registro.

## 4. Retirar una PC

En ARCA, sacá solo el certificado de esa PC:

- Homologación: WSASS → **Eliminar Autorización a Servicio**, para el
  alias de esa PC y el servicio `wsfex` (y `wscdc` si lo tenía).
- Producción: en el Administrador de Relaciones, eliminar la relación de
  ese computador con Facturación Electrónica de Exportación (y con
  Constatación de Comprobantes). En Administración de Certificados
  Digitales, revocar ese certificado.

En la PC que se queda, Configuración → **Máquinas con acceso** →
**Quitar** en la fila de la PC que sale, y confirmá. Dejá la fila
**Clave de recuperación**. El backup se actualiza solo; si el estado queda
**Pendiente**, **Hacer backup ahora** hasta ver **Al día**, «subido a S3».

A partir de ese backup, la PC retirada no puede abrirlo. Las versiones
viejas del bucket siguen pudiendo abrirse con la clave que tenían.

## 5. Una sola PC a la vez

Una PC emite y una PC toca la lista de máquinas. Cerrá FacturadorE en la
otra. La lista de la PC en la que editás reemplaza la del bucket en el
próximo backup.

ARCA numera los comprobantes. Si la otra PC se atrasó, Diagnóstico y la
revisión lo dicen y no dejan emitir hasta sincronizar. No fuerces una
emisión en producción con el registro atrás.
