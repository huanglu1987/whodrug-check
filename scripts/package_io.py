"""Open official WHODrug packages and expose CSV tables as text streams."""

from __future__ import annotations

import csv
import re
import shutil
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import date
from io import TextIOWrapper
from pathlib import Path, PurePosixPath
from tempfile import TemporaryFile
from zipfile import ZipFile, ZipInfo


TABLES = {
    "version.csv": (2, {"version"}),
    "dd.csv": (12, {"drugrecordnumber", "drugrecno", "drecno"}),
    "dda.csv": (7, {"drugrecordnumber", "drugrecno", "drecno"}),
    "ing.csv": (5, {"drugrecordnumber", "drugrecno", "drecno"}),
    "bna.csv": (5, {"casnumber", "casno"}),
    "ina.csv": (3, {"atccode", "atc"}),
    "mp.csv": (19, {"recordid", "rid"}),
    "thg.csv": (5, {"therapgroupid"}),
    "atc.csv": (3, {"atccode", "atc"}),
    "pf.csv": (2, {"pharmformid"}),
    "str.csv": (2, {"strengthid"}),
    "ccode.csv": (2, {"countrycode"}),
    "org.csv": (3, {"organizationid", "organisationid"}),
    "archived record.csv": (1, {"recordid", "rid"}),
}
B3_TABLES = ("dd.csv", "dda.csv", "ing.csv", "bna.csv", "ina.csv")
C3_TABLES = ("mp.csv", "thg.csv", "atc.csv", "pf.csv", "str.csv", "ccode.csv", "org.csv")
MONTHS = "january february march april may june july august september october november december".split()
HAN = re.compile(r"[\u3400-\u9fff\U00020000-\U0002ebef]")
COPY_BUFFER = 4 * 1024 * 1024


def release_date(value: str) -> str:
    iso = re.search(r"\b\d{4}-\d{2}-\d{2}(?!\d)", value)
    if iso:
        return date.fromisoformat(iso.group()).isoformat()
    english = re.search(r"\b([a-z]+)\s+(\d{1,2}),?\s+(\d{4})(?!\d)", value.casefold())
    if english:
        for month, name in enumerate(MONTHS, 1):
            if english[1] in {name, name[:3]} or (month == 9 and english[1] == "sept"):
                return date(int(english[3]), month, int(english[2])).isoformat()
    chinese = re.search(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", value)
    if chinese:
        return date(*map(int, chinese.groups())).isoformat()
    raise ValueError("版本名称中没有可识别的完整发行日")


def package_filename(language: str, release: str) -> str:
    given = date.fromisoformat(release)
    locale = " Chinese" if language == "zh" else ""
    month = MONTHS[given.month - 1][:3].title()
    return f"WHODrug Global{locale} {given.year} {month} {given.day}.zip"


@dataclass(frozen=True)
class CsvTable:
    name: str
    location: str
    path: Path | None = None
    archive: ZipFile | None = None
    member: ZipInfo | None = None

    @contextmanager
    def open_text(self):
        if self.path is not None:
            with self.path.open(encoding="utf-8-sig", newline="") as stream:
                yield stream
        else:
            with TextIOWrapper(self.archive.open(self.member), encoding="utf-8-sig", newline="") as stream:
                yield stream


def read_rows(table: CsvTable):
    minimum, headers = TABLES[table.name.casefold()]
    with table.open_text() as stream:
        reader = csv.reader(stream, strict=True)
        first = True
        has_data = False
        for fields in reader:
            fields = [value.strip() for value in fields]
            if not any(fields):
                continue
            if first:
                first = False
                if re.sub(r"[^a-z0-9]", "", fields[0].casefold()) in headers:
                    continue
            if len(fields) < minimum:
                raise ValueError(f"{table.location} 第 {reader.line_num} 行列数少于 {minimum}")
            has_data = True
            yield reader.line_num, fields
        if not has_data and table.name.casefold() != "archived record.csv":
            raise ValueError(f"{table.location} 没有数据行")


@dataclass(frozen=True)
class Dictionary:
    version: str
    release: str
    language: str
    files: dict[str, CsvTable]

    @classmethod
    def from_tables(cls, files: dict[str, CsvTable], format_name: str, language: str, label: str):
        required = B3_TABLES if format_name == "B3" else C3_TABLES
        for name in ("version.csv", *required):
            if name not in files:
                raise ValueError(f"{label} 缺少 {name}")
        versions = list(read_rows(files["version.csv"]))
        if len(versions) != 1:
            raise ValueError(f"{label}/Version.csv 应有一条版本记录")
        version = versions[0][1][0]
        if not re.search(rf"(?<![a-z0-9]){format_name}(?![a-z0-9])", version, re.I):
            raise ValueError(f"{label}/Version.csv 未声明 {format_name}")
        # Both official languages of the same release can have identical Version.csv.
        atc_table = "ina.csv" if format_name == "B3" else "atc.csv"
        observed = "zh" if any(HAN.search(row[2]) for _, row in read_rows(files[atc_table])) else "en"
        if observed != language:
            raise ValueError(f"{label} 的 ATC 文本语言为 {observed}，请求为 {language}")
        return cls(version, release_date(version), observed, files)

    @classmethod
    def from_directory(cls, directory: Path, format_name: str, language: str):
        required = B3_TABLES if format_name == "B3" else C3_TABLES
        names = {"version.csv", "archived record.csv", *required}
        files = {}
        for path in directory.iterdir():
            name = path.name.casefold()
            if name in names and path.is_file():
                if name in files:
                    raise ValueError(f"{directory} 中存在重名词典文件 {name}")
                files[name] = CsvTable(path.name, str(path), path=path)
        return cls.from_tables(files, format_name, language, str(directory))

    def rows(self, name: str):
        yield from read_rows(self.files[name])


def unique_member(archive: ZipFile, matches, label: str, *, required: bool = True) -> ZipInfo | None:
    found = [member for member in archive.infolist()
             if not member.is_dir() and matches(PurePosixPath(member.filename).name.casefold())]
    if len(found) > 1 or (not found and required):
        raise ValueError(f"{label}：需要唯一文件，实得 {len(found)} 个")
    return found[0] if found else None


def core_member(archive: ZipFile, format_name: str) -> ZipInfo:
    prefix = f"whodrug_global_{format_name.casefold()}_"
    return unique_member(archive, lambda name: name.startswith(prefix) and name.endswith(".zip"), prefix)


def nested_zip(outer: ZipFile, member: ZipInfo, stack: ExitStack) -> ZipFile:
    # Spooling the inner ZIP once avoids repeated backwards seeks on a Drive-mounted outer file.
    tmp = stack.enter_context(TemporaryFile())
    with outer.open(member) as source:
        shutil.copyfileobj(source, tmp, COPY_BUFFER)
    tmp.seek(0)
    return stack.enter_context(ZipFile(tmp))


def root_tables(archive: ZipFile, outer_name: str, inner_name: str, wanted: set[str]) -> dict[str, CsvTable]:
    files = {}
    for member in archive.infolist():
        path = PurePosixPath(member.filename)
        if member.is_dir() or len(path.parts) != 1 or path.name.casefold() not in wanted:
            continue
        name = path.name.casefold()
        if name in files:
            raise ValueError(f"{inner_name} 中存在重名词典文件 {name}")
        files[name] = CsvTable(path.name, f"{outer_name}/{inner_name}/{path.name}", archive=archive, member=member)
    return files


def open_package(path: Path, language: str, stack: ExitStack, *, with_c3: bool = False):
    outer = stack.enter_context(ZipFile(path))
    b3_member = core_member(outer, "B3")
    c3_member = core_member(outer, "C3")
    b3_zip = nested_zip(outer, b3_member, stack)
    b3 = Dictionary.from_tables(root_tables(b3_zip, path.name, b3_member.filename, {"version.csv", *B3_TABLES}),
                                "B3", language, b3_member.filename)
    if not with_c3:
        return b3, None

    c3_zip = nested_zip(outer, c3_member, stack)
    tables = root_tables(c3_zip, path.name, c3_member.filename,
                         {"version.csv", "archived record.csv", *C3_TABLES})
    prefix = "additional_features_whodrug_global_c3_"
    extra_member = unique_member(outer, lambda name: name.startswith(prefix) and name.endswith(".zip"),
                                 prefix, required=False)
    if extra_member is not None and "archived record.csv" not in tables:
        extra = nested_zip(outer, extra_member, stack)
        archived = unique_member(extra, lambda name: name == "archived record.csv",
                                 "Archived Record.csv", required=False)
        if archived:
            versions = root_tables(extra, path.name, extra_member.filename, {"version.csv"})
            if "version.csv" not in versions:
                raise ValueError("含归档表的 C3 附加包缺少 Version.csv")
            records = list(read_rows(versions["version.csv"]))
            if len(records) != 1 or not re.search(r"\bC3\b", records[0][1][0], re.I):
                raise ValueError("C3 附加包版本格式不匹配")
            if release_date(records[0][1][0]) != b3.release:
                raise ValueError("C3 附加包与 B3 发行日不同")
            location = f"{path.name}/{extra_member.filename}/{archived.filename}"
            tables["archived record.csv"] = CsvTable("Archived Record.csv", location, archive=extra, member=archived)
    c3 = Dictionary.from_tables(tables, "C3", language, c3_member.filename)
    return b3, c3


def validate_release(dictionary: Dictionary, expected: str) -> None:
    if expected != date.fromisoformat(expected).isoformat() or dictionary.release != expected:
        raise ValueError(f"发行日不匹配，研究 {expected}，词典 {dictionary.version}")
