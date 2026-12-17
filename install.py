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
        if destination.exists():
            raise ValueError(f"已存在技能目录：{destination}")
        staged.rename(destination)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", required=True, type=Path, help="已有访问权限的目录，内含两份官方 ZIP")
    parser.add_argument("--release", default=DEFAULT_RELEASE, help="词典发行日 YYYY-MM-DD")
    parser.add_argument("--mode", choices=("cache", "stream"), default="cache",
                        help="cache 保存本机副本，stream 在运行时直接读取源路径")
    parser.add_argument("--skills-dir", type=Path,
                        default=Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "skills")
    parser.add_argument("--data-dir", type=Path, default=Path.home() / ".local" / "share" / "whodrug-check")
    args = parser.parse_args()

    destination = args.skills_dir.expanduser().resolve() / "whodrug-check"
    if destination.exists():
        raise ValueError(f"已存在技能目录：{destination}")
    source_dir = args.source_dir.expanduser().resolve(strict=True)
    sources = {language: source_dir / package_filename(language, args.release) for language in ("zh", "en")}
    missing = [path.name for path in sources.values() if not path.is_file()]
    if missing:
        raise ValueError(f"{source_dir} 缺少授权 ZIP：{'、'.join(missing)}")
    for language, path in sources.items():
        with ExitStack() as stack:
            b3, _ = open_package(path, language, stack)
            validate_release(b3, args.release)

    packages = sources
    if args.mode == "cache":
        release_dir = args.data_dir.expanduser().resolve() / args.release
        release_dir.mkdir(parents=True, exist_ok=True)
        packages = {}
        for language, source in sources.items():
            target = release_dir / source.name
            copy_verified(source, target)
            packages[language] = target

    settings = {"release": args.release, "mode": args.mode,
                "packages": {language: str(path) for language, path in packages.items()}}
    stage_skill(destination, settings)
    print(json.dumps({"skill_dir": str(destination), **settings}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, BadZipFile) as error:
        print(f"安装中止 — {error}", file=sys.stderr)
        raise SystemExit(2) from None
