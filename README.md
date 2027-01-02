# FacturadorE

[![CI](https://github.com/FacundoTripelhorn/facturadorE/actions/workflows/ci.yml/badge.svg)](https://github.com/FacundoTripelhorn/facturadorE/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/FacundoTripelhorn/facturadorE)](https://github.com/FacundoTripelhorn/facturadorE/releases/latest)
[![Plataformas](https://img.shields.io/badge/plataformas-Windows%20%7C%20macOS-blue)](#instalar)
[![Licencia](https://img.shields.io/github/license/FacundoTripelhorn/facturadorE)](LICENSE)

Emití **Factura E (exportación)** contra **ARCA** desde tu computadora, sin
entrar a Comprobantes en Línea. Para Responsables Inscriptos que facturan al
exterior: ingresás el monto, revisás, confirmás y tenés el CAE y
el PDF. La app además es tu registro: cada comprobante queda guardado con su
estado, CAE y PDF.

![Listado de comprobantes de FacturadorE en Homologación, con datos de demo](docs/images/comprobantes.png)

## Qué hace

- **Emite Factura E** por WSFEX, con la cotización de ARCA para la fecha de pago.
- **Revisás antes de enviar:** nada viaja a ARCA sin pasar por la pantalla de revisión.
- **PDF con QR** (RG 4892), listo para mandar al cliente.
- **Homologación y Producción** en la misma app, cada una con sus datos aislados.
- **Se recupera sola** ante un timeout: reconcilia el comprobante contra ARCA.
- **Backup cifrado en S3** y restauración en otra PC.
- **Local:** escucha solo en `127.0.0.1`; la única conexión de red es hacia ARCA.

## Instalar

| Sistema | Descargá del [último Release](https://github.com/FacundoTripelhorn/facturadorE/releases/latest) | Después |
|---|---|---|
| Windows 10/11 (64 bits) | `FacturadorE-Setup-<versión>.exe` | Abrilo; si SmartScreen avisa, **Más información → Ejecutar de todas formas**. No pide administrador. |
| macOS (Apple Silicon) | `FacturadorE-macOS-<versión>.dmg` | Arrastrá **FacturadorE** a **Aplicaciones**. La primera vez: **Ajustes del Sistema → Privacidad y seguridad → Abrir igual**. |

Al abrirla elegís **Homologación** o **Producción**. Dónde quedan los datos,
cómo actualizar y desinstalar: [docs/instalacion.md](docs/instalacion.md).

### La ventana no abre y se abre el navegador

La app funciona igual en el navegador. Las causas conocidas y qué hacer en
cada una están en
[docs/instalacion.md](docs/instalacion.md#la-ventana-no-abre-y-se-abre-el-navegador).

## Primeros pasos

1. **Certificado de homologación** autorizado a `wsfex`:
   [docs/setup-homologacion.md](docs/setup-homologacion.md).
2. **Configuración** en la app: datos del emisor y punto de venta.
3. **Primera factura de prueba** en Homologación.
4. **Pasar a Producción:** [docs/setup-produccion.md](docs/setup-produccion.md).
5. **Backup en S3:** [Backups](#backups).

## Backups

El backup que sale de la PC es un seed de configuración cifrado con
[age](https://age-encryption.org) antes de salir, en tu bucket de S3. La base
y los PDF se vuelven a armar desde ARCA. Primera PC, recuperarse, sumar otra
y retirar una: [docs/backups-y-pcs.md](docs/backups-y-pcs.md).

## Desarrollo

Requisitos: Python 3.12, [uv](https://docs.astral.sh/uv/),
[just](https://just.systems) 1.59.0 y [age](https://age-encryption.org)
(lo usa `just test`).

```bash
just dev     # la app con el selector de ambiente (127.0.0.1:8399)
just check   # ruff, formato y mypy
just test    # pytest con un ARCA falso: sin red ni certificado
just build   # imagen Docker
```

Docker es la alternativa a la app instalada:
[docs/setup-homologacion.md](docs/setup-homologacion.md). La API JSON se
documenta sola en `/docs` con la app corriendo.

## Documentación

| Documento | Qué cubre |
|---|---|
| [docs/design.md](docs/design.md) | Cómo funciona y por qué: WSAA, WSFEX, ambientes, estados |
| [docs/instalacion.md](docs/instalacion.md) | App de Windows y macOS: datos, actualizar, desinstalar, problemas |
| [docs/setup-homologacion.md](docs/setup-homologacion.md) | Certificado de prueba, desarrollo y Docker |
| [docs/setup-produccion.md](docs/setup-produccion.md) | Certificado productivo y primera factura real |
| [docs/backups-y-pcs.md](docs/backups-y-pcs.md) | Backup en S3, restaurar y sumar o retirar una PC |
| [AGENTS.md](AGENTS.md) | Reglas para trabajar en el código |

## Seguridad

- La clave privada equivale a tu firma fiscal: nunca va al repo y la app
  exige permisos `400`/`600`.
- Empezá siempre en Homologación: en Producción los comprobantes son reales.
- Cada Release trae una atestación de procedencia:
  `gh attestation verify FacturadorE-Setup-<versión>.exe --repo FacundoTripelhorn/facturadorE`.
- Vulnerabilidades: [SECURITY.md](SECURITY.md), no un issue público.

## Licencia

[MIT](LICENSE). Se distribuye sin garantía.
