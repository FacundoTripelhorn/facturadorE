#!/usr/bin/env bash
# Publica un archivo en el GitHub Release del tag, creándolo si todavía no
# existe. Lo usan los workflows de Windows y macOS: corren en paralelo sobre
# el mismo tag y cada uno sube su instalador al mismo Release.
#
# Uso (con GH_TOKEN en el entorno):
#   packaging/release.sh <tag> <archivo> <owner/repo>
set -euo pipefail

if [[ $# -ne 3 ]]; then
  echo "Uso: packaging/release.sh <tag> <archivo> <owner/repo>" >&2
  exit 2
fi
TAG="$1"
ASSET="$2"
REPO="$3"

# create falla si el otro workflow ya creó el Release: ahí se le suma el
# archivo. Si falló por otra cosa, upload también falla (no hay Release).
if ! gh release create "$TAG" "$ASSET" --repo "$REPO" \
  --title "FacturadorE $TAG" --generate-notes; then
  echo "El Release $TAG ya existe: se le agrega $(basename "$ASSET")."
  gh release upload "$TAG" "$ASSET" --repo "$REPO"
fi
