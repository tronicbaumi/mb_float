"""
prune_project.py -- reduce an MPLAB X firmware project to the code it needs.

What is kept
  * every source (.c / .s / .S) listed in nbproject/configurations.xml (these are the compiled files),
  * every header reachable from them through #include "..." / <...> (searched next to the including file and in the
    include directories of the project),
  * the project description (Makefile, nbproject/*), README / LICENSE files and the files outside the code folders
    (main.c, mcf/ ...) that are referenced by the project.
What is removed
  * build outputs (build/, dist/, debug/, .generated_files/, .closedloop/ ...), logs, backup files,
  * code and generated metadata inside the code folders that nothing includes or compiles (unused motorBench / MCAF
    modules, aux files, manifests, model dumps),
  * the matching <itemPath> entries of configurations.xml.

    python prune_project.py <project.X> [--apply]      (without --apply it only lists what would be removed)
"""
from __future__ import annotations

import os
import re
import shutil
import sys
from typing import Dict, List, Set, Tuple

CODE_EXT = {".c", ".h", ".s", ".S", ".inc", ".cpp", ".hpp"}
JUNK_DIRS = ("build", "dist", "debug", ".generated_files", ".closedloop", "__pycache__")
JUNK_FILES_RE = re.compile(r"(\.log|\.bak|\.o|\.d|\.elf|\.hex|\.map|\.autosave.*|-autosave\.yml|\.mc3|\.toml)$", re.I)
KEEP_NAMES_RE = re.compile(r"^(license|readme|copying|notice)", re.I)
INC_RE = re.compile(r'^\s*#\s*include\s*[<"]([^>"]+)[>"]', re.M)


def _read(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def project_sources(proj: str) -> List[str]:
    """compiled sources (relative, forward slashes) from nbproject/configurations.xml"""
    conf = os.path.join(proj, "nbproject", "configurations.xml")
    if not os.path.exists(conf):
        return []
    items = re.findall(r"<itemPath>([^<]+)</itemPath>", _read(conf))
    return [i for i in items if os.path.splitext(i)[1] in (".c", ".s", ".S") and os.path.exists(os.path.join(proj, i))]


def include_dirs(proj: str) -> List[str]:
    """-I directories of the project (relative); falls back to the usual MCC layout"""
    conf = os.path.join(proj, "nbproject", "configurations.xml")
    dirs: List[str] = []
    if os.path.exists(conf):
        m = re.search(r"<incDir>(.*?)</incDir>", _read(conf), re.S)
        if m:
            dirs += re.findall(r"<pElem>([^<]+)</pElem>", m.group(1))
    dirs += ["mcc_generated_files", "mcc_generated_files/motorBench", "mcc_generated_files/motorBench/library/mc-library",
             "mcc_generated_files/motorBench/library/x2cscope", "mcf", "."]
    out, seen = [], set()
    for d in dirs:
        d = d.replace("\\", "/").lstrip("./") or "."
        if d not in seen:
            seen.add(d)
            out.append(d)
    return out


def project_libs(proj: str) -> List[str]:
    """libraries / linker scripts listed in the project (they are linked, not included)"""
    conf = os.path.join(proj, "nbproject", "configurations.xml")
    if not os.path.exists(conf):
        return []
    txt = _read(conf)
    items = re.findall(r"<itemPath>([^<]+)</itemPath>", txt) + re.findall(r"<linkerLibFileItem>([^<]+)</linkerLibFileItem>", txt)         + re.findall(r"<linkerLibProjectItem>([^<]+)</linkerLibProjectItem>", txt)
    return [i.replace("\\", "/") for i in items
            if os.path.splitext(i)[1].lower() in (".a", ".lib", ".ld", ".gld") and os.path.exists(os.path.join(proj, i))]


def header_closure(proj: str, sources: List[str]) -> Set[str]:
    incs = include_dirs(proj)
    needed: Set[str] = set()
    todo = list(sources)
    seen: Set[str] = set()
    while todo:
        rel = todo.pop()
        if rel in seen:
            continue
        seen.add(rel)
        needed.add(rel)
        path = os.path.join(proj, rel)
        if not os.path.exists(path):
            continue
        here = os.path.dirname(rel)
        for name in INC_RE.findall(_read(path)):
            for base in [here] + incs:
                cand = os.path.normpath(os.path.join(base, name)).replace("\\", "/")
                if os.path.isfile(os.path.join(proj, cand)):
                    todo.append(cand)
                    break
    return needed


def plan(proj: str) -> Tuple[List[str], List[str]]:
    """(files to remove, directories to remove) relative to the project"""
    proj = os.path.abspath(proj)
    sources = project_sources(proj)
    if not sources:
        raise SystemExit(f"{proj}: no compiled sources found in nbproject/configurations.xml - this is not an MPLAB X project, not pruning")
    keep = header_closure(proj, sources) | set(project_libs(proj))
    code_roots = {"mcc_generated_files", "mcf"}
    rm_files: List[str] = []
    rm_dirs: List[str] = []
    for dirpath, dirnames, filenames in os.walk(proj):
        rel_dir = os.path.relpath(dirpath, proj).replace("\\", "/")
        rel_dir = "" if rel_dir == "." else rel_dir
        for d in list(dirnames):
            if d in JUNK_DIRS:
                rm_dirs.append((rel_dir + "/" + d).lstrip("/"))
                dirnames.remove(d)
        top = rel_dir.split("/")[0] if rel_dir else ""
        if top == "nbproject":
            continue
        for fn in filenames:
            rel = (rel_dir + "/" + fn).lstrip("/")
            ext = os.path.splitext(fn)[1]
            if KEEP_NAMES_RE.match(fn):
                continue
            if rel_dir == "" and fn in ("Makefile", "main.c", "README.md", ".gitignore", "parameters.json"):
                continue
            if rel in keep:
                continue
            if JUNK_FILES_RE.search(fn):
                rm_files.append(rel)
            elif top in code_roots:
                rm_files.append(rel)                       # code or metadata nothing includes / compiles
            elif rel_dir == "" and ext in CODE_EXT:
                rm_files.append(rel)                       # stray top-level code
            elif rel_dir == "" and fn.endswith((".yml", ".yaml")):
                rm_files.append(rel)                       # motorBench / MCC manifests and model dumps
            elif top in ("motorbench",):
                rm_files.append(rel)
    return sorted(set(rm_files)), sorted(set(rm_dirs))


def apply(proj: str, rm_files: List[str], rm_dirs: List[str]) -> None:
    proj = os.path.abspath(proj)
    for rel in rm_files:
        p = os.path.join(proj, rel)
        if os.path.exists(p):
            os.remove(p)
    for rel in rm_dirs:
        shutil.rmtree(os.path.join(proj, rel), ignore_errors=True)
    # empty folders left behind
    for dirpath, dirnames, filenames in os.walk(proj, topdown=False):
        if dirpath != proj and not os.listdir(dirpath):
            os.rmdir(dirpath)
    conf = os.path.join(proj, "nbproject", "configurations.xml")
    if os.path.exists(conf):
        txt = _read(conf)
        gone = set(rm_files)

        def keep_line(line: str) -> bool:
            m = re.search(r"<itemPath>([^<]+)</itemPath>", line)
            return not (m and m.group(1).replace("\\", "/") in gone)
        lines = txt.split("\n")
        out: List[str] = []
        i = 0
        while i < len(lines):
            line = lines[i]
            m = re.search(r"<itemPath>([^<]+)</itemPath>", line)
            if m and m.group(1) in gone:
                i += 1
                continue
            out.append(line)
            i += 1
        # <item> blocks whose itemPath was removed (with their properties)
        new = "\n".join(out)
        for rel in rm_files:
            new = re.sub(r"\s*<item path=\"" + re.escape(rel) + r"\"[^>]*/>", "", new)
            new = re.sub(r"\s*<item path=\"" + re.escape(rel) + r"\"[^>]*>.*?</item>", "", new, flags=re.S)
        with open(conf, "w", encoding="utf-8", newline="") as fh:
            fh.write(new)


def main(argv: List[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    proj = argv[0]
    rm_files, rm_dirs = plan(proj)
    tot = 0
    for rel in rm_files:
        tot += os.path.getsize(os.path.join(proj, rel))
    print(f"{proj}: {len(rm_files)} files ({tot / 1e6:.2f} MB) and {len(rm_dirs)} build / junk folders to remove")
    if "--apply" in argv:
        apply(proj, rm_files, rm_dirs)
        print("removed")
    else:
        for r in rm_dirs[:20]:
            print("  dir ", r)
        for r in rm_files[:40]:
            print("  file", r)
        print("  ... (dry run; --apply removes them)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
