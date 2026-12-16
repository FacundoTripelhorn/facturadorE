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
# Files build.sh leaves in build/ before running this spec.
BUILD_DIRNAME = "build"
ICON_FILENAME = "facturadore.icns"
VERSION_FILENAME = "version.txt"
VERSION_ENCODING = "ascii"
AGE_LICENSE_FILENAME = "age-LICENSE.txt"
BUNDLE_ROOT = "."
APP_PACKAGE = "facturador"
ENTRY_SCRIPT = "entry.py"
SERVER_PACKAGE = "uvicorn"
# Imported lazily by the launcher windows, so PyInstaller cannot see them.
GUI_HIDDEN_IMPORTS = ["tkinter", "tkinter.font", "PIL.ImageTk"]
# Tests and dev tools only. pypdf does travel: it joins the payment order
# PDFs (smoke_ci.py checks it).
DEV_ONLY_PACKAGES = ["pytest", "mypy", "ruff", "moto"]

# Info.plist keys (Apple's names).
PLIST_DISPLAY_NAME = "CFBundleDisplayName"
PLIST_NAME = "CFBundleName"
PLIST_HIGH_RESOLUTION = "NSHighResolutionCapable"
PLIST_DEVELOPMENT_REGION = "CFBundleDevelopmentRegion"
PLIST_CATEGORY = "LSApplicationCategoryType"

HERE = Path(SPECPATH)
BUILD = HERE / BUILD_DIRNAME
TOOLS = BUILD / TOOLS_DEST
ICON = BUILD / ICON_FILENAME
# Written by build.sh: the release tag or dev-<sha>.
VERSION_FILE = BUILD / VERSION_FILENAME
VERSION = VERSION_FILE.read_text(encoding=VERSION_ENCODING).strip()

datas = collect_data_files(APP_PACKAGE)  # templates, static, fonts, schema.sql
# Build version for the error window ("Copiar detalle técnico").
datas += [(str(VERSION_FILE), BUNDLE_ROOT)]
datas += [(str(TOOLS / AGE_LICENSE_FILENAME), TOOLS_DEST)]
# age and age-keygen are Mach-O executables: as binaries they land in
# Contents/Frameworks/bin and are signed with the rest of the bundle.
binaries = [(str(TOOLS / name), TOOLS_DEST) for name in AGE_TOOLS]

hiddenimports = collect_submodules(SERVER_PACKAGE) + GUI_HIDDEN_IMPORTS

a = Analysis(
    [str(HERE.parent / ENTRY_SCRIPT)],
    pathex=[str(HERE.parent.parent)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=DEV_ONLY_PACKAGES,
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
        PLIST_DISPLAY_NAME: APP_NAME,
        PLIST_NAME: APP_NAME,
        PLIST_HIGH_RESOLUTION: True,
        PLIST_DEVELOPMENT_REGION: DEVELOPMENT_REGION,
        PLIST_CATEGORY: APP_CATEGORY,
    },
)
