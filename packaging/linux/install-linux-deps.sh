#!/usr/bin/env bash
# Installs the system libraries GhostDrive's bundled Qt and audio stack need.
# Everything else (Python, PySide6, torch, llama.cpp) ships inside the package.
set -e

SUDO=""
[ "$(id -u)" -ne 0 ] && SUDO="sudo"

if command -v apt-get >/dev/null 2>&1; then
    $SUDO apt-get update
    $SUDO apt-get install -y \
        libxcb-cursor0 libxkbcommon-x11-0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 \
        libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libxcb-xkb1 \
        libegl1 libgl1 libfontconfig1 libdbus-1-3 libportaudio2
elif command -v dnf >/dev/null 2>&1; then
    $SUDO dnf install -y xcb-util-cursor libxkbcommon-x11 xcb-util-wm xcb-util-image \
        xcb-util-keysyms xcb-util-renderutil mesa-libEGL mesa-libGL fontconfig dbus-libs portaudio
elif command -v pacman >/dev/null 2>&1; then
    $SUDO pacman -S --needed --noconfirm xcb-util-cursor libxkbcommon-x11 xcb-util-wm \
        xcb-util-image xcb-util-keysyms xcb-util-renderutil libglvnd fontconfig dbus portaudio
else
    echo "Unknown package manager. Install the Qt 6 xcb libraries (libxcb-cursor) and PortAudio." >&2
    exit 1
fi

echo "Done. Start GhostDrive with ./GhostDrive.sh"
