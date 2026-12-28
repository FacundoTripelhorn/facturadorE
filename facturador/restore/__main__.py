"""``python -m facturador.restore``: importa el seed y reconstruye el registro
desde ARCA (ver ``from_seed``)."""

from .from_seed import main

if __name__ == "__main__":
    raise SystemExit(main())
