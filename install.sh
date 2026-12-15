#!/bin/sh
# Per-user install: ~/.local/bin/envdeck and a menu entry. Needs python, PySide6 and PyYAML.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
python3 -c 'import PySide6, yaml' || { echo "Install PySide6 and PyYAML first (Arch: pyside6 python-yaml)" >&2; exit 1; }
data=${XDG_DATA_HOME:-$HOME/.local/share}
mkdir -p "$data/envdeck/envdeck" "$data/applications" "$data/icons/hicolor/scalable/apps" "$HOME/.local/bin"
install -m644 "$here"/envdeck/*.py "$here"/envdeck/*.svg "$data/envdeck/envdeck/"
install -m644 "$here/envdeck.desktop" "$data/applications/"
install -m644 "$here/envdeck/envdeck.svg" "$data/icons/hicolor/scalable/apps/"
cat > "$HOME/.local/bin/envdeck" <<EOF
#!/bin/sh
PYTHONPATH="$data/envdeck" exec python3 -m envdeck "\$@"
EOF
chmod 755 "$HOME/.local/bin/envdeck"
echo "Installed. Start it with: envdeck"
