"""
mplab_project.py -- the MPLAB VS Code projects of the repository and a headless build of them

Every firmware project (mb_float.X, bootloader.X, the projects of the export tab) is an MPLAB Extensions for VS Code project:
the project description is <project>/.vscode/<name>.mplab.json (device, DFP, toolchain options, file set, post build step).
VS Code builds it with CMake (the extension writes cmake/ and _build/, the image goes to out/<name>/<name>.elf / .hex).

build() compiles the same project without VS Code and without CMake: XC-DSC is called directly with the options the
extension generates from the same .mplab.json (same flags, same object order -> the same hex), production build
(no __DEBUG / __MPLAB_DEBUG symbols, as MPLAB X's "production" image).  The objects go to _build/<name>/<conf>.production,
the outputs next to the VS Code ones in out/<name>/.  The post build step of the applications (mdfu/postBuild, the MDFU
update image <name>.bin for the boot loader) is done with boot_image.py, so hexmate is not needed.

Options the headless build does not know raise ProjectError (the build would silently differ from VS Code's otherwise).
"""
from __future__ import annotations

import concurrent.futures
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from typing import Callable, Dict, Iterable, List, Optional, Tuple

PROJECT_DIR = ".vscode"
PROJECT_SUFFIX = ".mplab.json"
GENERATED_DIRS = ("_build", "out", "cmake")              # written by VS Code / build(), not part of the project
LEGACY_DIRS = ("build", "dist", "debug", ".generated_files", "nbproject")   # MPLAB X, removed when a project is converted
_SKIP_DIRS = set(GENERATED_DIRS) | set(LEGACY_DIRS) | {PROJECT_DIR, ".git", "__pycache__", ".closedloop"}


class ProjectError(RuntimeError):
    pass


# ---------------------------------------------------------------------------------------------------------- the file
def project_file(proj: str) -> str:
    """<proj>/.vscode/<name>.mplab.json; ProjectError when there is none or more than one"""
    found = sorted(glob.glob(os.path.join(proj, PROJECT_DIR, "*" + PROJECT_SUFFIX)))
    if len(found) != 1:
        raise ProjectError(f"{proj}: no MPLAB VS Code project (.vscode/*.mplab.json)" if not found else
                           f"{proj}: more than one project file in .vscode: {', '.join(map(os.path.basename, found))}")
    return found[0]


def is_project(proj: str) -> bool:
    try:
        project_file(proj)
        return True
    except ProjectError:
        return False


def project_name(proj: str) -> str:
    return os.path.basename(project_file(proj))[:-len(PROJECT_SUFFIX)]


def load(proj: str) -> dict:
    with open(project_file(proj), encoding="utf-8") as fh:
        return json.load(fh)


def dumps(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def save(proj: str, data: dict, name: Optional[str] = None) -> str:
    """write the project file (name: for a new project; default the existing file)"""
    path = os.path.join(proj, PROJECT_DIR, name + PROJECT_SUFFIX) if name else project_file(proj)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(dumps(data))
    return path


def configuration(data: dict, conf: str = "default") -> dict:
    for c in data.get("configurations", []):
        if c.get("name") == conf:
            return c
    raise ProjectError(f"configuration '{conf}' not in the project")


def property_group(data: dict, name: str) -> dict:
    for g in data.get("propertyGroups", []):
        if g.get("name") == name:
            return g
    raise ProjectError(f"property group '{name}' not in the project")


def toolchain_properties(data: dict, conf: str = "default") -> dict:
    return property_group(data, configuration(data, conf)["toolchain"]).setdefault("properties", {})


def file_set(data: dict, conf: str = "default") -> dict:
    name = configuration(data, conf)["fileSet"]
    for fs in data.get("fileSets", []):
        if fs.get("name") == name:
            return fs
    raise ProjectError(f"file set '{name}' not in the project")


# ---------------------------------------------------------------------------------------------------------- device
def device(proj: str, conf: str = "default") -> Optional[str]:
    """target device (e.g. dsPIC33AK512MC510), None when the folder is no project"""
    try:
        return configuration(load(proj), conf).get("device") or None
    except (ProjectError, OSError, ValueError):
        return None


def set_device(data: dict, dev: str) -> bool:
    changed = False
    for c in data.get("configurations", []):
        if c.get("device") != dev:
            c["device"] = dev
            changed = True
    return changed


def set_linker_script(data: dict, gld: str) -> bool:
    """explicit linker script entries of the file sets -> gld (glob patterns such as '*{.c,.gld}' pick it up anyway)"""
    changed = False
    for fs in data.get("fileSets", []):
        files = fs.get("files", [])
        for i, f in enumerate(files):
            if isinstance(f, str) and f.lower().endswith(".gld") and not re.search(r"[*?{\[]", f):
                new = (os.path.dirname(f) + "/" + gld).lstrip("/") if "/" in f else gld
                if new != f:
                    files[i] = new
                    changed = True
    return changed


# ---------------------------------------------------------------------------------------------------------- files
def _expand_braces(pattern: str) -> List[str]:
    m = re.search(r"\{([^{}]*)\}", pattern)
    if not m:
        return [pattern]
    out = []
    for alt in m.group(1).split(","):
        out += _expand_braces(pattern[:m.start()] + alt + pattern[m.end():])
    return out


def _glob_regex(pattern: str) -> "re.Pattern":
    rx, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            rx += r"(?:[^/.][^/]*/)*"
            i += 3
        elif pattern.startswith("**", i):
            rx += r"(?:[^/.][^/]*(?:/[^/.][^/]*)*)?"
            i += 2
        elif pattern[i] == "*":
            rx += r"(?:[^/.][^/]*)?" if (i == 0 or pattern[i - 1] == "/") else r"[^/]*"
            i += 1
        elif pattern[i] == "?":
            rx += r"[^/]"
            i += 1
        else:
            rx += re.escape(pattern[i])
            i += 1
    return re.compile(rx + r"\Z", re.I if os.name == "nt" else 0)


def _all_files(proj: str) -> List[str]:
    out = []
    for dirpath, dirnames, filenames in os.walk(proj):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
        rel_dir = os.path.relpath(dirpath, proj).replace("\\", "/")
        for fn in sorted(filenames):
            out.append(fn if rel_dir == "." else f"{rel_dir}/{fn}")
    return out


def _patterns(data: dict, fs: dict, seen: Optional[set] = None) -> Tuple[List[str], List[str]]:
    """(include patterns, exclude patterns) of a file set, nested {"fileSet": name} entries resolved"""
    seen = seen if seen is not None else set()
    seen.add(fs.get("name"))
    inc, exc = [], []
    for f in fs.get("files", []):
        if isinstance(f, dict) and "fileSet" in f:
            if f["fileSet"] in seen:
                continue
            sub = next((x for x in data.get("fileSets", []) if x.get("name") == f["fileSet"]), None)
            if sub is None:
                raise ProjectError(f"file set '{f['fileSet']}' not in the project")
            i2, e2 = _patterns(data, sub, seen)
            inc += i2
            exc += e2
        elif isinstance(f, str):
            p = f[1:] if f.startswith("!") else f
            p = p.replace("\\", "/")
            while p.startswith("./"):
                p = p[2:]
            (exc if f.startswith("!") else inc).append(p)
    return inc, exc


def files(proj: str, conf: str = "default", data: Optional[dict] = None) -> List[str]:
    """every file of the project's file set (relative, '/', sorted), the glob patterns expanded like the extension does"""
    data = data if data is not None else load(proj)
    inc, exc = _patterns(data, file_set(data, conf))
    inc_rx = [_glob_regex(p) for pat in inc for p in _expand_braces(pat)]
    exc_rx = [_glob_regex(p) for pat in exc for p in _expand_braces(pat)]
    return [f for f in _all_files(proj) if any(r.match(f) for r in inc_rx) and not any(r.match(f) for r in exc_rx)]


def _by_ext(names: Iterable[str], exts: Tuple[str, ...]) -> List[str]:
    return [f for f in names if os.path.splitext(f)[1] in exts]


def sources(proj: str, conf: str = "default", data: Optional[dict] = None) -> List[str]:
    """compiled files (.c, .s, .S)"""
    return _by_ext(files(proj, conf, data), (".c", ".s", ".S"))


def linker_script(proj: str, conf: str = "default", data: Optional[dict] = None) -> Optional[str]:
    gld = _by_ext(files(proj, conf, data), (".gld", ".ld"))
    if len(gld) > 1:
        raise ProjectError(f"{proj}: more than one linker script in the project: {', '.join(gld)}")
    return gld[0] if gld else None


def libraries(proj: str, conf: str = "default", data: Optional[dict] = None) -> List[str]:
    return _by_ext(files(proj, conf, data), (".a",))


# ---------------------------------------------------------------------------------------------------------- outputs
def image_path(proj: str, ext: str = ".elf", conf: str = "default", data: Optional[dict] = None) -> str:
    """out/<name>/<name>.elf (the configuration's imagePath) with another extension: .hex, .bin (MDFU image), .map"""
    data = data if data is not None else load(proj)
    ip = configuration(data, conf).get("imagePath") or f"./out/{project_name(proj)}/{conf}.elf"
    return os.path.normpath(os.path.join(proj, os.path.splitext(ip)[0] + ext))


def output_dir(proj: str, conf: str = "default") -> str:
    return os.path.dirname(image_path(proj, conf=conf))


def newest_output(proj: str, exts: Tuple[str, ...] = (".hex", ".bin")) -> str:
    """newest build output with one of the extensions in out/ (VS Code or build()), '' when not built"""
    try:
        d = output_dir(proj)
    except (ProjectError, OSError, ValueError):
        return ""
    best, best_t = "", -1.0
    for p in glob.glob(os.path.join(d, "*")):
        if os.path.splitext(p)[1] in exts:
            t = os.path.getmtime(p)
            if t > best_t or (t == best_t and p.endswith(".bin")):
                best, best_t = p, t
    return best


def remove_objects(proj: str) -> bool:
    """delete the object files of VS Code's and of build()'s builds (_build/) and MPLAB X leftovers (build/, debug/,
    .generated_files/) - the next build compiles everything; out/ stays"""
    removed = False
    for d in ("_build", "build", "debug", ".generated_files"):
        p = os.path.join(proj, d)
        if os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)
            removed = True
    return removed


# ---------------------------------------------------------------------------------------------------------- tools
def _version_key(path: str) -> Tuple:
    return tuple(int(x) for x in re.findall(r"\d+", path))


def find_compiler(provider: str = "") -> Optional[str]:
    """bin directory of XC-DSC (the version of the toolchain provider 'microchip.toolchains:xc-dsc@4.00.00' if installed)"""
    roots = sorted(glob.glob("C:/Program Files/Microchip/xc-dsc/v*/bin"), key=_version_key)
    roots = [r for r in roots if os.path.exists(os.path.join(r, "xc-dsc-gcc.exe"))]
    m = re.search(r"@(\d+)\.(\d+)", provider or "")
    if m:
        want = f"v{int(m.group(1))}.{m.group(2)}"
        for r in roots:
            if os.path.basename(os.path.dirname(r)).lower() == want:
                return r
    return roots[-1] if roots else None


def pack_dirs() -> List[str]:
    """pack repositories: the one of VS Code (~/.mchp_packs), then those of MPLAB X installations"""
    out = [os.path.expanduser("~/.mchp_packs")]
    out += sorted(glob.glob("C:/Program Files/Microchip/MPLABX/*/packs"), key=_version_key, reverse=True)
    return [d for d in out if os.path.isdir(d)]


def find_dfp(pack: dict) -> Optional[str]:
    """folder of a device pack {"name", "vendor", "version"}"""
    for root in pack_dirs():
        p = os.path.join(root, pack.get("vendor", "Microchip"), pack["name"], pack["version"])
        if os.path.isdir(p):
            return p
    return None


# ---------------------------------------------------------------------------------------------------------- flags
# options without a mapping below must have these values (they add no flag); anything else is refused, see the module doc
_NEUTRAL = {
    "compiler.cast-align": False, "compiler.code-model": "default", "compiler.const-model": "default",
    "compiler.disable-instruction-scheduling": False, "compiler.enable-ansi-std": False, "compiler.enable-ansi-warnings": False,
    "compiler.enable-fatal-warnings": False, "compiler.enable-large-arrays": False, "compiler.enable-procedural-abstraction": False,
    "compiler.enable-short-double": False, "compiler.enable-unroll-loops": False, "compiler.expand-pragma-config": False,
    "compiler.isolate-each-function": False, "compiler.oXC16gcc-cnsts-mauxflash": False, "compiler.oXC16gcc-data-sects": False,
    "compiler.oXC16gcc-large-aggregate": False, "compiler.oXC16gcc-mauxflash": False, "compiler.oXC16gcc-near-chars": False,
    "compiler.oXC16gcc-no-isr-warn": False, "compiler.post-instruction-scheduling": "default",
    "compiler.pre-instruction-scheduling": "default", "compiler.use-cci": False, "compiler.use-iar": False,
    "assembler.expand-macros": False, "assembler.false-conditionals": False, "assembler.keep-locals": False,
    "assembler.list-assembly": False, "assembler.list-section-info": False, "assembler.list-source": False,
    "assembler.list-symbols": False, "assembler.oXC16asm-list-to-file": False, "assembler.omit-debug-dirs": False,
    "assembler.omit-forms": False, "assembler.relax": False,
    "linker.additional-options-use-response-files": False, "linker.boot-eeprom": "no_eeprom", "linker.boot-flash": "no_flash",
    "linker.boot-ram": "no_ram", "linker.boot-write-protect": "no_write_protect", "linker.create-vtable": True,
    "linker.enable-check-sections": False, "linker.enable-vtable-1": False, "linker.enable-vtable-2": False,
    "linker.enable-vtable-3": False, "linker.fill-flash-options-how": "0", "linker.fill-flash-options-inc-const": "1",
    "linker.fill-flash-options-what": "0", "linker.fill-vtable": True, "linker.general-code-protect": "no_code_protect",
    "linker.general-write-protect": "no_write_protect", "linker.generate-cross-reference-file": False,
    "linker.no-ivt": False, "linker.oXC16ld-nostdlib": False, "linker.psv-override": False,
    "linker.secure-eeprom": "no_eeprom", "linker.secure-flash": "no_flash", "linker.secure-ram": "no_ram",
    "linker.secure-write-protect": "no_write_protect", "linker.vtable-number-1": "1", "linker.vtable-number-2": "0",
    "linker.vtable-number-3": "0", "linker.vtable-type-1": "--ivt=", "linker.vtable-type-2": "--ivt=",
    "linker.vtable-type-3": "--ivt=", "linker.warn-section-align": False,
    "archiver.additional-options-chop-files": False, "coverage.stack-guidance": False, "global.combine-sourcefiles": False,
    "global.dual-boot-partition": "0", "global.fast-math": False, "global.generic-16-bit": False, "global.legacy-libc": True,
    "global.mpreserve-all": False, "global.output-file-format": "elf", "global.preserve-all": False,
    "global.relaxed-math": False, "global.save-temps": False,
}
_IGNORED = {"compiler.keep-inline", "global.omit-pack-options"}          # no flag in the extension's build either
_MAPPED = {
    "compiler.data-model", "compiler.scalar-model", "compiler.optimization-level", "compiler.enable-omit-frame-pointer",
    "compiler.oXC16gcc-smar-io-lvl", "compiler.enable-all-warnings", "compiler.oXC16gcc-sfr-warn", "compiler.enable-symbols",
    "compiler.extra-include-directories", "compiler.appendMe",
    "assembler.extra-include-directories-for-assembler", "assembler.extra-include-directories-for-preprocessor",
    "assembler.appendMe",
    "linker.linker-stack", "linker.stack-size", "linker.enable-data-init", "linker.enable-pack-data", "linker.enable-handles",
    "linker.remove-unused-sections", "linker.oXC16ld-fill-upper", "linker.oXC16ld-stackguard", "linker.extra-lib-directories",
    "linker.oXC16ld-force-link", "linker.oXC16ld-no-smart-io", "linker.report-memory-usage", "linker.appendMe",
    "global.common-include-directories",
}
_DATA_MODEL = {"default": [], "large-data": ["-mlarge-data"], "small-data": ["-msmall-data"]}
_SCALAR_MODEL = {"default": [], "small-scalar": ["-msmall-scalar"], "large-scalar": ["-mlarge-scalar"]}


def _dirs(value) -> List[str]:
    if isinstance(value, list):
        return [str(v) for v in value if str(v).strip()]
    return [d for d in str(value or "").split(";") if d.strip()]


def _list(value) -> List[str]:
    return [str(v) for v in value] if isinstance(value, list) else ([str(value)] if value else [])


def check_properties(props: dict) -> None:
    bad = [f"{k} = {v!r}" for k, v in props.items()
           if k not in _MAPPED and k not in _IGNORED and (k not in _NEUTRAL or _NEUTRAL[k] != v)]
    if "compiler.data-model" in props and props["compiler.data-model"] not in _DATA_MODEL:
        bad.append(f"compiler.data-model = {props['compiler.data-model']!r}")
    if "compiler.scalar-model" in props and props["compiler.scalar-model"] not in _SCALAR_MODEL:
        bad.append(f"compiler.scalar-model = {props['compiler.scalar-model']!r}")
    if bad:
        raise ProjectError("the headless build does not know these project options (build the project in VS Code): " + "; ".join(bad))


class _Cmd:
    """command lines of one configuration, the way the extension's CMake files build it"""

    def __init__(self, proj: str, conf: str = "default", production: bool = True):
        self.proj = os.path.abspath(proj)
        self.data = load(self.proj)
        self.name = project_name(self.proj)
        self.conf = conf
        self.production = production
        c = configuration(self.data, conf)
        self.device = c.get("device") or ""
        if not self.device.lower().startswith("dspic33"):
            raise ProjectError(f"{self.proj}: device '{self.device}' - the headless build supports dsPIC33 (XC-DSC) only")
        tc = property_group(self.data, c["toolchain"])
        if "xc-dsc" not in tc.get("provider", ""):
            raise ProjectError(f"{self.proj}: toolchain {tc.get('provider')} - the headless build supports XC-DSC only")
        self.props = tc.get("properties", {})
        check_properties(self.props)
        self.bin = find_compiler(tc.get("provider", ""))
        if not self.bin:
            raise ProjectError("XC-DSC not found (C:/Program Files/Microchip/xc-dsc)")
        packs = c.get("packs") or []
        if not packs:
            raise ProjectError(f"{self.proj}: no device pack in the configuration")
        dfp = find_dfp(packs[0])
        if not dfp:
            raise ProjectError(f"device pack {packs[0]['name']} {packs[0]['version']} not installed (VS Code: MPLAB Packs; "
                               f"searched {', '.join(pack_dirs())})")
        self.mdfp = "-mdfp=" + os.path.join(dfp, "xc16").replace("\\", "/")
        if c.get("preBuildSteps"):
            raise ProjectError(f"{self.proj}: pre build steps are not supported by the headless build")
        self.post_steps = list(c.get("postBuildSteps") or [])
        self.files = files(self.proj, conf, self.data)
        self.gld = linker_script(self.proj, conf, self.data)
        if not self.gld:
            raise ProjectError(f"{self.proj}: no linker script in the project")
        self.obj_dir = os.path.join(self.proj, "_build", self.name, f"{conf}.{'production' if production else 'debug'}")
        self.elf = image_path(self.proj, ".elf", conf, self.data)
        self.out_dir = os.path.dirname(self.elf)

    def _abs(self, rel: str) -> str:
        return os.path.normpath(os.path.join(self.proj, rel)).replace("\\", "/")

    def _inc(self, *keys: str) -> List[str]:
        out = []
        for k in keys:
            out += ["-I" + self._abs(d) for d in _dirs(self.props.get(k))]
        return out

    def _defs(self, debug_def: str) -> List[str]:
        return ["-DXPRJ_default=" + self.conf] + ([] if self.production else ["-D" + debug_def])

    def _wa(self) -> str:
        syms = ["--defsym=__MPLAB_BUILD=1"] + ([] if self.production else ["--defsym=__MPLAB_DEBUG=1", "--defsym=__DEBUG=1"])
        relax = [] if self.props.get("assembler.relax") else ["--no-relax"]
        return "-Wa," + ",".join(syms + ["-g"] + relax)

    def compile_c(self, src: str) -> List[str]:
        p = self.props
        opts = (["-g"] if p.get("compiler.enable-symbols", True) else []) + ["-mcpu=" + self.device[len("dsPIC"):]]
        opts += _DATA_MODEL[p.get("compiler.data-model", "default")] + _SCALAR_MODEL[p.get("compiler.scalar-model", "default")]
        if str(p.get("compiler.optimization-level", "")).strip():
            opts.append("-O" + str(p["compiler.optimization-level"]))
        if p.get("compiler.enable-omit-frame-pointer"):
            opts.append("-fomit-frame-pointer")
        if str(p.get("compiler.oXC16gcc-smar-io-lvl", "")).strip():
            opts.append("-msmart-io=" + str(p["compiler.oXC16gcc-smar-io-lvl"]))
        if p.get("compiler.enable-all-warnings"):
            opts.append("-Wall")
        if not p.get("compiler.oXC16gcc-sfr-warn", False):
            opts.append("-msfr-warn=off")
        opts += _list(p.get("compiler.appendMe")) + [self.mdfp]
        return (self._defs("__DEBUG") + self._inc("global.common-include-directories", "compiler.extra-include-directories")
                + ["-x", "c"] + opts)

    def compile_asm(self, src: str) -> List[str]:
        here = ["-I" + os.path.dirname(self._abs(src))]          # .include relative to the file
        if src.endswith(".S"):
            inc = self._inc("assembler.extra-include-directories-for-preprocessor", "global.common-include-directories",
                            "assembler.extra-include-directories-for-assembler")
            lead = ["-x", "assembler-with-cpp"]
        else:
            inc = self._inc("global.common-include-directories", "assembler.extra-include-directories-for-assembler")
            lead = []
        return (self._defs("__DEBUG=1") + here + inc + lead + ["-g", "-mcpu=" + self.device[len("dsPIC"):], self._wa()]
                + _list(self.props.get("assembler.appendMe")) + [self.mdfp])

    def link(self) -> List[str]:
        p = self.props
        wl = ["--script=" + self._abs(self.gld)]
        if p.get("linker.linker-stack", True):
            wl.append("--local-stack")
        wl.append("--defsym=__MPLAB_BUILD=1")
        if not self.production:
            wl += ["--defsym=__MPLAB_DEBUG=1", "--defsym=__DEBUG=1", "-D__DEBUG=__DEBUG"]
        if str(p.get("linker.stack-size", "")).strip():
            wl.append("--stack=" + str(p["linker.stack-size"]))
        wl.append("--check-sections")
        wl.append("--data-init" if p.get("linker.enable-data-init", True) else "--no-data-init")
        wl.append("--pack-data" if p.get("linker.enable-pack-data", True) else "--no-pack-data")
        wl.append("--handles" if p.get("linker.enable-handles", True) else "--no-handles")
        wl.append("--isr")
        wl.append("--gc-sections" if p.get("linker.remove-unused-sections") else "--no-gc-sections")
        if str(p.get("linker.oXC16ld-fill-upper", "")).strip():
            wl.append("--fill-upper=" + str(p["linker.oXC16ld-fill-upper"]))
        if str(p.get("linker.oXC16ld-stackguard", "")).strip():
            wl.append("--stackguard=" + str(p["linker.oXC16ld-stackguard"]))
        wl += ["--library-path=" + self._abs(d) for d in _dirs(p.get("linker.extra-lib-directories"))]
        wl.append("--force-link" if p.get("linker.oXC16ld-force-link") else "--no-force-link")
        wl.append("--no-smart-io" if p.get("linker.oXC16ld-no-smart-io") else "--smart-io")
        if p.get("linker.report-memory-usage", True):
            wl += ["--report-mem", "--memorysummary", "memoryfile.xml"]
        wl.append("-Map=" + os.path.splitext(self.elf)[0].replace("\\", "/") + ".map")
        return (["-g", "-mcpu=" + self.device[len("dsPIC"):], "-Wl," + ",".join(wl)]
                + ["-Wl," + a for a in _list(p.get("linker.appendMe"))] + [self.mdfp])

    def object_of(self, src: str) -> str:
        return os.path.join(self.obj_dir, *src.split("/")) + ".o"

    def ordered_sources(self) -> List[str]:
        """the extension's object order: .s, .S, .c (each sorted), the order of the link"""
        srcs = _by_ext(self.files, (".c", ".s", ".S"))
        return (sorted(f for f in srcs if f.endswith(".s")) + sorted(f for f in srcs if f.endswith(".S"))
                + sorted(f for f in srcs if f.endswith(".c")))

    def mdfu_post_build(self) -> bool:
        return any("mdfu" in s and "postBuild" in s for s in self.post_steps)


def command_lines(proj: str, conf: str = "default", production: bool = True) -> Dict[str, List[str]]:
    """{source or '<link>': arguments after the compiler} - for checks and diagnosis"""
    c = _Cmd(proj, conf, production)
    out = {s: (c.compile_c(s) if s.endswith(".c") else c.compile_asm(s)) for s in c.ordered_sources()}
    out["<link>"] = c.link()
    return out


# ---------------------------------------------------------------------------------------------------------- build
def _deps_newer(obj: str, dep_file: str) -> bool:
    """True when a dependency of the .d file is newer than the object (or the .d file is unreadable)"""
    try:
        with open(dep_file, encoding="utf-8", errors="replace") as fh:
            txt = fh.read().replace("\\\r\n", " ").replace("\\\n", " ")
    except OSError:
        return True
    t_obj = os.path.getmtime(obj)
    m = re.search(r"\.o:\s", txt)                # "<object>: <deps>" (a ':' of a drive letter is not the separator)
    if not m:
        return True
    for line in txt[m.end():].splitlines():
        if line.rstrip().endswith(":"):          # -MP phony targets
            continue
        for dep in re.split(r"(?<!\\)\s+", line.strip()):
            dep = dep.replace("\\ ", " ")
            if dep and (not os.path.exists(dep) or os.path.getmtime(dep) > t_obj):
                return True
    return False


def build(proj: str, log: Callable[[str], None] = print, production: bool = True, conf: str = "default",
          jobs: Optional[int] = None, timeout: int = 900, clean: bool = False) -> Tuple[bool, str]:
    """build the project with XC-DSC; returns (ok, output).  Incremental: a source is compiled again when it, a header it
    includes or its command line changed.  The MDFU image <name>.bin is written for applications (post build step mdfu)."""
    try:
        c = _Cmd(proj, conf, production)
    except ProjectError as exc:
        return False, str(exc)
    if clean and os.path.isdir(c.obj_dir):
        shutil.rmtree(c.obj_dir, ignore_errors=True)
    gcc = os.path.join(c.bin, "xc-dsc-gcc.exe")
    os.makedirs(c.out_dir, exist_ok=True)
    out_lines: List[str] = [f"{c.name}: {c.device}, {'production' if production else 'debug'}, XC-DSC {c.bin}"]
    srcs = c.ordered_sources()

    def compile_one(src: str) -> Tuple[str, bool, str, bool]:
        obj = c.object_of(src)
        args = c.compile_c(src) if src.endswith(".c") else c.compile_asm(src)
        sig = hashlib.sha1("\0".join([gcc] + args).encode()).hexdigest()
        sig_p, dep_p = obj + ".cmd", obj + ".d"
        try:
            up_to_date = (os.path.exists(obj) and open(sig_p, encoding="utf-8").read() == sig
                          and os.path.getmtime(obj) >= os.path.getmtime(c._abs(src))
                          and (src.endswith(".s") or not _deps_newer(obj, dep_p)))
        except OSError:
            up_to_date = False
        if up_to_date:
            return src, True, "", False
        os.makedirs(os.path.dirname(obj), exist_ok=True)
        dep = [] if src.endswith(".s") else ["-MMD", "-MP", "-MF", dep_p]
        r = subprocess.run([gcc] + args + dep + ["-o", obj, "-c", c._abs(src)], capture_output=True, text=True,
                           timeout=timeout, cwd=c.proj)
        if r.returncode == 0:
            with open(sig_p, "w", encoding="utf-8") as fh:
                fh.write(sig)
        elif os.path.exists(obj):
            os.remove(obj)
        return src, r.returncode == 0, (r.stdout + r.stderr).strip(), True

    n_jobs = jobs or min(16, (os.cpu_count() or 4))
    ok_all, n_comp = True, 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=n_jobs) as pool:
        for src, ok, msg, did in pool.map(compile_one, srcs):
            n_comp += did
            if msg:
                out_lines.append(f"{src}:\n{msg}")
            ok_all &= ok
    out_lines.append(f"{n_comp} of {len(srcs)} sources compiled")
    if not ok_all:
        out_lines.append("BUILD FAILED (compile)")
        return False, "\n".join(out_lines)
    objs = [c.object_of(s) for s in srcs]
    libs = [c._abs(l) for l in libraries(c.proj, conf, c.data)]
    relink = (not os.path.exists(c.elf) or any(os.path.getmtime(p) > os.path.getmtime(c.elf) for p in objs + libs
                                                 + [c._abs(c.gld), project_file(c.proj)]))
    link_args = c.link()
    link_sig = hashlib.sha1("\0".join([gcc] + link_args + objs + libs).encode()).hexdigest()
    sig_p = os.path.join(c.obj_dir, "link.cmd")
    if not relink:
        try:
            relink = open(sig_p, encoding="utf-8").read() != link_sig
        except OSError:
            relink = True
    if relink:
        r = subprocess.run([gcc] + link_args + objs + ["-o", c.elf] + libs, capture_output=True, text=True,
                           timeout=timeout, cwd=c.out_dir)
        out_lines.append((r.stdout + r.stderr).strip())
        if r.returncode != 0:
            if os.path.exists(c.elf):
                os.remove(c.elf)
            out_lines.append("BUILD FAILED (link)")
            return False, "\n".join(out_lines)
        with open(sig_p, "w", encoding="utf-8") as fh:
            fh.write(link_sig)
        r = subprocess.run([os.path.join(c.bin, "xc-dsc-bin2hex.exe"), c.elf, "-a", c.mdfp], capture_output=True,
                           text=True, timeout=timeout, cwd=c.out_dir)
        if r.returncode != 0:
            out_lines.append((r.stdout + r.stderr).strip() + "\nBUILD FAILED (bin2hex)")
            return False, "\n".join(out_lines)
    else:
        out_lines.append("image up to date")
    hex_p = os.path.splitext(c.elf)[0] + ".hex"
    if c.mdfu_post_build() and production:
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import boot_image
            bin_p = os.path.splitext(c.elf)[0] + ".bin"
            with open(bin_p, "wb") as fh:
                fh.write(boot_image.build_image(hex_p))
            out_lines.append(f"MDFU image (post build step): {bin_p}")
        except Exception as exc:                 # noqa: BLE001 - the image is reported, the build itself is fine
            out_lines.append(f"BUILD FAILED (MDFU image: {exc})")
            return False, "\n".join(out_lines)
    elif c.post_steps and production:
        out_lines.append("note: post build steps other than mdfu/postBuild are not run by the headless build")
    out_lines.append(f"BUILD SUCCESSFUL: {hex_p}")
    log(f"{c.name}: build OK ({n_comp} of {len(srcs)} sources compiled)")
    return True, "\n".join(l for l in out_lines if l)


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="headless build of an MPLAB VS Code project (.vscode/*.mplab.json) with XC-DSC")
    ap.add_argument("project", nargs="+", help="project folder(s), e.g. mb_float.X bootloader.X")
    ap.add_argument("--debug", action="store_true", help="debug build (__DEBUG, no MDFU image) instead of production")
    ap.add_argument("--clean", action="store_true", help="compile every source")
    ap.add_argument("--print", action="store_true", help="only print the command lines")
    a = ap.parse_args(argv)
    rc = 0
    for proj in a.project:
        if a.print:
            for k, v in command_lines(proj, production=not a.debug).items():
                print(k, " ".join(v))
            continue
        ok, out = build(proj, production=not a.debug, clean=a.clean)
        print(out)
        rc |= 0 if ok else 1
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
