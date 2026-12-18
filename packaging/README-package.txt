GhostDrive
==========

Everything GhostDrive needs is in this folder: Python, Qt, llama.cpp and
Whisper are bundled. Keep the folder together. You can copy the whole folder
to a USB drive, but don't move files out of it.

Windows
-------
1. If you downloaded the .zip, right-click it and choose "Extract All..." first.
   Running GhostDrive from inside the zip fails with "Failed to load Python DLL".
2. Double-click GhostDrive.bat (or app\GhostDrive.exe).
3. If SmartScreen says "Windows protected your PC", click "More info", then "Run anyway".

Or use GhostDrive-Setup.exe, which installs this same folder without admin
rights and adds a Start menu shortcut.

macOS
-----
1. Double-click the .zip to extract it.
2. Right-click "Open GhostDrive.command" and choose Open. It clears macOS's
   download quarantine on this folder and starts the app.
   After the first run you can open app/GhostDrive.app directly.

Linux
-----
1. tar -xzf GhostDrive-Linux-*.tar.gz
2. ./GhostDrive/install-linux-deps.sh   (once; installs Qt's X11 and audio libraries)
3. ./GhostDrive/GhostDrive.sh

Models
------
Model weights aren't included. Put GGUF files in core/Everything_else/models/
next to models.yaml. The app opens without them, but Chat, Council, Coding
and Ollie need them.

Your data
---------
Vaults, inventories, projects and health data are stored encrypted under
core/Everything_else/. Back up that folder before replacing GhostDrive with a
newer version.

Checking an install
-------------------
Run the app with --self-test to check that it can load all of its libraries:
    Windows:  app\GhostDrive.exe --self-test
    macOS:    app/GhostDrive.app/Contents/MacOS/GhostDrive --self-test
    Linux:    app/GhostDrive --self-test
