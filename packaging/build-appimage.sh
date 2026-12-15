#!/bin/sh
# Build dist/EnvDeck-<version>-x86_64.AppImage: the app with its own Python and Qt (PySide6),
# so it runs on any x86_64 distro without installing anything.
#
#   packaging/build-appimage.sh            build (downloads tools into build/, reused next time)
#
# Downloads (official sources): python-build-standalone (astral-sh), PySide6-Essentials and PyYAML (PyPI),
# appimagetool (AppImage project).
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$here/envdeck/__init__.py")
PY_TAG=20261211
PY_VER=3.12.16
PYSIDE_VER=6.12.1
YAML_VER=6.0.4
build="$here/build"
appdir="$build/AppDir"
dist="$here/dist"
mkdir -p "$build/downloads" "$dist"

fetch() {  # url file
    f="$build/downloads/$2"
    [ -s "$f" ] && return 0
    curl -fL --retry 3 -o "$f.part" "$1"
    mv "$f.part" "$f"
}
fetch "https://github.com/astral-sh/python-build-standalone/releases/download/$PY_TAG/cpython-$PY_VER%2B$PY_TAG-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz" python.tar.gz
fetch "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage" appimagetool
chmod +x "$build/downloads/appimagetool"

echo "== AppDir"
rm -rf "$appdir"
mkdir -p "$appdir/usr/share/envdeck"
tar -xzf "$build/downloads/python.tar.gz" -C "$appdir/usr"     # -> usr/python
py="$appdir/usr/python/bin/python3"
"$py" -I -m pip install --quiet --no-cache-dir --disable-pip-version-check "PySide6-Essentials==$PYSIDE_VER" "PyYAML==$YAML_VER"

echo "== trim"
site=$("$py" -I -c "import sysconfig; print(sysconfig.get_paths()['purelib'])")
q="$site/PySide6"
# Only QtCore / QtGui / QtWidgets / QtSvg are used: drop QML / Quick / designer tools and their libraries.
rm -rf "$q/qml" "$q/translations" "$q/include" "$q/typesystems" "$q/glue" "$q/scripts" "$q/doc" \
       "$q/assistant" "$q/designer" "$q/linguist" "$q/lupdate" "$q/lrelease" "$q/qmlformat" "$q/qmllint" \
       "$q/qmlls" "$q/balsam"* "$q/Qt/lib/cmake" "$q/Qt/libexec" "$q/Qt/metatypes" "$q/Qt/qml" "$q/Qt/translations"
for m in Quick Qml QmlModels QmlWorkerScript QmlMeta QuickControls2 QuickTemplates2 QuickWidgets QuickTest QuickShapes \
         QuickParticles QuickDialogs2 QuickLayouts QuickEffects QuickVectorImage Designer DesignerComponents UiTools \
         Help Sql Test Concurrent Pdf PdfQuick PdfWidgets OpenGLWidgets Network Xml ShaderTools LabsSettings \
         LabsQmlModels LabsPlatform LabsFolderListModel LabsAnimation LabsSharedImage LabsWavefrontMesh; do
    rm -f "$q/Qt/lib/libQt6$m.so"* "$q/Qt$m."*.so "$q/Qt$m.pyi"
done
rm -rf "$q/Qt/plugins/qmltooling" "$q/Qt/plugins/sqldrivers" "$q/Qt/plugins/designer" "$q/Qt/plugins/networkinformation" \
       "$q/Qt/plugins/tls" "$q/Qt/plugins/qmllint" "$q/Qt/plugins/scenegraph"
find "$q" -name "*.pyi" -delete
lib="$appdir/usr/python/lib/python3.12"
rm -rf "$lib/test" "$lib/idlelib" "$lib/tkinter" "$lib/turtledemo" "$lib/ensurepip" "$lib/lib2to3" \
       "$lib/pydoc_data" "$site/pip" "$site/pip-"* "$appdir/usr/python/lib/libtcl"* "$appdir/usr/python/lib/libtk"* \
       "$appdir/usr/python/lib/tcl"* "$appdir/usr/python/lib/tk"* "$appdir/usr/python/include" "$appdir/usr/python/share"
find "$appdir/usr/python" -name "__pycache__" -type d -prune -exec rm -rf {} +
"$py" -I -m compileall -q -j0 "$appdir/usr/python/lib" >/dev/null || true

echo "== app"
mkdir -p "$appdir/usr/share/envdeck/envdeck"
cp "$here"/envdeck/*.py "$here"/envdeck/*.svg "$appdir/usr/share/envdeck/envdeck/"
cp "$here/LICENSE" "$appdir/usr/share/envdeck/"
# -I leaves the script's own folder off the module path, so this puts it back
cat > "$appdir/usr/share/envdeck/run.py" <<'PY'
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from envdeck.app import main  # noqa: E402

sys.exit(main())
PY
cp "$here/envdeck/envdeck.svg" "$appdir/envdeck.svg"
mkdir -p "$appdir/usr/share/icons/hicolor/scalable/apps" "$appdir/usr/share/applications"
cp "$here/envdeck/envdeck.svg" "$appdir/usr/share/icons/hicolor/scalable/apps/envdeck.svg"
cp "$here/envdeck.desktop" "$appdir/envdeck.desktop"
cp "$appdir/envdeck.desktop" "$appdir/usr/share/applications/"
cat > "$appdir/AppRun" <<'RUN'
#!/bin/sh
HERE=$(dirname "$(readlink -f "$0")")
# -I: ignore the user's PYTHONPATH / site-packages, use only what is bundled
exec "$HERE/usr/python/bin/python3" -I "$HERE/usr/share/envdeck/run.py" "$@"
RUN
chmod +x "$appdir/AppRun"

echo "== appimagetool"
out="$dist/EnvDeck-$VERSION-x86_64.AppImage"
rm -f "$out"
ARCH=x86_64 "$build/downloads/appimagetool" --appimage-extract-and-run --no-appstream "$appdir" "$out" >/dev/null 2>"$build/appimagetool.log" \
    || { cat "$build/appimagetool.log"; exit 1; }
chmod +x "$out"
echo "Built $out ($(du -h "$out" | cut -f1))"
