# Shared helpers for GhostDrive.spec and GhostDriveAgents.spec.
#
# core/ is never bundled: main.py and agents_launcher.py load it from disk
# with importlib, so PyInstaller cannot see what core imports. Instead of a
# hand-maintained hiddenimports list (which drifts and causes
# "ModuleNotFoundError right after sign-in"), we parse core/ with ast at
# build time and turn every third-party/stdlib import into a hidden import.
import ast
import importlib.util
import os
import re
import sys

from PyInstaller.utils.hooks import collect_dynamic_libs

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"


# ----------------------------------------------------------------------
# core/ import scanning
# ----------------------------------------------------------------------
def _py_files(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in ("__pycache__", "vault", "runtime_w", "runtime_m", "runtime_l")]
        for name in filenames:
            if name.endswith(".py"):
                yield os.path.abspath(os.path.join(dirpath, name))


def _local_index(core_dir):
    """Maps every module inside core/ by dotted path and by bare stem."""
    repo = os.path.dirname(core_dir)
    by_dotted, by_stem, local_names = {}, {}, {"core"}
    for path in _py_files(core_dir):
        rel = os.path.relpath(path, repo)[:-3].replace(os.sep, ".")
        if rel.endswith(".__init__"):
            rel = rel[: -len(".__init__")]
        by_dotted[rel] = path
        stem = os.path.splitext(os.path.basename(path))[0]
        by_stem.setdefault(stem, path)
        local_names.add(stem)
        # Every package dir name is importable as a bare name too, because
        # main.py puts core/ and core/Everything_else on sys.path.
        for part in os.path.relpath(os.path.dirname(path), repo).split(os.sep):
            local_names.add(part)
    return by_dotted, by_stem, local_names


def _imports_in(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            tree = ast.parse(f.read(), filename=path)
    except (SyntaxError, UnicodeDecodeError) as e:
        print(f"[spec] WARNING: could not parse {path}: {e}")
        return set(), set()
    absolute, relative = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                absolute.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                relative.add(node.module or "")
                continue
            if node.module:
                absolute.add(node.module)
                # "from PySide6 import QtWebEngineWidgets" imports a submodule.
                for alias in node.names:
                    if alias.name != "*":
                        absolute.add(f"{node.module}.{alias.name}")
    return absolute, relative


def _resolve_local(name, by_dotted, by_stem):
    if name in by_dotted:
        return by_dotted[name]
    for prefix in ("core.", "core.Everything_else.", "core.ui."):
        if prefix + name in by_dotted:
            return by_dotted[prefix + name]
    stem = name.rsplit(".", 1)[-1]
    return by_stem.get(stem)


def _importable(name):
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        # ModuleNotFoundError for "pkg.ClassName", or a parent that fails to import.
        return False


def scan_core_imports(repo_root, entry_dirs=None):
    """Return sorted hidden imports for everything core/ imports.

    entry_dirs: limit the scan to these folders (relative to repo_root) plus
    every core module they reach. None scans all of core/.
    """
    core_dir = os.path.join(repo_root, "core")
    by_dotted, by_stem, local_names = _local_index(core_dir)

    if entry_dirs is None:
        queue = list(_py_files(core_dir))
    else:
        queue = []
        for d in entry_dirs:
            queue.extend(_py_files(os.path.join(repo_root, d)))
        queue.append(os.path.join(core_dir, "paths.py"))

    seen_files, external = set(), set()
    while queue:
        path = queue.pop()
        if path in seen_files:
            continue
        seen_files.add(path)
        absolute, relative = _imports_in(path)
        for name in absolute:
            if name.split(".")[0] in local_names:
                target = _resolve_local(name, by_dotted, by_stem)
                if target and target not in seen_files:
                    queue.append(target)
            else:
                external.add(name)
        for name in relative:
            target = _resolve_local(name, by_dotted, by_stem) if name else None
            if target and target not in seen_files:
                queue.append(target)

    external.discard("__future__")
    hidden = sorted(n for n in external if _importable(n))
    # "from pkg import ClassName" also lands here; only report real gaps,
    # i.e. names whose parent module is not importable either.
    skipped = sorted(n for n in external - set(hidden)
                     if n.rsplit(".", 1)[0] not in hidden and not _importable(n.split(".")[0]))
    print(f"[spec] core scan: {len(seen_files)} files, {len(hidden)} hidden imports")
    if skipped:
        print(f"[spec] not importable on this OS (skipped): {', '.join(skipped)}")
    return hidden


# ----------------------------------------------------------------------
# llama.cpp native libraries
# ----------------------------------------------------------------------
# MSVC runtime DLLs that are NOT guaranteed on a clean Windows 10/11 install.
# api-ms-win-crt-* (UCRT) ships with Windows 10+ and is not listed here.
_VC_RUNTIME_RE = re.compile(r"^(msvcp140(_\w+)?|vcruntime140(_\w+)?|vcomp140|concrt140)\.dll$", re.I)


def _pe_imports(path):
    import pefile  # installed with PyInstaller on Windows

    pe = pefile.PE(path, fast_load=True)
    pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
    names = {e.dll.decode("ascii", "ignore") for e in getattr(pe, "DIRECTORY_ENTRY_IMPORT", [])}
    pe.close()
    return names


def _windows_vc_runtime(dll_paths, dest):
    """Bundles the MSVC runtime DLLs the llama.cpp DLLs import.

    Without this the app only works on PCs that happen to have the Visual C++
    Redistributable installed (vcomp140.dll in particular is often missing).
    """
    system32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
    needed, queue = set(), list(dll_paths)
    while queue:
        for name in _pe_imports(queue.pop()):
            low = name.lower()
            if _VC_RUNTIME_RE.match(low) and low not in needed:
                needed.add(low)
                src = os.path.join(system32, low)
                if os.path.isfile(src):
                    queue.append(src)  # msvcp140 itself pulls in vcruntime140
    out = []
    for name in sorted(needed):
        src = os.path.join(system32, name)
        if os.path.isfile(src):
            # llama_cpp loads with winmode=0 (legacy search order), which
            # checks the bundle root (SetDllDirectory) BEFORE System32 and
            # System32 before PATH. A copy in the root therefore beats an
            # outdated runtime on the user's PC; the lib/ copy is a backup.
            out.append((src, "."))
            out.append((src, dest))
        else:
            raise SystemExit(f"[spec] ERROR: llama.cpp needs {name} but it is not in {system32}")
    print(f"[spec] bundling MSVC runtime for llama.cpp: {', '.join(sorted(needed)) or 'none'}")
    return out


def llama_cpp_files():
    """(binaries, datas) for llama_cpp. Never copy the package dir as data:
    data entries skip dependency analysis and, on macOS, code signing."""
    import llama_cpp

    pkg_dir = os.path.dirname(llama_cpp.__file__)
    binaries = collect_dynamic_libs("llama_cpp")
    if not binaries:
        raise SystemExit(f"[spec] ERROR: no llama.cpp shared libraries found under {pkg_dir}")
    print("[spec] llama.cpp libs: " + ", ".join(os.path.basename(s) for s, _ in binaries))

    datas = []
    # Metal shader sources, if the build did not embed them.
    for dirpath, _, filenames in os.walk(pkg_dir):
        for name in filenames:
            if name.endswith((".metal", ".metallib")):
                rel = os.path.relpath(dirpath, os.path.dirname(pkg_dir))
                datas.append((os.path.join(dirpath, name), rel))

    if IS_WINDOWS:
        dlls = [s for s, _ in binaries if s.lower().endswith(".dll")]
        dest = binaries[0][1]  # same folder as llama.dll (llama_cpp/lib)
        binaries = binaries + _windows_vc_runtime(dlls, dest)
    return binaries, datas


def llama_cpp_hiddenimports():
    # llama_cpp.server needs fastapi/uvicorn and is never used here.
    return [
        "llama_cpp",
        "llama_cpp.llama",
        "llama_cpp.llama_cpp",
        "llama_cpp.llama_chat_format",
        "llama_cpp.llama_grammar",
        "llama_cpp.llama_tokenizer",
        "llama_cpp.llama_types",
        "llama_cpp.llama_cache",
        "llama_cpp.llama_speculative",
        "llama_cpp.llava_cpp",
        "llama_cpp.mtmd_cpp",
        "llama_cpp._ctypes_extensions",
        "llama_cpp._ggml",
        "llama_cpp._internals",
        "llama_cpp._logger",
        "llama_cpp._utils",
    ]


def filter_importable(names):
    return [n for n in names if _importable(n)]


MAC_INFO_PLIST = {
    "NSHighResolutionCapable": True,
    "LSBackgroundOnly": False,
    # Must match what the bundled wheels really need, or older Macs fail
    # with "Library not loaded" instead of a clear "requires macOS X".
    # Intel: 11.0 (PySide6 6.7). Apple Silicon: 12.0 (scipy/numba wheels).
    # CI sets MACOSX_DEPLOYMENT_TARGET per runner and verifies it.
    "LSMinimumSystemVersion": os.environ.get("MACOSX_DEPLOYMENT_TARGET", "12.0"),
    # macOS kills an app that opens the microphone without this key
    # (meeting_engine records audio through sounddevice).
    "NSMicrophoneUsageDescription": "GhostDrive records audio only when you start a meeting transcription.",
}
