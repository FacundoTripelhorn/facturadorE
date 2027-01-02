# Diseño: API para emisión de Factura E (exportación) en ARCA

> Este documento nació como plan de un spike y quedó como **documento de diseño del producto**. El objetivo del spike se cumplió el 2026-07-03: CAE válido para una Factura E en homologación con el flujo completo automatizado (auth WSAA → autorización WSFEX → persistencia → PDF con QR). Las menciones a "spike" en el texto son históricas; las decisiones siguen vigentes.

**Objetivo:** autorizar comprobantes tipo E reales contra ARCA (ex AFIP) desde una API propia, como Responsable Inscripto, reemplazando la emisión manual por Comprobantes en Línea. Producción es un cambio de configuración + trámite de certificado, no de código.

---

## 0. Flujo real del usuario (el problema a resolver)

Flujo actual, manual, ~1 vez por semana:

1. Genera un invoice en **Deel**.
2. Lo registra a mano en una planilla/registro personal.
3. Al cobrar (la semana siguiente), entra a **Comprobantes en Línea** de ARCA y genera la Factura E de exportación ese mismo día.
4. Descarga el PDF del comprobante y lo registra a mano en el mismo registro.

Lo que la app reemplaza: **pasos 3 y 4 completos**. Flujo objetivo: el día del cobro, abrir la app → form precargado con el cliente default → ingresar monto (y poco más) → un click → CAE + PDF descargable + registro persistido.

Implicancias de diseño que salen del flujo real:

- **La fecha de emisión es la fecha de cobro.** La cotización de la moneda debe ser la de ARCA para ese día (`FEXGetPARAM_Ctz`), traída automáticamente por el form, no ingresada a mano.
- **Campo `Fecha_pago`:** obligatorio para exportación de servicios y confirmado en el comprobante real, donde **difiere de la fecha de emisión** (cobro al día siguiente). Default del form = fecha_cbte, siempre editable.
- **El registro manual (pasos 2 y 4) desaparece:** la app ES el registro. El listado con estado, CAE y PDF descargable reemplaza la anotación a mano.
- **Deel (pasos 1–2) queda fuera de alcance:** el monto se ingresa a mano. El PDF de Deel es parseable a futuro, pero no justifica complejidad ahora.
- **Numeración al pasar a producción:** el punto de venta webservice nuevo arranca en 0001-00000001. Las facturas históricas de Comprobantes en Línea viven en otro punto de venta; tener dos series es normal y esperado, no se migran ni se mezclan.

**Paridad con Comprobantes en Línea:** se analizó una Factura E real autorizada por exportación de servicios. El mapeo campo por campo y el layout objetivo del PDF salen de ahí (ver §0.1). Los datos reales (CUIT emisor, domicilios, cliente) NO van en este documento ni en el repo: viven en la configuración local / seed de la DB.

### 0.1 Mapeo del comprobante real → FEXAuthorize

Estructura observada en el comprobante de ejemplo (valores anonimizados):

| Campo del comprobante | Campo WSFEX | Observación para la app |
|---|---|---|
| Tipo E, Cód. 19 | `Cbte_Tipo = 19` | Fijo para factura; 21 NC / 20 ND a futuro |
| Compr. Nro `PPPPP-NNNNNNNN` | `Punto_vta` + `Cbte_nro` | El PV actual es de Comprobantes en Línea; el del WS será uno nuevo (serie nueva desde 1) |
| Fecha de Emisión | `Fecha_cbte` (AAAAMMDD) | Default: hoy (día del cobro) |
| Fecha de Pago | `Fecha_pago` | **Confirmado presente y puede diferir de la emisión** (en el ejemplo es el día siguiente). Default = fecha_cbte, editable |
| Cliente (razón social) | `Cliente` | De la entidad `clients` |
| Domicilio cliente | `Domicilio_cliente` | Snapshot al autorizar |
| CUIT País (genérico por país de destino y tipo de persona) | `Cuit_pais_cliente` | De tabla `FEXGetPARAM_DST_CUIT` (genérico por país+tipo de persona, no es dato sensible) |
| ID Impositivo | `Id_impositivo` | Tax ID del cliente en su país (RUT en el ejemplo) |
| Destino del comprobante | `Dst_cmp` | Código ARCA de país (`FEXGetPARAM_DST_pais`) |
| Divisa USD | `Moneda_Id = "DOL"` | |
| Tipo de Cambio | `Moneda_ctz` | Cotización ARCA del día; **se informa y se imprime aunque el total esté en USD** |
| Forma de Pago ("WIRE TRANSFER") | `Forma_pago` | Texto libre; default del cliente |
| Incoterms | `Incoterms` | **Vacío en servicios** — el form lo oculta para tipo_expo=2 |
| Ítem único: código `0001`, descripción del servicio, cant. `1,000000`, U.Medida "unidades", precio unit. = total | `Items[]`: `Pro_codigo`, `Pro_ds`, `Pro_qty=1`, `Pro_umed=7` (unidades), `Pro_precio_uni`, `Pro_total_item` | Patrón real: 1 línea, qty 1, precio = importe total. El form puede reducirse a descripción (default del cliente) + monto |
| Importe Total | `Imp_total` | = suma de ítems; validar en dominio. Formato de cada importe (enteros + decimales del manual WSFEX V3.1.1, p.ej. `Imp_total` 13+2, `Moneda_ctz` 4+6, `Pro_qty`/`Pro_precio_uni` 12+6) validado al crear el borrador y otra vez antes de serializar: `facturador/arca/amounts.py` |
| Leyenda "IVA EXENTO OPERACIÓN DE EXPORTACIÓN", IIBB, inicio de actividades | — (no viajan a ARCA) | Datos del emisor para el PDF: snapshot inmutable en la factura al crear el borrador; la página Configuración edita la entidad `emisores` viva, no el historial |
| CAE + Fecha Vto. CAE + QR | respuesta de `FEXAuthorize` | Al PDF junto con QR RG 4892 |

Consecuencia para el frontend: el caso feliz semanal se reduce a **3 campos: monto, fecha de pago (default hoy) y descripción (default precargado)**. Todo lo demás sale del cliente default + cotización automática.

**Importes en la UI:** formato argentino, coma decimal y punto de miles (`1.500,50`), tanto al tipear como al mostrar (`facturador/web/numeros.py`). Un punto como separador decimal (`1500.50`) se rechaza con un mensaje en vez de interpretarse: leer mal el separador multiplica el importe. La API JSON, la DB y ARCA siguen con punto decimal; el PDF usa coma decimal sin separador de miles, como el comprobante real.

**Layout impreso del comprobante real** (replicado en `facturador/pdf/render.py`, renderer v1 con fpdf2; posiciones verificadas contra el PDF de Comprobantes en Línea):

- **Cabecera** partida al medio por la caja `E / COD. 19`. Izquierda: razón social en grande y los rótulos `Razón Social:`, `Domicilio Comercial:`, `Condición frente al IVA:`. Derecha: `FACTURA DE EXPORTACIÓN`, `Compr. Nro:` (con "r", número completo `PPPPP-NNNNNNNN`), `Fecha de Emisión:`, `CUIT:`, `Ingresos Brutos:` (texto literal de la condición, p.ej. "Exento" — nunca el CUIT como reemplazo), `Fecha de Inicio de Actividades:` (DD/MM/AAAA) y la leyenda `IVA EXENTO OPERACIÓN DE EXPORTACIÓN` cerrando la columna. La leyenda NO es una banda centrada después de los ítems.
- **Receptor**: `Señor(es):` y `Domicilio:` comparten fila; `CUIT País:` (con la descripción del cache de params entre paréntesis) e `ID Impositivo:` a línea completa debajo.
- **Operación**: `Divisa:` (código display + descripción) con `Destino del Comprobante:` apilado debajo; después una fila de tres columnas `Forma de Pago: | Fecha de Pago: | Incoterms:` (Incoterms se imprime aunque esté vacío). La cotización NO va en este bloque.
- **Ítems**: columnas `Ítem | Descripción | Cantidad | Precio Unit. (USD) | Total por ítem (USD)` — U. Medida no es columna: va como segunda línea bajo la cantidad (`U. Medida: unidades`). La columna Ítem lleva el ordinal de 4 dígitos y la descripción va con el código adelante (`0001 - …`). Recuadro solo en la fila de encabezado; el comprobante casi no tiene marcos (tampoco marco exterior de página).
- **Totales anclados al pie de la página** (la zona de ítems se estira): `Tipo de Cambio:` (el único número con punto decimal, 6 decimales) junto a `Divisa:` repetida, y debajo `Importe Total: USD n,nn`. Resto de números: coma decimal, 6 decimales en cantidades/precios unitarios y 2 en importes.
- **Pie**: QR RG 4892 abajo a la izquierda, logo de ARCA + `Comprobante Autorizado` al lado (el logo está pendiente), `CAE N°:` y `Fecha de Vto. de CAE:` a la derecha, y el descargo estándar en letra chica.
- El PDF real sale en **tirada de tres copias** (ORIGINAL / DUPLICADO / COPIA, rótulo en caja arriba al centro); nuestro render es de una sola copia.

---

## 1. Contexto de dominio (leer antes de codear)

### 1.1 Qué web service corresponde

- La Factura E (exportación) **NO** se emite por WSFEv1 (el servicio "común" de facturas A/B/C). Se emite por **WSFEX / WSFEXv1**, el web service específico de exportación.
- Tipos de comprobante relevantes (tabla dinámica de ARCA, verificar con `FEXGetPARAM_Cbte_Tipo`):
  - `19` = Factura E
  - `20` = Nota de Débito E
  - `21` = Nota de Crédito E
- WSFEX exige más datos que WSFEv1: ítems obligatorios, moneda + cotización, país de destino, CUIT país destino, Incoterms, forma de pago, tipo de exportación (1=bienes, 2=servicios, 4=otros), idioma del comprobante, permisos de embarque (si aplica a bienes).

### 1.2 Autenticación: WSAA

Todos los WS de negocio de ARCA requieren primero un **Ticket de Acceso (TA)** emitido por el WSAA:

1. Generar un `LoginTicketRequest.xml` (TRA) con `service=wsfex`, `generationTime`, `expirationTime`, `uniqueId`.
2. Firmarlo como **CMS/PKCS#7** con el certificado X.509 + clave privada del contribuyente.
3. Codificar en Base64 y enviarlo al método SOAP `LoginCms` del WSAA.
4. La respuesta trae `token` + `sign`, válidos ~12 horas. **Cachear el TA** y renovar solo al vencer; ARCA rechaza pedidos de TA nuevos si ya hay uno vigente ("El CEE ya posee un TA válido").
5. El reloj del servidor debe estar sincronizado (NTP contra `time.afip.gov.ar`); el clock skew es la causa #1 de errores de WSAA.

Cada llamada a WSFEX lleva un bloque `Auth { Token, Sign, Cuit }`.

### 1.3 Endpoints

| Servicio | Homologación | Producción |
|---|---|---|
| WSAA | `https://wsaahomo.afip.gov.ar/ws/services/LoginCms` | `https://wsaa.afip.gov.ar/ws/services/LoginCms` |
| WSFEXv1 | `https://wswhomo.afip.gov.ar/wsfexv1/service.asmx` (WSDL: `?WSDL`) | `https://servicios1.afip.gov.ar/wsfexv1/service.asmx` |

Notas:
- Son servicios ASMX (.NET legacy), SOAP 1.1/1.2. El WSDL a veces cambia; no vale la pena generar clientes estáticos, conviene un cliente SOAP dinámico o requests XML armados a mano.
- Certificados de homologación NO deberían funcionar en producción y viceversa, pero hubo casos históricos de cruce: **validar por config que el par (cert, URL) sea consistente** y loguear el ambiente en cada CAE emitido.

### 1.4 Trámites previos (bloqueantes, hacer en paralelo al código)

**Para homologación:**
1. Con clave fiscal, entrar a **WSASS** ("Autoservicio de Acceso a APIs de Homologación").
2. Generar clave privada + CSR con OpenSSL:
   ```
   openssl genrsa -out privada.key 2048
   openssl req -new -key privada.key -subj "/C=AR/O=MiEmpresa/CN=facturador/serialNumber=CUIT 20XXXXXXXXX" -out pedido.csr
   ```
3. Subir el CSR en WSASS, descargar el certificado, y **autorizar el certificado al servicio `wsfex`** dentro de WSASS.

**Para producción (después del spike):**
1. Servicio "Administración de Certificados Digitales" en el portal ARCA: crear alias, subir CSR, descargar certificado.
2. En "Administrador de Relaciones de Clave Fiscal": asociar el computador fiscal al servicio **"Facturación Electrónica de Exportación"** (es un servicio distinto al de facturación nacional — si solo se asocia el nacional, WSFEX rechaza).
3. **Punto de venta exclusivo para exportación**: en "Administración de Puntos de Venta y Domicilios", crear un punto de venta nuevo con sistema **"RECE para aplicativos y web services"** (opción para Responsable Inscripto). ARCA exige un punto de venta dedicado a exportación webservice; no se puede reusar el de comprobantes en línea.
4. Empadronamiento en "Regímenes de facturación y registración (REAR/RECE/RFI)" → RECE si corresponde.

En homologación el punto de venta es libre (usar p.ej. `1`), pero la numeración es secuencial igual: siempre consultar `FEXGetLast_CMP` antes de autorizar.

### 1.5 Particularidades de WSFEX que condicionan el diseño

- **Tablas dinámicas de parámetros:** monedas (`FEXGetPARAM_MON`), países (`FEXGetPARAM_DST_pais`), CUITs de países (`FEXGetPARAM_DST_CUIT`), unidades de medida (`FEXGetPARAM_UMed`), idiomas, Incoterms, tipos de exportación, tipos de comprobante. Tienen vigencia desde/hasta y pueden cambiar → cachearlas localmente con TTL (p.ej. 24 h) y exponerlas por la API.
- **Cotización de moneda:** para facturas en moneda extranjera hay que informar `Moneda_ctz`. Existe `FEXGetPARAM_Ctz` (cotización del día) y `FEXGetPARAM_MonConCotizacion` (cotización ADUANA por fecha). Regla general: usar la cotización que devuelve ARCA para la fecha, no una propia.
- **Id secuencial + reproceso:** `FEXAuthorize` recibe un `Id` (int64) provisto por el cliente. `FEXGetLast_ID` devuelve el último usado. Si un request con el mismo `Id` y los mismos datos se reintenta, ARCA lo trata como reproceso (devuelve el mismo CAE) → esto es la base de la **idempotencia**; persistir el `Id` antes de llamar.
- **Recuperación ante timeout:** si la conexión se corta después de enviar, consultar `FEXGetCMP` (por tipo, punto de venta y número) para saber si se autorizó, antes de reintentar.
- **Eventos:** las respuestas pueden incluir bloques `Events` (mantenimientos, avisos normativos). Se loguean siempre y nunca son error. Los de la última respuesta de WSFEX quedan en `data/arca-events.json` del perfil; el código `0` es "sin novedades" y no se muestra. Cada aviso (código + texto) guarda cuándo se vio por primera vez y si se marcó como leído. Los no leídos se muestran como aviso azul arriba de toda la UI y suman al contador de la campana del header; "Marcar como leído" (`POST /ui/avisos-arca/{id}/leido`) los saca del banner y quedan en el desplegable de la campana. ARCA no informa severidad, así que todo aviso nuevo va al banner. Cuando ARCA deja de mandar un aviso desaparece de ambos lados junto con su estado de leído: si vuelve, es nuevo; si cambia el texto con el mismo código, también. El estado es por perfil (homologación y producción no lo comparten). Las `Motivos_Obs` de una autorización se ven en el detalle del comprobante (panel amarillo: el CAE es válido igual); un rechazo sin CAE muestra `Resultado` y `Motivos_Obs` en el error.
- **RG 5616 (condición IVA del receptor):** modifica la RG 4291 (WSFEv1, WSMTXCA, WSCT); no alcanza a WSFEX. El manual WSFEX vigente (V3.1.1, 18-08-2025) no tiene ese campo; lo único de RG 5616 que llegó a WSFEX es `CanMisMonExt` (opcional, no se usa). Revisar si ARCA publica un manual WSFEX nuevo o manda `Events` sobre el tema.
- **QR (RG 4892):** el PDF del comprobante debe incluir el código QR con el JSON base64 estándar (ver, cuit, ptoVta, tipoCmp, nroCmp, importe, moneda, ctz, tipoCodAut=E ... apunta a `https://www.afip.gob.ar/fe/qr/`).

---

## 2. Arquitectura propuesta

```
┌────────────┐     HTTPS/JSON      ┌──────────────────────────────┐
│  Frontend   │ ──────────────────▶ │  API (Python, FastAPI)       │
│ (Jinja+HTMX)│                     │                              │
└────────────┘                     │  ┌────────────────────────┐  │
                                   │  │ InvoiceService         │  │
                                   │  │  - validación dominio  │  │
                                   │  │  - numeración/idempot. │  │
                                   │  └───────┬────────────────┘  │
                                   │  ┌───────▼────────────────┐  │
                                   │  │ ArcaClient             │  │
                                   │  │  - WsaaAuth (TA cache) │  │
                                   │  │  - WsfexClient (SOAP)  │  │
                                   │  │  - ParamCache          │  │
                                   │  └───────┬────────────────┘  │
                                   └──────────┼───────────────────┘
                                              │ SOAP/HTTPS
                              ┌───────────────▼───────────────┐
                              │  ARCA: WSAA + WSFEXv1         │
                              └───────────────────────────────┘
                                   │
                              ┌────▼─────┐   ┌──────────────┐
                              │ SQLite   │   │ PDF renderer │
                              │ (Postgres│   │ (fpdf2 +     │
                              │ si crece)│   │  QR RG4892)  │
                              │          │   │              │
                              └──────────┘   └──────────────┘
```

### 2.1 Stack (DECIDIDO: Python de punta a punta)

- **API:** FastAPI + Pydantic (validación de dominio) + SQLite. Un solo proceso, sin colas ni workers: el volumen es ~1 factura/semana.
- **Cliente ARCA:** implementación propia (`ArcaClient`) con `httpx` y XML SOAP armado con templates (los requests de WSFEX son pocos y estables; no generar clientes desde el WSDL). Alternativa aceptable si se traba: `zeep` como cliente SOAP dinámico.
- **Firma CMS (WSAA):** librería `cryptography` → `pkcs7.PKCS7SignatureBuilder` (firma nativa, sin subprocesos de openssl).
- **PDF:** `fpdf2` (Python puro, sin browser ni subprocesos; reemplaza a
  Playwright Chromium, que a su vez reemplazó a WeasyPrint) + `qrcode`
  para el QR RG 4892. El layout v1 se dibuja en código (`facturador/pdf/render.py`)
  con Liberation Sans embebida (SIL OFL, UTF-8). Una sola página A4: si el
  contenido no entra, `PdfLayoutError` (409) en lugar de recortar.
- **Frontend:** Jinja2 + HTMX servido por la misma app FastAPI. Cero build tooling de JS; si a futuro se quiere SPA, la API JSON ya existe.
- **DB:** SQLite alcanza incluso más allá del spike dado el volumen; migrar a Postgres solo si aparece multiusuario real. La app es el único registro y fuente de verdad local; no se sincroniza con herramientas externas. El esquema (siempre bajo un perfil) se versiona con migraciones transaccionales (`facturador.storage.migrations`): al conectar se aplica lo pendiente, un fallo hace rollback y bloquea el arranque, y cada conexión habilita `PRAGMA foreign_keys=ON`. La baseline es el esquema de perfiles aislados.
- **Secretos:** cert + key nunca en el repo. Variables de entorno o archivo montado con permisos 400; la key privada es equivalente a la firma fiscal de la empresa.

### 2.1.1 pyafipws como referencia: checklist de paridad de seguridad

Estrategia: **no depender de `pyafipws`** (codebase legacy, GPL v3) pero usarla como oráculo de comportamiento. Al escribir el cliente propio, verificar explícitamente que NO se pierda ninguna de estas protecciones que la librería ya resuelve. Esto es parte del "definition of done" del `ArcaClient`:

1. **Consistencia ambiente/certificado:** pyafipws advierte que hubo casos reales de CAE de homologación emitidos contra certificados cruzados. Replicar su mitigación: cada proceso backend arranca con **exactamente un ambiente inmutable** (perfil aislado); URLs y paths de cert salen del mismo perfil — imposible mezclar por construcción. Además, registrar el ambiente en cada comprobante y verificar el CAE emitido (ver punto 6).
2. **Validación del TA recibido:** parsear y validar `expirationTime` del ticket antes de usarlo/cachearlo; no asumir las 12 h. Rechazar TAs con `destination`/`service` que no sean `wsfex`.
3. **Reproceso seguro:** al reintentar un `FEXAuthorize` con el mismo `Id`, pyafipws compara que la respuesta corresponda a los mismos datos enviados (monto, tipo, punto de venta) antes de aceptar el CAE como propio. Replicar: nunca aceptar ciegamente un CAE de reproceso sin verificar contra el request persistido.
4. **XML injection/escaping:** todos los campos de texto libre (razón social, descripción de ítems, observaciones, domicilio) deben escaparse al armar el XML. Con templates a mano este es EL riesgo nuevo que pyafipws no tenía (usa serialización). Usar siempre el serializador de la lib XML, jamás f-strings/concatenación para valores.
5. **TLS:** verificación de certificados del servidor SIEMPRE activa en `httpx`
   (nunca `verify=False` — es el vector exacto para robar el token fiscal).
   **Excepción documentada:** el WSFEX de producción
   (`servicios1.afip.gov.ar`) negocia DHE con DH de 1024 bits, que OpenSSL 3
   rechaza con `DH_KEY_TOO_SMALL`. Solo en **Producción** y solo para el
   cliente WSFEX se usa un `SSLContext` derivado de
   `ssl.create_default_context()` con SECLEVEL=1 (misma política de cifrados
   del default de Python; no se cambia a `DEFAULT`), manteniendo la
   verificación del certificado. Homologación y WSAA (ambos ambientes)
   siguen en el default de httpx/OpenSSL — no hace falta acomodarlos.
6. **Verificación post-emisión:** tras autorizar, `FEXGetCMP` compara CAE +
   importe + número (idempotencia / recovery — no es constatación del portal).
   **WSCDC:** menú propio «Constatación de CAE» + botón **Constatar**
   (nunca auto tras `FEXAuthorize` / `FEXGetCMP`). Request con CUIT emisor,
   CAE, fecha, tipo 19, PV, nro, importe en moneda original, receptor tipo
   **80** + `cuit_pais_cliente` (CUIT país, no el tax ID extranjero). El
   selector cubre dos modos: comprobante del registro local
   (prefill desde el snapshot) u **«Otro comprobante (externo)…»**, donde el
   operador tipea los mismos campos del portal para una Factura E no emitida
   por la app (p.ej. Comprobantes en Línea u otro PV; el CUIT emisor sale del
   certificado del perfil). TA WSAA
   con `service=wscdc` y cache aparte de `wsfex`. Portal ARCA sigue como
   respaldo si el servicio no está asociado o no responde.
7. **WSDL/cache desactualizado:** pyafipws documenta fallos por WSDL cacheado viejo (campos nuevos rechazados, ej. RG 5616). Al usar templates propios esto se transforma en: versionar los templates y tener contract tests contra homologación en CI que fallen ruidosamente si ARCA cambió el esquema.
8. **Clock sync:** generación del TRA con ventana amplia (gen -10 min / exp +10 min) y NTP contra `time.afip.gov.ar`, como documenta el manual WSAA.
9. **Manejo de la clave privada:** pyafipws soporta passphrase en la key; acá se DECIDIÓ no usarla (la app es local y sin operador que la tipee: la protegen los permisos 400 y el home local). La clave **no** viaja en el seed de backup; cada máquina tiene su propio par. Nunca loguear ni el CMS firmado ni el token/sign del TA (tratarlos como credenciales en los logs — redactar).

### 2.2 Modelo de datos (mínimo)

```
clients
  id (uuid, pk)
  razon_social (text)
  domicilio (text)
  pais_dst (int)                  -- código ARCA de país
  cuit_pais (bigint)              -- de FEXGetPARAM_DST_CUIT
  id_impositivo (text)            -- tax id del cliente en su país
  moneda_default (text), incoterms_default (text), idioma_default (int)
  cuenta_recaudadora (text, null) -- plataforma por la que paga; precarga la orden de pago
  is_default (bool)               -- cliente habitual, precargado en el form
  created_at, updated_at

invoices
  id (uuid, pk)
  emisor_id (fk → emisores, nullable)  -- trazabilidad; NO es fuente del PDF
  client_id (fk → clients, nullable)   -- referencia; los datos se snapshotean abajo
  arca_id (bigint, unique)        -- Id secuencial enviado a FEXAuthorize
  cbte_tipo (int)                 -- 19/20/21
  punto_venta (int)
  cbte_nro (bigint, null hasta autorizar)
  status (draft | submitting | authorized | rejected | unknown)
  source ('wsfex' | 'imported')  -- solo wsfex es autoritativo para numeración/emisión
  fecha_cbte (date)
  tipo_expo (int)                 -- 1 bienes / 2 servicios / 4 otros
  permiso_existente ('S'|'N'|'')
  dst_cmp (int)                   -- país destino
  dst_cmp_ds (text)               -- descripción país al crear (PDF no relee arca_params)
  cliente (text), cuit_pais_cliente (bigint), cuit_pais_cliente_ds (text)
  domicilio_cliente (text)
  id_impositivo (text)
  moneda_id (text), moneda_ds (text), moneda_ctz (numeric)
  incoterms (text), incoterms_ds (text)
  forma_pago (text)
  idioma_cbte (int)
  imp_total (numeric)
  obs (text)
  cae (text, null), cae_fch_vto (date, null)
  raw_request (jsonb), raw_response (jsonb)   -- auditoría completa
  cuit_emisor (text)              -- CUIT fiscal del perfil al crear
  emisor_razon_social, emisor_domicilio, emisor_condicion_iva,
  emisor_iibb, emisor_inicio_actividades  -- snapshot del emisor al crear el borrador
  pdf_render_version (int)        -- contrato de render PDF (el registry despacha por versión)
  environment ('homo'|'prod')
  created_at, updated_at

invoice_items
  id, invoice_id (fk)
  pro_codigo, pro_ds, pro_qty, pro_umed, pro_umed_ds, pro_precio_uni, pro_total_item

arca_params (cache de tablas dinámicas)
  kind (moneda|pais|umed|incoterms|cbte_tipo|idioma|cuit_pais|tipo_expo)
  code, description, valid_from, valid_to, fetched_at
```

`status = unknown` es clave: se setea cuando hubo timeout post-envío y todavía no reconciliamos con `FEXGetCMP`.

### 2.3 API REST (contrato mínimo)

```
POST   /invoices                  -- crea draft, valida dominio
POST   /invoices/:id/authorize    -- ejecuta FEXAuthorize (idempotente)
GET    /invoices/arca             -- peek de solo lectura del registro ARCA
                                   -- (FEXGetLast_CMP + FEXGetCMP; no escribe local)
GET    /invoices/:id              -- estado + CAE
GET    /invoices/:id/pdf          -- PDF con QR (fase 2)
GET    /invoices                  -- listado paginado (registro local)
GET    /clients                   -- listado (incluye flag de cliente default)
POST   /clients                   -- alta
PUT    /clients/:id               -- edición (no afecta facturas ya autorizadas)
GET    /params/:kind              -- monedas, países, incoterms, etc. (del cache)
GET    /params/currency/:id/rate?date=YYYYMMDD  -- cotización ARCA
GET    /health/arca               -- FEXDummy (estado app/db/auth de ARCA)
```

Reglas de `authorize`:
1. Tomar lock sobre la invoice (evitar doble submit).
2. `FEXGetLast_ID` → asignar `arca_id = last + 1` si no tiene; `FEXGetLast_CMP(pto_vta, cbte_tipo)` → `cbte_nro = last + 1`.
3. Persistir `status=submitting` + request completo **antes** de llamar.
4. Llamar `FEXAuthorize`. Éxito → guardar CAE, vencimiento, `status=authorized`. Rechazo → `status=rejected` + errores/observaciones. Timeout → `status=unknown` y job de reconciliación con `FEXGetCMP`.
5. Reintento sobre `unknown`/`submitting` reutiliza el mismo `arca_id` y datos idénticos (reproceso ARCA devuelve el mismo CAE).

### 2.4 Frontend (deliberadamente mínimo)

Jinja2 + HTMX servido por la misma app FastAPI: formulario de factura con selects poblados desde `/params/*` y el cliente default precargado, listado de comprobantes con estado/CAE, botón de descarga de PDF. Nada más en el spike.

El listado de `/comprobantes` muestra 10 comprobantes por página por defecto (se puede elegir 10, 25 o 50), los más nuevos primero, y anterior/siguiente conservan la solapa de estado (`?estado=`) y el tamaño de página (`?limit=`). Un tamaño fuera de esos tres vuelve a 10. El total de cada solapa sale de `count_invoices_by_status`.

**Orden de pago del banco.** Para ingresar al país un cobro, el banco pide dos PDFs: las Facturas E que se liquidan y los invoices de la cuenta recaudadora (la plataforma por la que paga el cliente). La orden se arma desde la opción **Orden de pago** del menú principal (`/orden-de-pago/nueva`), en dos pasos: primero se elige el **cliente** en un selector y después se tildan sus facturas autorizadas. Elegir primero el cliente hace que la pantalla no pueda mezclar clientes; Comprobantes es solo de consulta y no tiene casillas. El `cliente` de la URL es entrada no confiable: solo vale si es el id de un cliente existente, y si no la pantalla pide elegir de nuevo con un mensaje fijo (no lo repite ni lo usa como destino de una redirección). Las facturas del cliente son las que llevan su `client_id` más las reconstruidas desde ARCA, que no lo tienen y cuentan como suyas si su receptor coincide en el snapshot (CUIT país + ID impositivo, o el nombre). **Armar orden de pago** abre `/orden-de-pago`: lista las facturas con su suma (para chequear contra el monto de la orden), un enlace para volver a la pantalla con esas mismas facturas marcadas, y dos descargas independientes.

- **Facturas E** → `e_invoices_12_13_14.pdf`: números sin punto de venta, ascendentes; el PDF une las facturas en ese orden con el mismo render y cache que la descarga individual.
- **Invoices de la recaudadora** → `{cuenta}_invoices_42_43.pdf`: se unen en el orden en que se subieron. Cada PDF necesita su número (se precarga con el primer grupo de dígitos del nombre del archivo) y la cuenta un nombre, que se normaliza a minúsculas sin espacios ni caracteres raros. Se precarga desde el cliente y se puede cambiar para esa orden sin tocar el cliente.

El backend repite todas las validaciones (solo autorizadas, un solo cliente: `mismo_cliente` rechaza un pedido armado a mano con facturas de clientes distintos, número en cada PDF, cuenta presente). Solo acepta archivos que empiezan con `%PDF`; uno encriptado o ilegible da un error que nombra el archivo. **Nada de lo subido se guarda**: se procesa en memoria y se descarta. El parser multipart no pasa nada a disco: `facturador/server/upload_limit.py` rechaza con 413, antes de leerlo, un pedido de más de 30 MB y sube el umbral de memoria del parser a ese mismo tope. La unión usa `pypdf` (Python puro, BSD): fpdf2 no puede abrir PDFs existentes, y pikepdf (binding nativo de qpdf) y PyMuPDF (AGPL, binario grande) se descartaron. No hay historial de órdenes; lo único persistido es `clients.cuenta_recaudadora`, que viaja en el seed con el cliente default.

### 2.5 Infraestructura y despliegue

**Decisión: la app corre en la máquina local del usuario, accesible solo por `localhost`. No hay servidor público.**

Fundamento: el uso es 1 emisión/semana, un solo usuario, desde su propia computadora. Publicar la app en internet agregaría todo lo que NO queremos: gestión de TLS, capa de autenticación, superficie de ataque sobre un servicio que custodia la clave fiscal, y costo/operación de un VPS (un servicio externo más). Con `localhost` la única conexión de red es **saliente** hacia ARCA — la app no escucha para nadie más. Esto elimina de raíz clases enteras de riesgo.

**Ambientes (DECIDIDO):** una sola app FacturadorE con dos opciones de negocio (**Homologación** / **Producción**). El launcher elige el ambiente; cada uno mapea a un **perfil interno oculto** (app-data del SO) con su propia SQLite, certificados, PDFs, caches WSAA/params, logs, onboarding y backups. Un proceso backend = un ambiente inmutable + un perfil. Cambiar de ambiente **detiene** el backend y arranca otro; **no hay hot switching**. **Un CUIT fiscal por perfil**: se deriva del certificado validado, se sella en `settings.fiscal_cuit`, se usa en toda llamada ARCA, se snapshotéa en `invoices.cuit_emisor`, y un cert o config de emisor con otro CUIT se rechaza (cambiar de contribuyente = perfil nuevo o reset; sin migración automática). Las rutas de perfil no se exponen en la UI normal.

**Contrato de ambientes.** Esta es la fuente única del contrato; si otro documento lo contradice, vale esta sección.

1. El launcher ofrece Homologación y Producción como elecciones de negocio; no expone perfiles, directorios, Docker ni variables de entorno.
2. Cada ambiente mapea a un perfil interno oculto, resuelto desde el directorio de datos de aplicación del sistema operativo.
3. Un proceso backend = un ambiente inmutable + un perfil, fijados antes de construir FastAPI, SQLite y los clientes ARCA.
4. Cambiar de ambiente **detiene** el backend actual y **arranca** uno nuevo (reinicio orquestado por el launcher).
5. No hay hot switching de clientes ARCA, certificados, base de datos ni ambiente dentro de un backend corriendo.
6. Cada perfil es dueño exclusivo de su SQLite, certificados, cache de PDFs, cache de TA del WSAA, cache de parámetros de ARCA, logs, estado de onboarding y backups.
7. Un CUIT fiscal por perfil (el del certificado): sello en `settings.fiscal_cuit`, snapshot en `invoices.cuit_emisor`, y rechazo de certificados o configuración de emisor con otro CUIT.
8. El ambiente activo está siempre visible en la app (badge, título, health y diagnóstico).

Alternativas descartadas, para no volver a decidirlas:

- **Hot switching en proceso.** Exige invalidar de forma atómica TA cache, cache de parámetros, numeración, PDFs y estado de UI; un solo olvido cruza homologación con producción. Un reinicio cuesta segundos para ~1 factura por semana.
- **Ambiente por configuración compartida** (`ARCA_ENV` en un `.env` común y un `secrets/` con ambos pares): mantiene los dos mundos en el mismo home y hace de editar un archivo el mecanismo de cambio.
- **Ambiente como atributo de cada emisor en una sola DB:** mezcla filas de los dos ambientes y obliga a filtrar en cada consulta. `invoices.environment` queda solo como dato de auditoría, validado contra el perfil corriente.

```mermaid
flowchart TB
  USER["Usuario"] --> CHOICE

  subgraph launcher["Launcher FacturadorE"]
    CHOICE{"Elegir ambiente<br/>(lenguaje de negocio)"}
    SUP["Supervisor de proceso<br/>start · stop · readiness"]
    CHOICE -->|"Homologación"| SUP
    CHOICE -->|"Producción"| SUP
  end

  SUP -->|"arranca UN backend con el perfil<br/>del ambiente elegido, inmutable"| APP

  subgraph backend["Proceso backend (uvicorn) — ambiente fijo de por vida"]
    APP["FastAPI + InvoiceService<br/>badge de ambiente visible"]
  end

  subgraph profiles["Perfiles internos ocultos (app-data del SO) — 1 CUIT cada uno"]
    SEL["Perfil del ambiente ELEGIDO<br/>(homologación o producción)<br/>SQLite · certs · PDFs<br/>TA cache · params cache<br/>logs · onboarding · backups"]
    OTHER["Perfil del OTRO ambiente<br/>(mismo contenido, intacto)"]
  end

  APP -->|"lee/escribe SOLO su perfil"| SEL
  APP -.-x|"nunca"| OTHER
  APP -->|"HTTPS saliente<br/>(URLs derivadas del ambiente elegido)"| ARCA["ARCA WSAA + WSFEX<br/>homo o prod, según perfil"]
```

Cambio de ambiente (siempre por reinicio):

```mermaid
sequenceDiagram
  actor U as Usuario
  participant L as Launcher
  participant BH as Backend (perfil homo)
  participant BP as Backend (perfil prod)

  U->>BH: "Cambiar ambiente"
  BH->>L: pedir reinicio con otro ambiente
  L->>BH: stop limpio
  BH-->>L: proceso terminado
  L->>BP: start con perfil producción
  BP-->>L: ready (health check)
  L->>U: reabrir la app (badge: Producción)
```

Componentes:

- **Launcher (experiencia de app de escritorio):** `python -m facturador.launcher` muestra Homologación/Producción, resuelve el perfil oculto, supervisa el proceso hijo (`python -m facturador`), espera `GET /health` y abre la UI en una **ventana nativa** vía [pywebview](https://pywebview.flowrl.com/) (WebView2 en Windows, WebKit en macOS) apuntando a `http://127.0.0.1:<port>/`. El título incluye el producto y el ambiente (`FacturadorE — Homologación` / `Producción`). Cerrar la ventana detiene el backend supervisado; `--no-browser` salta la UI (automatización / agents). Si el webview no puede arrancar (p.ej. WebView2 ausente en Windows), se cae al navegador del sistema: el motivo queda en el log y, antes de abrir el navegador, una ventana de aviso del launcher (`facturador/launcher/fallback_window.py`) lo explica y ofrece ver el registro, copiar el detalle técnico y la ayuda de `docs/instalacion.md`. El aviso no ofrece un issue prellenado: el detalle incluye rutas con el usuario de Windows y no debe viajar en una URL. "Cambiar ambiente" en la UI pide un reinicio orquestado por el launcher (se interrumpe la ventana para mostrar el chooser). Se evaluó y descartó una desktop app real (Electron/Tauri/Qt); pywebview es solo el shell — la UI sigue siendo Jinja/HTMX. Doble click Docker: `scripts/launch.cmd` / `scripts/launch.command` (sigue abriendo el browser del host contra el puerto publicado).
- **Windows: ejecutable con instalador (camino principal).** `FacturadorE.exe` armado con PyInstaller (one-folder, sin consola) y empaquetado en un instalador de Inno Setup (`packaging/windows/FacturadorE.iss`) por CI en Windows; un tag `v*` publica el instalador en un GitHub Release. No requiere Python, uv ni Docker. El mismo exe es launcher y, con `--backend`, el backend supervisado (`facturador/launcher/frozen.py`). Sin consola, la salida del launcher va a `launcher.log` en el app-data y los errores se muestran en diálogo. Trae `age`/`age-keygen` (versión y checksum fijos en `packaging/windows/build.ps1`) para que el backup cifrado funcione sin instalar nada. Esos procesos se lanzan sin ventana de consola (`CREATE_NO_WINDOW`, `facturador/backup/age_process.py`): el ejecutable no tiene consola, y si no Windows abre una un instante cuando Configuración o Diagnóstico leen la clave con `age-keygen`, cuando el launcher abre un seed o cuando se crea la identidad de esta PC. El instalador es por usuario y sin administrador: instala en `%LOCALAPPDATA%\Programs\FacturadorE`, con acceso directo en el menú Inicio y entrada en "Aplicaciones". Se actualiza ejecutando el instalador nuevo encima (cierra la app y reemplaza `_internal` completo). Los datos viven en `%LOCALAPPDATA%\FacturadorE` y ni el instalador ni el desinstalador los tocan. Se eligió instalador y no un zip: Windows marca los archivos de un zip descargado como venidos de internet y .NET no carga ensamblados con esa marca, así que la ventana (pywebview) no abría; lo que escribe el instalador no la hereda. No está firmado: SmartScreen avisa al abrir el instalador. El smoke sin pantalla y la prueba del instalador (descarga simulada, instalación, actualización, desinstalación) corren en CI; el resto (chooser, ventana, cambio de ambiente, cierre) es manual: [`docs/smoke-test.md`](smoke-test.md).
- **macOS: app en un `.dmg` (Apple Silicon).** `FacturadorE.app` armada con PyInstaller (`packaging/macos/FacturadorE.spec`, solo arm64, sin universal2) por CI en macOS y empaquetada en `FacturadorE-macOS-<tag>.dmg` con `hdiutil` (la app y un acceso a Aplicaciones para instalar arrastrando); un tag `v*` la publica en el mismo GitHub Release que el instalador de Windows (`packaging/release.sh` crea el Release o le suma el archivo, porque los dos workflows corren en paralelo). Mismo ejecutable que hace de launcher y de backend, misma entrada (`packaging/entry.py`) y mismo ícono (`packaging/make_icon.py` escribe el `.icns` desde el mismo SVG que el `.ico`). Abierta desde el Finder, la salida del launcher va a `launcher.log` (stdout apunta a `/dev/null`); el backend sigue escribiendo a la pipe del supervisor. Trae `age`/`age-keygen` para darwin-arm64 (versión y checksum fijos en `packaging/macos/build.sh`). Los datos viven en `~/Library/Application Support/FacturadorE`; la app no guarda nada adentro de sí misma, así que actualizar es reemplazarla y desinstalar es tirarla a la Papelera. Cmd+Q y Salir del Dock cierran la ventana en vez de terminar el proceso (`facturador/launcher/window.py`; en las ventanas Tk del launcher, Cmd+Q hace lo mismo que el botón rojo): si Cocoa terminara el proceso, el backend quedaría corriendo. El launcher queda en tema claro en macOS (el tema oscuro solo se lee del registro de Windows); la ventana de la app sigue la apariencia del sistema. No está firmada con un Developer ID ni notarizada (PyInstaller la firma ad hoc, que Apple Silicon exige para ejecutar): Gatekeeper pide "Abrir igual" la primera vez, salvo que el `.dmg` se baje con `gh release download`, que no le pone la marca de internet. El smoke sin ventana y la verificación del `.dmg` corren en CI; el resto es manual: [`docs/smoke-test.md`](smoke-test.md).
- **Runtime (DECIDIDO): Docker Desktop**, porque el usuario alterna entre Windows y macOS. En Windows y macOS el camino principal pasó a ser la app empaquetada (puntos anteriores); Docker queda como alternativa. La misma imagen corre en ambos; los permisos POSIX de la key y el chequeo de arranque se implementan una sola vez dentro del contenedor (Linux). Bind mount de `FACTURADOR_HOME` al contenedor; bind explícito del puerto a `127.0.0.1` (nunca `0.0.0.0`). Un contenedor = un ambiente.
- **Estado en múltiples máquinas:** **ARCA es el ledger autoritativo.** La DB local es una copia de conveniencia por máquina, sincronizada **desde ARCA** (catch-up / rebuild), nunca a través de S3. S3 solo transporta el **seed** de configuración. Cada máquina tiene sus propios certificados e identidad `age`; los secretos no viajan entre máquinas. Nunca emitir desde dos copias en paralelo.
- **Layout de datos (fuera del repo, detalle de implementación):** el bootstrap mínimo (`FACTURADOR_HOME`, default `~/facturador`; en Docker `/facturador`) guarda solo el `.env` opcional de puerto/ambiente para entrypoints sin launcher. **Todo el runtime** (DB, `secrets/cert.{crt,key}`, PDFs, TA cache, logs, backups) vive bajo el perfil del ambiente vía `ProfilePaths` / `EnvironmentProfile` (`facturador/runtime/profile.py`) — sin sufijos `<env>` en nombres de archivo dentro del perfil. La app crea el layout en el primer arranque; el usuario no administra dos instalaciones.
- **Configuración: la app es dueña de su configuración.** El ambiente lo inyecta el launcher (o un `ARCA_ENV` explícito en el proceso) **una sola vez** antes de construir FastAPI/SQLite/clientes ARCA (checklist §2.1.1 punto 1). El CUIT emisor se extrae del certificado y es la identidad fiscal inmutable del perfil; la configuración de emisor (razón social, domicilio, etc.) no puede sobrescribirlo. Todo lo demás — datos del emisor, punto de venta, config de backups — vive en la DB del perfil y se edita desde Configuración. El emisor es **local al perfil** (sin selector de ambiente en el form/API). **Setup por perfil:** cada perfil persiste su paso en `data/onboarding.json` (`uninitialized` → `certificate_required` → `emisor_required` → `point_of_sale_required` → `ready`). El backend puede arrancar sin el par cert/key (queda en `certificate_required`); si la clave existe debe ser modo `400`/`600`. Hasta `ready`, y también mientras queda pendiente reconstruir el registro tras una restauración, la guardia bloquea creación/autorización de facturas y operaciones ARCA: las rutas HTML de la UI redirigen a `/setup`; las APIs JSON responden 503 con `setup_state`. `GET /health`, `GET /setup` y la configuración de emisor siguen disponibles.
- **Backups (DECIDIDO): seed cifrado de configuración, no snapshot de DB.** El bundle es kilobyte-scale y casi estático: CUIT fiscal, ambiente, emisores (campos de PDF), PV + set de tipos de comprobante, la lista de clientes (los mismos campos que el cliente default, más cuál es el default; un seed anterior sin la lista restaura solo el default) / UI, versión de esquema, más un manifiesto interno (schema version, device-id, timestamp, checksum). **Excluido:** DB, PDFs (regenerables), certificados, claves privadas, identidades `age`, datos por comprobante (todo re-deriva vía `FEXGetCMP`). Cifrado del lado del cliente con `age` a **todas** las claves de `recipients.txt` (una por máquina, más la clave de recuperación si existe). Layout lógico en el bucket privado del usuario: `{prefix}/{cuit}/{env}/seed.age` (overwrite; versioning del bucket como red de seguridad) y `recipients.txt` en claro al lado. El upload a S3 y el rebuild del registro desde ARCA son automáticos. La emisión nunca depende de S3. La posición de secuencia (`last_CMP`) la responde siempre ARCA en vivo — el manifiesto no la usa como criterio de sync.
- **Restaurar en otra PC:** el selector del launcher ofrece "Restaurar desde backup". Ahí se elige el ambiente, el origen (S3: bucket, prefijo, región, CUIT y credenciales, que se guardan en `~/.aws/credentials` bajo `[facturadore]`; o un archivo `seed.age`) y la clave. La clave de recuperación se usa solo en memoria (un temporal que se borra) y no se guarda. Si la identidad de esta PC ya abre el backup, se puede usar esa. Antes de escribir se validan ambiente, CUIT, esquema e integridad; si algo falla el perfil no cambia. Si el ambiente ya tiene datos, hay que escribir su nombre y antes se copia el perfil a `<app-data>/copias/`. La primera fase sella el CUIT del seed y aplica emisores, puntos de venta, ajustes y clientes, sin certificado: el setup queda en ese paso. Al instalar un certificado del mismo CUIT, la app reconstruye el registro desde ARCA (full, con los PV y tipos del seed) y muestra cuántos comprobantes recuperó y si hay huecos. Si esa reconstrucción falla, la emisión sigue bloqueada hasta que termine. Al terminar se crea la identidad de esta PC, se agrega a `recipients.txt` y se hace un backup. `--restore` sigue siendo el camino de desarrollo sobre un perfil que ya está listo. Implementación: `facturador/restore/new_pc.py`, `facturador/launcher/restore_wizard.py`.
- **Seed S3 adapter:** put/get del seed ya cifrado y get/put/append de `recipients.txt` en las claves fijas anteriores. Implementación: `facturador/backup/s3_seed.py` (`S3SeedAdapter`). Bucket, prefijo y región salen de la config del perfil (la región no es un secreto y no viaja en el seed). Las credenciales se cargan en Configuración → S3 y se escriben en el archivo compartido de AWS (`~/.aws/credentials`, perfil `[facturadore]`), sin tocar los otros perfiles; el secret no entra a la base, al seed, a S3, a los logs ni a las respuestas. El cliente recibe `region_name` y, si el perfil existe, esas claves, más el token de sesión cuando el perfil lo tiene (`aws_session_token`; el nombre viejo `aws_security_token` no se lee). Esas claves pisan a las variables de entorno. La pantalla no pide ni muestra el token; reemplazar las credenciales no lo conserva. Si el perfil no está, sigue la cadena estándar. Permisos mínimos: `s3:GetObject` y `s3:PutObject` sobre el prefijo; `s3:DeleteObject` es opcional (sin él, "Probar conexión" deja un objeto fijo que se vuelve a escribir). Sin lógica de listado ni versiones en la app — **habilitar versioning del bucket** como red de seguridad ante overwrites. El adapter nunca toca plaintext del seed; un solo `PutObject` del blob completo (sin multipart parcial).
- **Seed backup trigger:** un upload fresco se dispara cuando cambia la **configuración del perfil** (onboarding → ready, emisor alta/edición, PV, cualquier cliente / UI S3, recipients age), no tras cada autorización — el seed no cambia con la emisión. Varias ediciones en la misma sesión se coalescen (debounce). Si S3 está caído, el cambio de config se persiste igual; el estado `pending`/`failed` queda en settings (`seed_backup_*`, queryable para diagnósticos) y se reintenta en el próximo arranque o con `POST /backup/seed` ("Hacer backup ahora" en Configuración). Implementación: `facturador/backup/seed_backup_sync.py`.
- **Identidad de la máquina y máquinas con acceso (Configuración → Backups):** cada máquina tiene una identidad `age` propia en el app-data, fuera de los perfiles (`<app-data>/age/key.txt`), compartida por los dos ambientes. La crea el `age-keygen` del bundle (o del PATH) y no se pisa si ya existe; la app nunca lee la parte privada (la clave pública sale de `age-keygen -y`), así que no puede aparecer en respuestas, logs, el seed ni S3. Agregar una máquina es pegar su clave pública en la PC que ya tiene el perfil: la lista local manda y cada upload pisa la de S3 (regla de un solo escritor). Alta y baja conservan los comentarios de `recipients.txt` (el nombre de cada máquina es la línea `# nombre` de arriba de su clave), no dejan quitar la última clave y disparan un solo backup. Diagnóstico avisa (sin bloquear) si esta máquina no tiene identidad o su clave no está en la lista. En Docker, `docker/entrypoint.sh` enlaza `<app-data>/age` a `/host/age` (bind mount) para que la identidad sobreviva a recrear el contenedor; el `chmod` es best-effort porque el bind mount de Docker Desktop sobre Windows no acepta permisos POSIX. Implementación: `facturador/backup/age_identity.py`, `facturador/backup/machines.py`, `facturador/backup/access.py`.
- **Clave de recuperación:** además de las identidades de las PCs, Configuración → Máquinas con acceso puede crear una identidad `age` aparte. `age-keygen` corre en memoria (sin archivo); la clave privada se muestra una sola vez, con copiar y la obligación de confirmar que se guardó fuera de la PC (gestor de contraseñas o impresa). La app no la persiste: no queda en disco, en la base, en logs, en el seed ni en S3. Solo la pública entra a `recipients.txt`, con el comentario `# Recuperación`. Crearla, quitarla o reemplazarla dispara un solo backup y conserva el resto de los comentarios. Reemplazarla deja de cifrar los backups nuevos a la clave anterior; las versiones viejas del bucket siguen abriéndose con ella. Quitar la fila pide una confirmación que explica que, sin esa clave, perder la PC deja el backup sin poder abrirse. El diagnóstico avisa (sin bloquear) si hay bucket S3 y no hay clave de recuperación.
- **Diagnóstico del perfil (`/diagnostico`):** una página que responde "¿se puede emitir con este perfil?". Cada chequeo es ok / aviso / bloquea y, si hace falta, dice qué hacer: ambiente, certificado (CUIT, vencimiento; aviso a menos de 30 días), configuración inicial, emisor y puntos de venta, integridad y versión de esquema de la DB, comprobantes a reconciliar, backup, clave de recuperación (si hay backup en S3), identidad de esta máquina y avisos de ARCA vigentes. Funciona con el onboarding incompleto (exenta de la guardia de setup). Los chequeos de ARCA (FEXDummy y `FEXGetLast_CMP` vs. registro local por PV) corren solo con el botón "Verificar ARCA"; si ARCA va adelante ofrece el catch-up existente. Solo muestra metadata: nunca claves, tokens, rutas ni el texto del último error de backup. En la misma página, "Buscar actualizaciones" consulta el último Release público (`GET https://api.github.com/repos/FacundoTripelhorn/facturadorE/releases/latest`, timeout 5 s, sin reintentos, sin token). No corre al arrancar ni en segundo plano. La versión instalada es el tag del exe (`version.txt`); fuera del exe es `dev`. Las builds `dev` o `dev-<sha>` no se comparan, pero igual muestran el último Release publicado (versión, fecha y el botón para verlo) junto a "Versión de desarrollo". El resultado queda ahí: instalada y publicada (con fecha); si hay una más nueva, "Ver la versión nueva", que abre esa página del Release en el navegador del sistema (también desde la ventana de pywebview, con `target="_blank"`). Sin resumen de las notas. Al día: "Tenés la última versión". Sin conexión, límite de GitHub o una respuesta inesperada se muestran en el mismo bloque y no rompen la página. No se descarga ni se ejecuta el instalador. La versión instalada se muestra chica en el pie de todas las pantallas y no llama a GitHub. Implementación: `facturador/runtime/diagnostics.py`, `facturador/app_version.py`, `facturador/update_check.py`.
- **Detección de DB desactualizada (obligatorio dado el esquema multi-máquina):** antes de asignar número / enviar `FEXAuthorize`, comparar `FEXGetLast_CMP` contra el máximo `cbte_nro` local **autorizado con `source=wsfex`** (los importados históricos no cuentan). Si ARCA conoce comprobantes que el registro wsfex local no tiene → bloqueo: "registro local desactualizado — sincronizar desde ARCA (catch-up) antes de emitir". Si el local wsfex está por delante de ARCA → bloqueo de inconsistencia (no forzable). Estado alineado (`last_cmp == local_max`) permite emitir. Remediación: `POST /registry/catch-up` (append `N_local+1..N_arca`); restore completo desde el launcher con backend detenido (`python -m facturador.launcher --restore` / `facturador.restore`). Ver también [`docs/wsfex-gap-vs-error.md`](wsfex-gap-vs-error.md).
- **Reloj:** requisito de NTP activo en la máquina (macOS/Linux lo traen por defecto; documentar la verificación). Sin reloj sincronizado, WSAA falla.
- **Logs:** archivo local del perfil con rotación. Token/sign del TA y CMS firmado siempre redactados (checklist §2.1.1 punto 9).
- **Host / Origin:** middleware estricto en FastAPI. Solo acepta `Host` `127.0.0.1:<port>`, `localhost:<port>` o `[::1]:<port>`. En nativo el puerto es `FACTURADOR_PORT` / launcher. En Docker el bind interno queda en 8399 y el browser usa el puerto publicado del host: compose inyecta `FACTURADOR_PUBLIC_PORT` para que la allowlist acepte ambos. En POST/PUT/PATCH/DELETE, si viene `Origin` o `Referer`, debe ser `http://` + esa misma forma de loopback — sin `*`, sin HTTPS (no hay TLS local). Mitiga DNS rebinding y cross-origin inesperados.
- **CSRF en formularios:** double-submit cookie (`facturador_csrf`, HttpOnly, SameSite=Strict) + campo oculto `csrf_token` (o header `X-CSRF-Token`) en todo POST bajo `/ui/`. Sin login ni API keys. La API JSON y los GET no exigen el token. Rechazo bajo `/ui/` → HTML de sesión expirada (recargar); fuera de `/ui/` → JSON genérico. El valor del token no se loguea ni se ecoa en errores.
- **Confirmación de Producción:** la primera vez que se abre el perfil `prod` hace falta un ack explícito sobre validez fiscal real. En el launcher nativo es un diálogo (cancelar vuelve al chooser). En Docker / `python -m facturador`, sin ack el arranque falla hasta reiniciar una vez con `FACTURADOR_ACK_PRODUCTION=1` (queda en `data/production_ack.json` del perfil Producción). Homologación no pide ni escribe el flag. La UI de Producción mantiene badge y avisos de seguridad en setup/autorización.
- **CI (contract tests contra homologación):** correr localmente con un comando (`make contract-tests`). NO subir certificados de homologación a GitHub Actions — un runner externo con la key es un riesgo innecesario; si a futuro se quiere CI remota, se genera un certificado de homologación dedicado y descartable para eso.

**Evolución futura (fuera de alcance, documentada para no re-decidir):** si algún día se quiere emitir desde el teléfono, el camino es mover la misma imagen Docker a una máquina siempre encendida propia (mini-PC/Raspberry) y acceder por una red privada tipo Tailscale/WireGuard — nunca exponiendo el puerto a internet. Un VPS es la última opción, porque implica custodiar la clave fiscal fuera de hardware propio.

---

## 3. Riesgos y trampas conocidas

| Riesgo | Mitigación |
|---|---|
| Clock skew → WSAA rechaza el TRA | NTP obligatorio; tolerancia generosa en generation/expiration del TRA (p.ej. -10 min / +10 min) |
| Pedir TA teniendo uno vigente → error WSAA | Cache persistente del TA (sobrevive reinicios del proceso) |
| Doble emisión por reintentos | `Id` secuencial persistido pre-llamada + reproceso ARCA + reconciliación `FEXGetCMP` |
| Numeración desincronizada | ARCA es la fuente de verdad: siempre `FEXGetLast_CMP` antes de autorizar, nunca contador local |
| Tablas dinámicas desactualizadas (moneda/país dado de baja) | Refresh diario del cache + revalidar código contra ARCA al autorizar |
| Certificado homo usado contra prod (o viceversa) | Un ambiente inmutable por proceso + perfil aislado: URLs y cert del mismo perfil; log del ambiente en cada CAE |
| WSDL/ASMX quirks (SOAPAction, encoding) | Tests de contrato contra homologación en CI (al menos `FEXDummy` + `FEXGetPARAM_MON`) |
| Cambios normativos (tipo RG 5616) llegan como "eventos" | Loguear y alertar sobre todo bloque `Events`/`Obs` de las respuestas |
| Clave privada filtrada | Fuera del repo, permisos 400, secret manager en prod, rotación documentada |

---

## 4. Plan de ejecución del spike (para Claude Code)

**Fase 0 — Trámites (humano, en paralelo):** certificado de homologación vía WSASS autorizado al servicio `wsfex`. Sin esto no hay fase 2.

**Fase 1 — WSAA client:**
- Script/módulo que arma el TRA, lo firma (CMS con node-forge u `openssl smime`), llama `LoginCms` en homo y persiste el TA (token, sign, expiration) en disco/DB.
- Test: obtener TA, reusarlo, verificar renovación al expirar.

**Fase 2 — Conectividad WSFEX:**
- `FEXDummy` (no requiere auth compleja, chequea appserver/dbserver/authserver).
- Con TA: `FEXGetPARAM_MON`, `FEXGetPARAM_DST_pais`, `FEXGetPARAM_Cbte_Tipo`, `FEXGetPARAM_UMed`, `FEXGetPARAM_Incoterms`. Persistir en `arca_params`.

**Fase 3 — Primer CAE en homologación (núcleo del spike):**
- `FEXGetLast_ID`, `FEXGetLast_CMP`, `FEXAuthorize` con una factura E de servicios (`tipo_expo=2`, sin permisos de embarque; moneda `DOL` con cotización de `FEXGetPARAM_Ctz`; país destino y CUIT país de `FEXGetPARAM_DST_CUIT`). Usar los datos del cliente real: este caso de prueba ES el caso de producción.
- Verificar con `FEXGetCMP` que el comprobante quedó registrado. **Acá termina el riesgo técnico.**

**Fase 4 — API:**
- FastAPI + SQLite + endpoints de §2.3 + máquina de estados + reconciliación de `unknown`.
- Tests: idempotencia de authorize, reproceso verificado (checklist §2.1.1 punto 3), escaping XML con datos hostiles, rechazo con errores legibles.

**Fase 5 — PDF + QR (RG 4892).**

**Fase 6 — Frontend mínimo:** form precargado con el cliente default (el flujo "1 click + monto" para la factura semanal), selector de cliente para los futuros, listado con estado/CAE, descarga de PDF. Incluye el empaquetado de §2.5: Docker Compose (o comando uvicorn), launcher con perfiles aislados, script de backup y chequeos de arranque (permisos de key, consistencia cert/ambiente, bind a localhost).

**Fase 7 — Checklist a producción:** certificado prod, asociación al servicio "Facturación Electrónica de Exportación" **y** al WSCDC (constatación), punto de venta RECE exclusivo de exportación, arranque en Producción (launcher o `--env prod`), smoke test con `FEXDummy`, primera factura real de monto chico y constatación del CAE desde el menú in-app (botón Constatar) o, si falla, el portal ARCA.

---

## 5. Referencias

- Manual desarrollador WSFEXv1 y WSDL: portal ARCA → `arca.gob.ar/ws/documentacion/ws-factura-electronica.asp` y `arca.gob.ar/fe/ayuda/webservice.asp`
- Especificación WSAA + manual: `afip.gob.ar/ws/documentacion/wsaa.asp`
- WSASS (certs de homologación): manual `arca.gob.ar/ws/WSASS/WSASS_manual.pdf`
- Referencias de implementación: `pyafipws` (Python, wiki WSFEX de reingart), `@ramiidv/arca-sdk` (TypeScript, WSFE + WSFEX), wiki SistemasAgiles `FacturaElectronicaExportacion`

## 6. Decisiones tomadas y preguntas restantes

**Resueltas:**

1. **Exportación de servicios** (`tipo_expo = 2`, `permiso_existente = ''`). No hay permisos de embarque ni complejidad aduanera. La fase 3 se simplifica: el caso de prueba canónico es exactamente el caso real de producción.
2. **Volumen: ~1 factura por semana, un solo CUIT emisor.** Implicancias de diseño:
   - No hay problema de escala ni de concurrencia real; SQLite alcanza incluso más allá del spike.
   - El TA del WSAA (12 h de vida) probablemente se pida fresco en cada emisión — el cache sigue siendo necesario para reintentos dentro de la misma sesión, pero no hace falta nada sofisticado.
   - El refresh del cache de parámetros puede ser lazy (al momento de emitir, si `fetched_at` > 24 h) en lugar de un job programado.
3. **Clientes: hoy 1, el modelo debe soportar N.** Se agrega entidad `clients` (ver §2.2). La factura referencia un cliente pero **snapshotea** sus datos al crear el borrador (razón social, domicilio, id impositivo, país, CUIT país): el comprobante queda inmutable aunque el cliente se edite después. El frontend precarga el cliente habitual como default. Lo mismo aplica al emisor: se guardan `emisor_id` (trazabilidad) y los campos de encabezado/CUIT en la fila de `invoices`; el PDF no relee la tabla `emisores`. El snapshot de render se completa con las descripciones resueltas de `arca_params` (país, CUIT país, moneda, U. Medida) y `pdf_render_version`, que viven en la factura/ítems; regenerar el PDF no consulta emisores, clients, settings ni el cache de params. Esos campos viven en el **baseline** (`schema.sql` / migración v1): no hay DBs desplegadas que requieran un ALTER/migración v2.
4. **Ambientes: perfiles aislados elegidos por launcher (§2.5, Contrato de ambientes; implementado).** Un backend corre contra exactamente un ambiente inmutable y un perfil oculto (DB, certificados, caches, logs, onboarding y backups propios; un CUIT fiscal por perfil). Cambiar de ambiente reinicia el backend; el hot switching queda rechazado. Reemplaza la selección por `ARCA_ENV` en `.env` compartido y el ambiente por emisor.

**Siguen abiertas:**

5. ¿Nota de Crédito/Débito E desde el día 1? Con una factura semanal al mismo cliente, la NC E aparece recién el día que haya que anular/corregir una. Sugerencia: dejarla fuera del spike pero modelar `cbte_tipo` y comprobante asociado desde el inicio para que agregarla sea trivial.

**Cerrada:** stack Python de punta a punta (§2.1), cliente WSFEX propio, `pyafipws` solo como referencia con checklist de paridad de seguridad (§2.1.1) como definition of done del `ArcaClient`.
