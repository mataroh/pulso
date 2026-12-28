#!/bin/sh
# Cria o comando `pulso` e o atalho no menu de apps. Desinstalar: ./install.sh --remove
set -e
here=$(cd "$(dirname "$0")" && pwd)
bin="$HOME/.local/bin/pulso"
app="${XDG_DATA_HOME:-$HOME/.local/share}/applications/pulso.desktop"

if [ -e "$bin" ] && [ ! -L "$bin" ]; then
    echo "$bin já existe e não é um link deste projeto; não vou mexer." >&2
    exit 1
fi
if [ "$1" = "--remove" ]; then
    rm -f "$bin" "$app"
    echo "pulso removido (a pasta $here continua aí)."
    exit 0
fi

missing=""
python3 -c "import numpy" 2>/dev/null || missing="$missing python3-numpy"
python3 -c "import PIL" 2>/dev/null || missing="$missing python3-pil"
python3 -c "import gi" 2>/dev/null || missing="$missing python3-gi"
python3 -c "import ctypes; ctypes.CDLL('libSDL2-2.0.so.0')" 2>/dev/null || missing="$missing libsdl2-2.0-0"
command -v pw-record >/dev/null || missing="$missing pipewire-bin"
if [ -n "$missing" ]; then
    echo "Faltam dependências. No Ubuntu/Debian:" >&2
    echo "  sudo apt install$missing" >&2
    exit 1
fi

mkdir -p "$(dirname "$bin")" "$(dirname "$app")"
ln -sfn "$here/bin/pulso" "$bin"
cat > "$app" <<END
[Desktop Entry]
Type=Application
Name=Pulso
Comment=Visualizador de música
Exec="$here/bin/pulso" --janela
Icon=multimedia-volume-control
Categories=AudioVideo;Audio;
StartupWMClass=pulso
END
echo "Pronto! Roda: pulso"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "(adiciona ~/.local/bin ao teu PATH)";; esac
