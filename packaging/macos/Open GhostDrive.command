#!/bin/bash
# Opens GhostDrive. The build is not notarized by Apple, so macOS quarantines
# the download, refuses to open it, and may run it from a random read-only
# copy ("App Translocation") where it can't find its data folder. This clears
# the quarantine flag on this folder only, then opens the app.
cd "$(dirname "$0")" || exit 1
xattr -dr com.apple.quarantine . 2>/dev/null
open "app/GhostDrive.app"
