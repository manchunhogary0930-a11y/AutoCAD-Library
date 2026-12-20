#!/usr/bin/env bash
# Build the portable ACL Library app.
#
#   ./portable/build.sh            -> portable/dist/ACL-Library.exe (Windows x64)
#   ./portable/build.sh all        -> also Linux and macOS builds
#
# Needs Go 1.22+. Python is only needed if the SVG previews are missing
# (python scripts/block_svg.py). Copies the library into portable/assets/
# (not committed) and embeds it in the program.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(dirname "$here")"
cd "$here"

[ -f "$root/docs/previews/blocks/blocks.json" ] || python3 "$root/scripts/block_svg.py"

rm -rf assets && mkdir -p assets/lisp assets/docs/previews
cp -r "$root/blocks" assets/
cp "$root/lisp/acl-library.lsp" assets/lisp/
cp "$root/docs/dynamic-blocks.md" "$root/docs/ai-prompts.md" assets/docs/
cp "$root"/docs/previews/*.png assets/docs/previews/
cp -r "$root/docs/previews/blocks" assets/docs/previews/

version="${ACL_VERSION:-$(git -C "$root" describe --tags --always --dirty 2>/dev/null || echo dev)}"
flags="-s -w -X main.version=$version"
mkdir -p dist

build() { # GOOS GOARCH output
  echo "building $3"
  CGO_ENABLED=0 GOOS=$1 GOARCH=$2 go build -trimpath -ldflags "$flags" -o "dist/$3" .
}
build windows amd64 ACL-Library.exe
if [ "${1:-}" = "all" ]; then
  build windows arm64 ACL-Library-arm64.exe
  build linux amd64 acl-library-linux
  build darwin arm64 acl-library-macos
fi
ls -l dist
