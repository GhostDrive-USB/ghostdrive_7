"""Verify a PyInstaller output folder carries every native library it needs.

Usage: python packaging/check_bundle.py dist/GhostDrive [dist/GhostDriveAgents ...]
       (on macOS pass the .app, e.g. dist/GhostDrive.app)

Errors (exit 1):
  * a llama_cpp library depends on something that is not in the bundle
  * Windows: a Visual C++ runtime DLL is imported but not bundled
    (works on the build machine, fails on PCs without the VC++ redist)
  * macOS: any library links an absolute path outside /usr/lib or /System
    (e.g. /opt/homebrew/...: exists on the CI runner, not on user Macs)
Warnings: unresolved dependencies of other files (often optional plugins).
"""
import os
import re
import subprocess
import sys

VC_RUNTIME = re.compile(r"^(msvcp140(_\w+)?|vcruntime140(_\w+)?|vcomp140|concrt140)\.dll$", re.I)
# DLLs that are part of every Windows 10/11 install.
WIN_OS = re.compile(
    r"^(api-ms-win-.*|ext-ms-.*|kernel32|kernelbase|user32|gdi32|gdiplus|advapi32|shell32|ole32|oleaut32|"
    r"comdlg32|comctl32|ws2_32|wsock32|winmm|version|shlwapi|setupapi|crypt32|bcrypt|ncrypt|secur32|"
    r"rpcrt4|imm32|uxtheme|dwmapi|dwrite|d2d1|d3d9|d3d11|d3d12|dxgi|dcomp|d3dcompiler_47|opengl32|glu32|"
    r"winspool\.drv|wtsapi32|userenv|netapi32|iphlpapi|dnsapi|mpr|psapi|dbghelp|ntdll|msvcrt|ucrtbase|"
    r"powrprof|authz|mf|mfplat|mfreadwrite|evr|mfuuid|propsys|hid|cfgmgr32|winhttp|wininet|urlmon|"
    r"normaliz|msimg32|usp10|credui|wldap32|avrt|ksuser|dxva2|mscms|shcore|wintrust|nsi|sspicli|"
    r"oleacc|winusb|bluetoothapis|d3d10warp|dbgeng|msacm32|mswsock|fwpuclnt|ntdsapi|ondemandconnroutehelper|"
    r"cabinet|esent|msi|tdh|pdh|wevtapi|virtdisk|bthprops\.cpl|xinput1_4|devobj|imagehlp|bcryptprimitives|combase|"
    r"dinput8|hhctrl\.ocx|mfc140u?|oledlg|odbc32|wer|winsta|samcli|logoncli|ntmarta|dsrole|clbcatq|dhcpcsvc|avicap32)(\.dll)?$",
    re.I,
)


def iter_files(root):
    for dirpath, _, filenames in os.walk(root):
        for name in filenames:
            yield os.path.join(dirpath, name)


# ---------------------------------------------------------------- Windows
def check_windows(root, errors, warnings):
    import pefile

    present = {os.path.basename(p).lower() for p in iter_files(root)}
    for path in iter_files(root):
        if not path.lower().endswith((".dll", ".pyd", ".exe")):
            continue
        try:
            pe = pefile.PE(path, fast_load=True)
            pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
            deps = {e.dll.decode("ascii", "ignore") for e in getattr(pe, "DIRECTORY_ENTRY_IMPORT", [])}
            pe.close()
        except pefile.PEFormatError:
            continue
        rel = os.path.relpath(path, root)
        critical = "llama_cpp" in rel
        for dep in deps:
            low = dep.lower()
            if low in present or WIN_OS.match(low):
                continue
            if VC_RUNTIME.match(low):
                errors.append(f"{rel}: needs {dep} (Visual C++ runtime) but it is not bundled")
            elif critical:
                errors.append(f"{rel}: needs {dep}, not found in bundle")
            elif not low.startswith(("python", "nvcuda", "cuda", "cudnn", "cublas")):
                warnings.append(f"{rel}: needs {dep}, not found in bundle or OS list")


# ---------------------------------------------------------------- macOS
MACHO_MAGIC = {b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe",
               b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"}


def is_macho(path):
    try:
        with open(path, "rb") as f:
            return f.read(4) in MACHO_MAGIC
    except OSError:
        return False


def _version(text):
    return tuple(int(x) for x in text.split("."))


def _minos(path):
    """Highest minimum-macOS version declared by any arch slice of a Mach-O."""
    out = subprocess.run(["otool", "-l", path], capture_output=True, text=True).stdout
    found, want_next = [], False
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("cmd LC_BUILD_VERSION") or line.startswith("cmd LC_VERSION_MIN_MACOSX"):
            want_next = True
        elif want_next and (line.startswith("minos ") or line.startswith("version ")):
            found.append(line.split()[1])
            want_next = False
    return max(found, key=_version) if found else None


def check_macos(root, errors, warnings):
    present = {os.path.basename(p) for p in iter_files(root)}
    target = os.environ.get("MACOSX_DEPLOYMENT_TARGET")
    for path in iter_files(root):
        if os.path.islink(path) or not is_macho(path):
            continue
        out = subprocess.run(["otool", "-L", path], capture_output=True, text=True).stdout
        rel = os.path.relpath(path, root)
        if target:
            minos = _minos(path)
            if minos and _version(minos) > _version(target):
                errors.append(f"{rel}: requires macOS {minos}, but the app declares {target} "
                              f"(LSMinimumSystemVersion). Raise the target or pin an older wheel.")
        critical = "llama_cpp" in rel or "libllama" in rel or "libggml" in rel
        for line in out.splitlines()[1:]:
            dep = line.strip().split(" (")[0]
            if not dep or dep.startswith(("/usr/lib/", "/System/")):
                continue
            base = os.path.basename(dep)
            if dep.startswith("@"):
                if base not in present and base != os.path.basename(path):
                    (errors if critical else warnings).append(f"{rel}: needs {dep}, not found in bundle")
            else:
                errors.append(f"{rel}: links absolute path {dep} (exists on the build machine only)")


# ---------------------------------------------------------------- Linux
def check_linux(root, errors, warnings):
    env = dict(os.environ)
    libdirs = sorted({os.path.dirname(p) for p in iter_files(root) if ".so" in os.path.basename(p)})
    env["LD_LIBRARY_PATH"] = os.pathsep.join(libdirs)
    for path in iter_files(root):
        if ".so" not in os.path.basename(path) or os.path.islink(path):
            continue
        out = subprocess.run(["ldd", path], capture_output=True, text=True, env=env).stdout
        rel = os.path.relpath(path, root)
        for line in out.splitlines():
            if "not found" in line:
                msg = f"{rel}: {line.strip()}"
                (errors if "llama_cpp" in rel else warnings).append(msg)


def main(paths):
    errors, warnings = [], []
    for root in paths:
        if not os.path.isdir(root):
            errors.append(f"{root}: does not exist")
            continue
        llama = [p for p in iter_files(root) if re.search(r"(^|[\\/])(lib)?llama\.(dll|dylib|so)$", p)]
        if not llama:
            errors.append(f"{root}: no llama shared library found in the bundle")
        if sys.platform == "win32":
            check_windows(root, errors, warnings)
        elif sys.platform == "darwin":
            check_macos(root, errors, warnings)
        else:
            check_linux(root, errors, warnings)

    for w in sorted(set(warnings)):
        print(f"WARNING: {w}")
    for e in sorted(set(errors)):
        print(f"ERROR: {e}")
    print(f"check_bundle: {len(set(errors))} error(s), {len(set(warnings))} warning(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1:]))
