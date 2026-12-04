"""Script de entrada de PyInstaller, el mismo en Windows y macOS:
``FacturadorE.exe`` y ``FacturadorE.app/Contents/MacOS/FacturadorE``.

Toda la lógica vive en ``facturador.launcher.frozen`` (testeable sin
empaquetar); acá solo se delega.
"""

from facturador.launcher.frozen import main

if __name__ == "__main__":
    raise SystemExit(main())
