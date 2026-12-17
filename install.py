#!/usr/bin/env python3
"""Install the skill and configure both authorized WHODrug ZIPs."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))
from package_io import COPY_BUFFER, open_package, package_filename, validate_release


DEFAULT_RELEASE = "2026-09-01"
LANGUAGES = ("zh", "en")
SKILL_FILES = ("SKILL.md", "README.md", "assets", "references", "scripts")


def sha256(path: Path) -> str:
    with path.open("rb") as source:
        digest = hashlib.sha256()
        for block in iter(lambda: source.read(COPY_BUFFER), b""):
            digest.update(block)
        return digest.hexdigest()


def copy_verified(source: Path, target: Path) -> None:
    if target.exists():
        if source.samefile(target) or (source.stat().st_size == target.stat().st_size
                                       and sha256(source) == sha256(target)):
            return
        raise ValueError(f"数据目录已存在同名不同内容的文件：{target.name}")
    with TemporaryDirectory(prefix=".whodrug-download-", dir=target.parent) as temp:
        staged = Path(temp) / target.name
        with source.open("rb") as origin, staged.open("xb") as destination:
            shutil.copyfileobj(origin, destination, COPY_BUFFER)
        if staged.stat().st_size != source.stat().st_size:
            raise ValueError(f"{target.name} 未完整复制")
        with ZipFile(staged) as archive:
            damaged = archive.testzip()
            if damaged:
                raise ValueError(f"{target.name} ZIP 完整性校验失败：{damaged}")
        os.link(staged, target)


def stage_skill(destination: Path, settings: dict) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".whodrug-install-", dir=destination.parent) as temp:
        staged = Path(temp) / destination.name
        staged.mkdir()
        for name in SKILL_FILES:
            source = ROOT / name
            if source.is_dir():
                shutil.copytree(source, staged / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            else:
                shutil.copy2(source, staged / name)
        (staged / "local-dictionaries.json").write_text(
            json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if destination.exists() or destination.is_symlink():
            raise ValueError(f"已存在技能目录：{destination}")
        staged.rename(destination)


def validate_packages(packages: dict[str, Path], release: str) -> None:
    for language, path in packages.items():
        with ExitStack() as stack:
            b3, _ = open_package(path, language, stack)
            validate_release(b3, release)


def report_installation(destination: Path, settings: dict, status: str) -> None:
    print(json.dumps({**settings, "skill_dir": str(destination), "status": status},
                     ensure_ascii=False, indent=2))


def verify_existing(destination: Path, release: str) -> dict:
    config = destination / "local-dictionaries.json"
    if not all((destination / item).is_file() for item in ("SKILL.md", "scripts/whodrug.py",
                                                          "scripts/package_io.py")) or not config.is_file():
        raise ValueError(f"已有技能目录缺少运行文件或配置，请核实目录：{destination}")
    settings = json.loads(config.read_text(encoding="utf-8"))
    if not isinstance(settings, dict) or settings.get("release") != release:
        raise ValueError(f"已有技能配置的词典版本与 {release} 不一致：{config}")
    packages = settings.get("packages")
    if (not isinstance(packages, dict) or set(packages) != set(LANGUAGES)
            or any(not isinstance(path, str) or not Path(path).is_absolute() for path in packages.values())):
        raise ValueError(f"已有技能配置缺少有效的中英文词典路径：{config}")
    validate_packages({language: Path(path) for language, path in packages.items()}, release)
    return settings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, help="两份官方 ZIP 所在目录，默认使用当前用户的桌面")
    parser.add_argument("--release", default=DEFAULT_RELEASE, help="词典发行日 YYYY-MM-DD")
    parser.add_argument("--mode", choices=("cache", "stream"),
                        help="cache 保存本机副本，stream 直接读取源路径。自动使用桌面时默认 stream")
    parser.add_argument("--skills-dir", type=Path,
                        default=Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "skills")
    parser.add_argument("--data-dir", type=Path, default=Path.home() / ".local" / "share" / "whodrug-check")
    args = parser.parse_args()

    destination = args.skills_dir.expanduser().resolve() / "whodrug-check"
    if destination.exists() or destination.is_symlink():
        if args.source_dir is None and args.mode is None:
            report_installation(destination, verify_existing(destination, args.release), "already-installed")
            return
        raise ValueError(f"已存在技能目录：{destination}")
    source_dir = (args.source_dir or (Path.home() / "Desktop")).expanduser().resolve()
    mode = args.mode or ("cache" if args.source_dir is not None else "stream")
    sources = {language: source_dir / package_filename(language, args.release) for language in LANGUAGES}
    missing = [path.name for path in sources.values() if not path.is_file()]
    if missing:
        raise ValueError(f"{source_dir} 缺少授权 ZIP：{'、'.join(missing)}")
    validate_packages(sources, args.release)

    packages = sources
    if mode == "cache":
        release_dir = args.data_dir.expanduser().resolve() / args.release
        release_dir.mkdir(parents=True, exist_ok=True)
        packages = {}
        for language, source in sources.items():
            target = release_dir / source.name
            copy_verified(source, target)
            packages[language] = target

    settings = {"release": args.release, "mode": mode,
                "packages": {language: str(path) for language, path in packages.items()}}
    stage_skill(destination, settings)
    report_installation(destination, settings, "installed")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, BadZipFile) as error:
        print(f"安装中止 — {error}", file=sys.stderr)
        raise SystemExit(2) from None
