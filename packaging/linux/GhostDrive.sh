#!/usr/bin/env bash
# Launches GhostDrive from this folder.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ ! -x "$HERE/app/GhostDrive" ]; then
    echo "GhostDrive: $HERE/app/GhostDrive is missing. Extract the whole archive first." >&2
    exit 1
fi

# Qt 6 needs libxcb-cursor0 for its X11 backend, and it isn't bundled.
if [ -z "$WAYLAND_DISPLAY" ] && command -v ldconfig >/dev/null 2>&1 \
   && ! ldconfig -p 2>/dev/null | grep -q libxcb-cursor.so.0; then
    echo "GhostDrive: system library libxcb-cursor0 is missing." >&2
    echo "Run: $HERE/install-linux-deps.sh" >&2
    exit 1
fi

exec "$HERE/app/GhostDrive" "$@"
