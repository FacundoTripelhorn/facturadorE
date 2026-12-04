#!/usr/bin/env bash
# Build de FacturadorE para macOS (Apple Silicon): ícono, age, PyInstaller y .dmg.
#
# Mismo script en CI (.github/workflows/macos.yml) y a mano, en una Mac con
# Apple Silicon y uv:
#   packaging/macos/build.sh dev
# Deja en packaging/macos/dist/:
#   FacturadorE.app                   la app (la usa el smoke)
#   FacturadorE-macOS-<versión>.dmg   la app y el acceso a Aplicaciones (lo que se publica)
# El .dmg se arma solo con hdiutil, que viene con macOS.
set -euo pipefail

# age para macOS arm64, fijado por versión y checksum (binario oficial del
# release de GitHub). Cambiar ambos juntos al actualizar; la versión es la
# misma que en build.ps1.
AGE_VERSION="v1.2.1"
AGE_SHA256="cf79875bd5970dc2dac60c87fa50cee1ff1f9a41b0eb273f65e174aff37c367a"

APP_NAME="FacturadorE"
REQUIRED_OS="Darwin"
REQUIRED_ARCH="arm64"
# Tag (v1.2.3) o dev-<sha>: va en el nombre del .dmg y en version.txt.
VERSION_PATTERN='^[A-Za-z0-9._-]+$'

VERSION="${1:-dev}"
if [[ ! "$VERSION" =~ $VERSION_PATTERN ]]; then
  echo "Versión inválida: usar letras, números, '.', '_' o '-'." >&2
  exit 2
fi
if [[ "$(uname -s)" != "$REQUIRED_OS" || "$(uname -m)" != "$REQUIRED_ARCH" ]]; then
  echo "Este build necesita una Mac con Apple Silicon ($REQUIRED_OS $REQUIRED_ARCH)." >&2
  exit 1
fi

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
BUILD="$HERE/build"
DIST="$HERE/dist"
DMG="$DIST/$APP_NAME-macOS-$VERSION.dmg"

rm -rf "$BUILD" "$DIST"
mkdir -p "$BUILD/bin"
cd "$ROOT"

uv sync --frozen --group packaging

uv run python packaging/make_icon.py "$BUILD/facturadore.icns"

AGE_TGZ="$BUILD/age.tar.gz"
curl -fsSL "https://github.com/FiloSottile/age/releases/download/$AGE_VERSION/age-$AGE_VERSION-darwin-arm64.tar.gz" -o "$AGE_TGZ"
echo "$AGE_SHA256  $AGE_TGZ" | shasum -a 256 -c - >/dev/null || {
  echo "age: checksum inesperado" >&2
  exit 1
}
tar -xzf "$AGE_TGZ" -C "$BUILD"
cp "$BUILD/age/age" "$BUILD/age/age-keygen" "$BUILD/bin/"
cp "$BUILD/age/LICENSE" "$BUILD/bin/age-LICENSE.txt"

# Versión del build (tag o dev-<sha>): la muestra "Copiar detalle técnico"
# en la ventana de error. pyproject.toml no la sigue.
printf '%s' "$VERSION" >"$BUILD/version.txt"

uv run pyinstaller --noconfirm --clean \
  --distpath "$DIST" \
  --workpath "$BUILD/pyinstaller" \
  "$HERE/FacturadorE.spec"
# BUNDLE deja la carpeta suelta al lado del .app: no se usa.
rm -rf "${DIST:?}/$APP_NAME"
echo "Listo: $DIST/$APP_NAME.app"

# Contenido del .dmg: la app y un acceso a /Applications para instalar
# arrastrando. ditto conserva los enlaces y la firma del bundle.
STAGING="$BUILD/dmg"
mkdir -p "$STAGING"
ditto "$DIST/$APP_NAME.app" "$STAGING/$APP_NAME.app"
ln -s /Applications "$STAGING/Applications"
hdiutil create -volname "$APP_NAME" -srcfolder "$STAGING" \
  -fs HFS+ -format UDZO -ov "$DMG"
echo "Listo: $DMG"
