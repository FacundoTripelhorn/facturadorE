# PyInstaller spec of the macOS build: FacturadorE.app, Apple Silicon only.
#
# build.sh (CI and by hand) runs it after leaving the icon, age and
# age-keygen in build/. One-folder inside the .app, like on Windows: it
# starts faster than one-file and the backend is the same executable with
# --backend. PyInstaller signs the bundle ad hoc (Apple Silicon does not run
# unsigned code); it is not signed with a developer ID nor notarized, so
# Gatekeeper asks the first time (docs/smoke-test.md).

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

APP_NAME = "FacturadorE"
APP_BUNDLE = f"{APP_NAME}.app"
BUNDLE_IDENTIFIER = "io.github.facundotripelhorn.facturadore"
TARGET_ARCH = "arm64"
AGE_TOOLS = ("age", "age-keygen")
TOOLS_DEST = "bin"
# Spanish menus and dialogs from the system (Cocoa, Tk, WebKit).
DEVELOPMENT_REGION = "es"
APP_CATEGORY = "public.app-category.business"
TAG_PREFIX = "v"

HERE = Path(SPECPATH)
BUILD = HERE / "build"
TOOLS = BUILD / "bin"
ICON = BUILD / "facturadore.icns"
# Written by build.sh: the release tag or dev-<sha>.
VERSION = (BUILD / "version.txt").read_text(encoding="ascii").strip()

datas = collect_data_files("facturador")  # templates, static, fonts, schema.sql
# Build version for the error window ("Copiar detalle técnico").
datas += [(str(BUILD / "version.txt"), ".")]
datas += [(str(TOOLS / "age-LICENSE.txt"), TOOLS_DEST)]
# age and age-keygen are Mach-O executables: as binaries they land in
# Contents/Frameworks/bin and are signed with the rest of the bundle.
binaries = [(str(TOOLS / name), TOOLS_DEST) for name in AGE_TOOLS]

hiddenimports = collect_submodules("uvicorn") + [
    "tkinter",
    "tkinter.font",
    # Launcher windows: shapes and brand drawn with Pillow.
    "PIL.ImageTk",
]

a = Analysis(
    [str(HERE.parent / "entry.py")],
    pathex=[str(HERE.parent.parent)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    # Tests and dev tools only. pypdf does travel: it joins the payment
    # order PDFs (smoke_ci.py checks it).
    excludes=["pytest", "mypy", "ruff"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    # Window app: no Terminal. Output goes to launcher.log
    # (facturador.launcher.frozen).
    console=False,
    argv_emulation=False,
    target_arch=TARGET_ARCH,
    codesign_identity=None,
    entitlements_file=None,
    upx=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    upx=False,
    name=APP_NAME,
)
app = BUNDLE(
    coll,
    name=APP_BUNDLE,
    icon=str(ICON),
    bundle_identifier=BUNDLE_IDENTIFIER,
    version=VERSION.removeprefix(TAG_PREFIX),
    info_plist={
        "CFBundleDisplayName": APP_NAME,
        "CFBundleName": APP_NAME,
        "NSHighResolutionCapable": True,
        "CFBundleDevelopmentRegion": DEVELOPMENT_REGION,
        "LSApplicationCategoryType": APP_CATEGORY,
    },
)
