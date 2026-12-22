#!/usr/bin/env bash
# Build the browser version and zip it:  $DIST/ai-acrobat-web-<version>.zip
#
# Usage: packaging/web/package.sh [--skip-build]
#
# Needs: trunk (cargo install trunk --locked) and the wasm32-unknown-unknown target. The zip holds
# a self-contained static site in ai-acrobat-web-<version>/ that works from any URL path (any folder
# name). Hosting notes: packaging/web/README.md.
#
# The site holds the app's wasm gzipped and cut into parts (app/), started by the small
# pdfcraft-web-boot module (shipped as ai-acrobat-<hash>.js), so no file is larger than a part and
# the page can show download progress (studio/loader.js reads data-app-bytes). dist/web still holds
# the app as Trunk builds it, in one .wasm.
set -euo pipefail
# shellcheck source=../env.sh
. "$(dirname "${BASH_SOURCE[0]}")/../env.sh"
HERE="$ROOT/packaging/web"

if [[ "${1:-}" != "--skip-build" ]]; then
  command -v trunk >/dev/null || { echo "error: trunk not found (cargo install trunk --locked)" >&2; exit 1; }
<<<<<<< /tmp/m_o
  python3 "$ROOT/studio/build/prepare.py"
  (cd "$ROOT/apps/pdfcraft-web" && trunk build --release)
  (cd "$ROOT/apps/pdfcraft-web-boot" && trunk build --release)
=======
  (cd "$ROOT/apps/pdfcraft-web" && CARGO_PROFILE_RELEASE_CODEGEN_UNITS=1 trunk build --release)
>>>>>>> /tmp/m_t
fi

APP="$ROOT/dist/web"       # the app: index.html, wasm-bindgen glue, one .wasm
BOOT="$ROOT/dist/web-boot" # the page that ships, and the module that starts the app from parts
for site in "$APP" "$BOOT"; do
  [[ -f "$site/index.html" ]] || { echo "error: $site/index.html missing; run without --skip-build" >&2; exit 1; }
  # Paths must be relative so the site works under any prefix (public_url = "./" in Trunk.toml).
  if grep -Eq '(src|href)="/[^/]' "$site/index.html"; then
    echo "error: $site/index.html has root-absolute URLs; it would break when served from a sub-path" >&2
    exit 1
  fi
done

# Size limit: some hosts and CDNs reject single files over 25 MiB; parts stay well under it.
PART_BYTES="${AI_ACROBAT_WEB_PART_BYTES:-20971520}" # 20 MiB

WASM=""
for wasm in "$APP"/*_bg.wasm; do
  [[ -f "$wasm" ]] || continue
  case "$(basename "$wasm")" in *worker*) continue ;; esac # a worker built beside the app is not the app
  [[ -z "$WASM" ]] || { echo "error: more than one .wasm in $APP; remove it and run without --skip-build" >&2; exit 1; }
  WASM="$wasm"
done
[[ -n "$WASM" ]] || { echo "error: no .wasm in $APP" >&2; exit 1; }
STEM="$(basename "$WASM" _bg.wasm)" # pdfcraft-web-<content hash>
GLUE="$APP/$STEM.js"
[[ -f "$GLUE" ]] || { echo "error: $GLUE missing" >&2; exit 1; }
# The shipped parts carry the product name: ai-acrobat-<content hash>.part-aa, ...
PART_STEM="ai-acrobat-${STEM#pdfcraft-web-}"

NAME="ai-acrobat-web-$VERSION"
WORK="$CARGO_TARGET_DIR/web-package"
rm -rf "$WORK"
mkdir -p "$WORK/$NAME/app"
cp -R "$BOOT/." "$WORK/$NAME/"
# Fonts the app fetches on demand from ./fonts/ (craft-fonts builds only).
if [[ -d "$APP/fonts" ]]; then cp -R "$APP/fonts" "$WORK/$NAME/"; fi
# The app's glue by its content hash, named in parts.txt (`# loader …`): a fixed name could come
# from the browser's cache, or stay behind on the server, and an old glue can't start a new wasm.
# The fixed name stays too, for a page from before (its boot module imports that).
GLUE_NAME="ai-acrobat-${STEM#pdfcraft-web-}.js"
cp "$GLUE" "$WORK/$NAME/app/$GLUE_NAME"
# JavaScript the glue imports by relative path (wasm-bindgen snippets: eframe's text input helper).
if [ -d "$APP/snippets" ]; then cp -R "$APP/snippets" "$WORK/$NAME/app/"; fi
# The OCR worker Trunk builds beside the app: the app starts it by its loader's name next to the page.
for f in "$APP"/pdfcraft-ocr-worker*; do [ -f "$f" ] && cp "$f" "$WORK/$NAME/"; done
# The app finds the worker by a <meta> its build writes into the app's page (cargo xtask web-worker-link): ours gets it too.
OCR_META="$(grep -o '<meta name="pdfcraft-ocr-worker"[^>]*>' "$APP/index.html" | head -n 1 || true)"
if [ -n "$OCR_META" ]; then
  python3 - "$WORK/$NAME/index.html" "$OCR_META" <<'PY'
import sys
path, meta = sys.argv[1], sys.argv[2]
html = open(path, encoding="utf-8").read()
if meta not in html:
    open(path, "w", encoding="utf-8").write(html.replace("</head>", "  " + meta + "\n</head>", 1))
PY
fi
cp "$GLUE" "$WORK/$NAME/app/ai-acrobat.js"
# The parts keep the content hash, so they can be cached forever. Their extension is one no server
# knows: a server that recognised gzip might decode or label it, and the page inflates the parts.
gzip -9 -n -c "$WASM" | (cd "$WORK/$NAME/app" && split -b "$PART_BYTES" - "$PART_STEM.part-")
{
  echo "ai-acrobat-parts 1"
  echo "# loader $GLUE_NAME"
  for part in "$WORK/$NAME/app/$PART_STEM".part-*; do basename "$part"; done
} >"$WORK/$NAME/app/parts.txt"
size() { wc -c <"$1" | tr -d ' '; }
wasm_bytes=$(size "$WASM")
gzip_bytes=$(cat "$WORK/$NAME/app/$PART_STEM".part-* | wc -c | tr -d ' ')
# The page shows download progress against this total (studio/loader.js).
sed -i.bak "s/data-app-bytes=\"0\"/data-app-bytes=\"$gzip_bytes\"/" "$WORK/$NAME/index.html" && rm -f "$WORK/$NAME/index.html.bak"
grep -q "data-app-bytes=\"$gzip_bytes\"" "$WORK/$NAME/index.html" || { echo "error: the page does not know the download size" >&2; exit 1; }
part_count=$(($(wc -l <"$WORK/$NAME/app/parts.txt") - 2))
echo "$(basename "$WASM"): $wasm_bytes bytes, shipped as $gzip_bytes bytes of gzip in $part_count part(s) of up to $PART_BYTES"
# Sample server config (MIME types); harmless where unused.
cp "$HERE/.htaccess" "$WORK/$NAME/" 2>/dev/null || true
copy_docs "$WORK/$NAME"
rm -f "$DIST/$NAME.zip"
(cd "$WORK" && zip -qr9 "$DIST/$NAME.zip" "$NAME")
echo "wrote $DIST/$NAME.zip"
ls -lh "$DIST/$NAME.zip"
