"""Genera el ícono de FacturadorE con Pillow: ``.ico`` (Windows) o ``.icns``
(macOS), según la extensión de la salida.

El diseño vive en ``facturador/web/static/brand/icon.svg`` (todo en curvas,
colores fijos). El SVG lo dibuja ``facturador.marca`` (el mismo renderer que
usa el launcher) a 1024 px y acá se reduce a los tamaños de cada formato. El
tamaño de 16 px del .ico no sale del SVG: a esa escala "fe" se vuelve
borroso, así que se arma desde el mapa de píxeles dibujado a mano en
``icono_16.txt``. El .icns no lleva 16 px (Pillow escribe de 32 a 1024). El
binario no vive en el repo: lo arma el build de cada sistema.

Uso: ``uv run python packaging/make_icon.py <salida.ico|salida.icns>``
"""

from __future__ import annotations

import sys
from enum import StrEnum
from pathlib import Path

from PIL import Image

from facturador.marca import ICONO_SVG, render_svg, subpaths

SVG = ICONO_SVG
MAPA_16 = Path(__file__).resolve().parent / "icono_16.txt"

LADO = 1024
TAMANIOS = [16, 24, 32, 48, 64, 128, 256]
# Sizes Pillow's ICNS writer stores; the largest is the base image.
TAMANIOS_ICNS = [32, 64, 128, 256, 512, 1024]

COLORES_16 = {
    "V": (0x5B, 0x44, 0xBE, 255),
    "L": (0xB6, 0xA8, 0xF2, 255),
    "W": (255, 255, 255, 255),
    ".": (0, 0, 0, 0),
}


class Formato(StrEnum):
    """Icon formats, by the output file's extension."""

    ICO = ".ico"
    ICNS = ".icns"


# Pillow's name for each output format.
PILLOW_FORMAT = {Formato.ICO: "ICO", Formato.ICNS: "ICNS"}


# El intérprete de paths vive en facturador.marca; se reexporta para los tests.
__all__ = [
    "COLORES_16",
    "MAPA_16",
    "TAMANIOS",
    "TAMANIOS_ICNS",
    "Formato",
    "frames",
    "main",
    "subpaths",
]


def icono_16(mapa: Path = MAPA_16) -> Image.Image:
    """El 16 px dibujado a mano: una fila por línea, ``#`` comenta."""
    filas = [
        linea.strip()
        for linea in mapa.read_text(encoding="utf-8").splitlines()
        if linea.strip() and not linea.lstrip().startswith("#")
    ]
    if len(filas) != 16 or any(len(f) != 16 for f in filas):
        raise ValueError(f"{mapa.name}: se esperan 16 filas de 16 píxeles")
    img = Image.new("RGBA", (16, 16))
    for y, fila in enumerate(filas):
        for x, letra in enumerate(fila):
            img.putpixel((x, y), COLORES_16[letra])
    return img


def frames(tamanios: list[int] = TAMANIOS) -> dict[int, Image.Image]:
    """Una imagen por tamaño, ya en su tamaño final; 16 px sale del mapa."""
    grande = render_svg(SVG, LADO, LADO)
    imagenes = {
        t: grande if t == LADO else grande.resize((t, t), Image.Resampling.LANCZOS)
        for t in tamanios
    }
    if 16 in imagenes:
        imagenes[16] = icono_16()
    return imagenes


def _guardar_ico(salida: Path) -> None:
    imagenes = frames(TAMANIOS)
    # Cada tamaño va tal cual (sin que Pillow lo reescale desde el de 256).
    imagenes[256].save(
        salida,
        format=PILLOW_FORMAT[Formato.ICO],
        sizes=[(t, t) for t in TAMANIOS],
        append_images=[imagenes[t] for t in TAMANIOS if t != 256],
    )


def _guardar_icns(salida: Path) -> None:
    imagenes = frames(TAMANIOS_ICNS)
    # Pillow takes each size from append_images (reduced with LANCZOS here)
    # instead of resizing the base image itself.
    imagenes[LADO].save(
        salida,
        format=PILLOW_FORMAT[Formato.ICNS],
        append_images=[imagenes[t] for t in TAMANIOS_ICNS if t != LADO],
    )


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    salida = Path(argv[0])
    try:
        formato = Formato(salida.suffix.lower())
    except ValueError:
        print(
            f"Extensión no soportada: usar {Formato.ICO} o {Formato.ICNS}",
            file=sys.stderr,
        )
        return 2
    salida.parent.mkdir(parents=True, exist_ok=True)
    if formato is Formato.ICO:
        _guardar_ico(salida)
    else:
        _guardar_icns(salida)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
