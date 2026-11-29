"""Package a PyInstaller one-folder payload as a release archive of the plugin-runtime contract.

Run from the repository root:
  python tools/build_archive.py --payload build/dist/meridian-provider-fii \
    --analysis build/work/meridian-provider-fii --out dist
"""

import argparse
import ast
import hashlib
import importlib.metadata
import json
import os
import platform
import posixpath
import shutil
import stat
import sys
import sysconfig
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from meridian_provider_fii import identity  # noqa: E402

SUMS_NAME = "SHA256SUMS"
COMMAND = "bin/meridian-provider-fii/meridian-provider-fii"
CONTRACT_FILES = ("LICENSE", "plugin-runtime/v1/openapi.json", "market-data/v1/openapi.json")
TOC_FILES = ("PYZ-00.toc", "COLLECT-00.toc", "EXE-00.toc")
NOTICE_WORDS = ("LICENSE", "COPYING", "NOTICE")
ARCHITECTURES = {"arm64": "aarch64", "aarch64": "aarch64", "x86_64": "x86_64", "amd64": "x86_64"}
SYSTEMS = {"Darwin": "apple-darwin", "Linux": "unknown-linux-gnu"}


class ArchiveError(ValueError):
    pass


def host_target() -> str:
    architecture = ARCHITECTURES.get(platform.machine().lower())
    system = SYSTEMS.get(platform.system())
    if architecture is None or system is None:
        raise ArchiveError(f"unsupported platform {platform.machine()} {platform.system()}")
    return f"{architecture}-{system}"


def plugin_json(target: str) -> dict:
    return {
        "id": identity.PLUGIN_ID,
        "version": identity.VERSION,
        "target": target,
        "family": identity.FAMILY,
        "binding": {"auxiliary": "fii_fundamentals"},
        "contract_version": identity.CONTRACT_VERSION,
        "contract_revision": identity.CONTRACT_REVISION,
        "command": [COMMAND],
        "grants": ["plugin_cache"],
        "credentials": {},
        "external_tools": [],
    }


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _lexically_inside(relative: str, target: str) -> bool:
    depth = len(PurePosixPath(relative).parent.parts)
    for part in target.split("/"):
        if part in {"", "."}:
            continue
        depth = depth - 1 if part == ".." else depth + 1
        if depth < 0:
            return False
    return True


def _check_link(root: Path, path: Path) -> str:
    target = os.readlink(path)
    relative = path.relative_to(root).as_posix()
    if not target or target.startswith("/") or "\\" in target or not _lexically_inside(relative, target):
        raise ArchiveError(f"link {relative} leaves the version directory")
    if not Path(os.path.realpath(path)).is_relative_to(os.path.realpath(root)):
        raise ArchiveError(f"link {relative} resolves outside the version directory")
    return target


def normalize_links(root: Path) -> None:
    for path in sorted(root.rglob("*")):
        if not path.is_symlink():
            continue
        target = os.readlink(path)
        normal = posixpath.normpath(target)
        if normal == target:
            continue
        resolved = os.path.realpath(path)
        path.unlink()
        path.symlink_to(normal)
        if os.path.realpath(path) != resolved:
            raise ArchiveError(f"link {path.relative_to(root)} resolves to another file in normal form")


def build_sums(root: Path) -> bytes:
    entries: dict[str, str] = {}
    for current, directories, files in os.walk(root, followlinks=False):
        for name in [*directories, *files]:
            path = Path(current) / name
            relative = path.relative_to(root).as_posix()
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                entries[relative] = f"link:{_check_link(root, path)}  {relative}\n"
            elif stat.S_ISREG(mode):
                entries[relative] = f"{_file_sha256(path)}  {relative}\n"
            elif not stat.S_ISDIR(mode):
                raise ArchiveError(f"{relative} is not a regular file, directory or link")
    entries.pop(SUMS_NAME, None)
    return "".join(entries[key] for key in sorted(entries, key=lambda item: item.encode("utf-8"))).encode("utf-8")


def runtime_distributions() -> list[str]:
    lines = (ROOT / "requirements.in").read_text(encoding="utf-8").splitlines()
    return [line.split("==", 1)[0].strip() for line in lines if "==" in line]


def _canonical(name: str) -> str:
    return name.lower().replace("_", "-").replace(".", "-")


def payload_sources(analysis: Path) -> set[Path]:
    sources: set[Path] = set()
    for name in TOC_FILES:
        try:
            pending = [ast.literal_eval((analysis / name).read_text(encoding="utf-8"))]
        except (OSError, ValueError, SyntaxError):
            raise ArchiveError(f"the PyInstaller analysis file {name} cannot be read") from None
        while pending:
            item = pending.pop()
            if isinstance(item, (list, tuple)):
                if len(item) == 3 and all(isinstance(part, str) for part in item) and Path(item[1]).is_absolute():
                    sources.add(Path(item[1]).resolve())
                else:
                    pending.extend(item)
    return sources


def bundled_distributions(sources: set[Path], analysis: Path) -> list[str]:
    owners = {}
    for distribution in importlib.metadata.distributions():
        for item in distribution.files or []:
            owners[Path(distribution.locate_file(item)).resolve()] = _canonical(distribution.metadata["Name"])
    site_packages = {Path(sysconfig.get_paths()[key]).resolve() for key in ("purelib", "platlib")}
    known = {Path(sys.base_prefix).resolve(), ROOT.resolve(), analysis.resolve()}
    names = set()
    for path in sources:
        if path in owners:
            names.add(owners[path])
        elif any(path.is_relative_to(folder) for folder in site_packages):
            raise ArchiveError(f"the bundled file {path.name} belongs to no installed distribution")
        elif not any(path.is_relative_to(folder) for folder in known):
            raise ArchiveError(f"the bundled file {path.name} comes from outside Python, the repository and the build")
    return sorted(names)


def python_notices() -> Path:
    marker = Path(sys.base_prefix) / "BUILD"
    build = marker.read_text(encoding="utf-8").strip() if marker.is_file() else ""
    folder = ROOT / "notices" / "python-build-standalone" / f"{build}-{host_target()}"
    if not build or not folder.is_dir():
        raise ArchiveError("no notices exist in notices/python-build-standalone for the build of this Python")
    return folder


def stage_licenses(root: Path, distributions: list[str]) -> None:
    for name in distributions:
        try:
            distribution = importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError:
            raise ArchiveError(f"{name} is not installed, so its license cannot be packaged") from None
        notices = [item for item in distribution.files or [] if any(word in item.name.upper() for word in NOTICE_WORDS)]
        if not notices:
            raise ArchiveError(f"{name} has no license file")
        for item in notices:
            destination = root / "licenses" / name / item.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(distribution.locate_file(item), destination)
    shutil.copytree(python_notices(), root / "licenses" / "python")


def stage(payload: Path, root: Path, target: str, distributions: list[str]) -> None:
    executable = payload / "meridian-provider-fii"
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise ArchiveError(f"{executable} is not an executable file")
    shutil.copytree(payload, root / "bin" / "meridian-provider-fii", symlinks=True)
    normalize_links(root)
    for relative in CONTRACT_FILES:
        destination = root / "contracts" / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / "contracts" / relative, destination)
    stage_licenses(root, distributions)
    shutil.copy2(ROOT / "LICENSE", root / "LICENSE")
    (root / "plugin.json").write_text(json.dumps(plugin_json(target), indent=2) + "\n", encoding="utf-8")
    (root / SUMS_NAME).write_bytes(build_sums(root))


def _without_owner(member: tarfile.TarInfo) -> tarfile.TarInfo:
    member.uid = member.gid = 0
    member.uname = member.gname = ""
    return member


def build(payload: Path, analysis: Path, out: Path, target: str) -> tuple[Path, str]:
    distributions = bundled_distributions(payload_sources(analysis), analysis)
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch) / "version"
        root.mkdir()
        stage(payload, root, target, distributions)
        out.mkdir(parents=True, exist_ok=True)
        archive = out / f"{identity.PLUGIN_ID}-{identity.VERSION}-{target}.tar.gz"
        with tarfile.open(archive, "w:gz") as bundle:
            for path in sorted(root.rglob("*"), key=lambda item: item.relative_to(root).as_posix().encode("utf-8")):
                bundle.add(path, arcname=path.relative_to(root).as_posix(), recursive=False, filter=_without_owner)
    return archive, _file_sha256(archive)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--payload", type=Path, required=True, help="PyInstaller one-folder output")
    parser.add_argument("--analysis", type=Path, required=True, help="PyInstaller work folder with the TOC files")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        archive, digest = build(args.payload, args.analysis, args.out, host_target())
    except ArchiveError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"{digest}  {archive.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
