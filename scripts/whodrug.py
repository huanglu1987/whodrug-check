#!/usr/bin/env python3
"""Read-only WHODrug Global B3/C3 lookup and coding comparison."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from contextlib import ExitStack
from pathlib import Path
from zipfile import BadZipFile

from package_io import CsvTable, Dictionary, open_package, release_date, validate_release


DRUG_CODE = re.compile(r"[A-Z0-9]{11}")
GROUPED_DRUG_CODE = re.compile(r"[A-Z0-9]{6} [A-Z0-9]{2} [A-Z0-9]{3}")
INPUT_FIELDS = {"row_ref", "verbatim", "drug_code", "coded_name", "ingredients", "atc_code"}
OUTPUT_FIELDS = (
    "whodrug_release", "whodrug_language", "whodrug_b3_version", "whodrug_b3_name", "whodrug_b3_ingredients", "whodrug_b3_atc",
    "whodrug_b3_reference", "whodrug_c3_version", "whodrug_c3_candidate_count",
    "whodrug_c3_rid_evidence", "whodrug_findings",
)


def comparison_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).replace("\u200b", "")
    return " ".join(value.split()).casefold()


def drug_code(value: str) -> str | None:
    value = comparison_text(value).upper()
    if DRUG_CODE.fullmatch(value):
        return value
    if GROUPED_DRUG_CODE.fullmatch(value):
        return value.replace(" ", "")
    return None


def drug_key(fields: list[str], table: CsvTable, line: int) -> str:
    code = "".join(fields).upper()
    if tuple(map(len, fields)) != (6, 2, 3) or not DRUG_CODE.fullmatch(code):
        raise ValueError(f"{table.location} 第 {line} 行的 6/2/3 药码分段格式异常")
    return code


def atc_index(dictionary: Dictionary, file: str) -> dict[str, tuple[str, str]]:
    return {row[0]: (row[1], row[2]) for _, row in dictionary.rows(file)}


def atc_entry(code: str, flag: str, names: dict[str, tuple[str, str]], source: str) -> dict:
    level, name = names.get(code, ("", ""))
    return {"code": code, "name": name, "level": level, "flag": flag, "source": source}


def b3_facts(dictionary: Dictionary, codes: set[str], name: str = "") -> dict[str, dict]:
    facts = {}
    for line, row in dictionary.rows("dd.csv"):
        code = drug_key(row[:3], dictionary.files["dd.csv"], line)
        if code not in codes and (not name or comparison_text(row[11]) != name):
            continue
        if code in facts:
            raise ValueError(f"DD.csv 第 {line} 行的目标药码重复")
        facts[code] = {"code": code, "name": row[11], "designation": row[4],
                       "ingredient_count": row[8], "ingredients": {}, "atc": [],
                       "source": f"DD.csv:{line}"}
    if not facts:
        return facts

    groups = {code[:8] for code in facts}
    cas_by_group = defaultdict(dict)
    for line, row in dictionary.rows("ing.csv"):
        key = drug_key(row[:3], dictionary.files["ing.csv"], line)
        if key[:8] in groups:
            if key[8:] != "001":
                raise ValueError(f"ING.csv 第 {line} 行的 Seq2 与标准布局不符")
            cas_by_group[key[:8]][row[4]] = f"ING.csv:{line}"

    needed_cas = {cas for group in cas_by_group.values() for cas in group}
    substance_names = defaultdict(dict)
    if needed_cas:
        for line, row in dictionary.rows("bna.csv"):
            if row[0] in needed_cas and row[2]:
                substance_names[row[0]][row[2]] = f"BNA.csv:{line}"

    atcs_by_group = defaultdict(list)
    atc_names = atc_index(dictionary, "ina.csv")
    for line, row in dictionary.rows("dda.csv"):
        key = drug_key(row[:3], dictionary.files["dda.csv"], line)
        if key[:8] in groups:
            if key[8:] != "001" or not row[4]:
                raise ValueError(f"DDA.csv 第 {line} 行的挂接字段与标准布局不符")
            atcs_by_group[key[:8]].append(atc_entry(row[4], row[6], atc_names, f"DDA.csv:{line}"))

    for code, fact in facts.items():
        fact["ingredients"] = {cas: {"names": substance_names.get(cas, {}), "source": source}
                               for cas, source in cas_by_group[code[:8]].items()}
        fact["atc"] = atcs_by_group[code[:8]]
    return facts


def c3_facts(dictionary: Dictionary, codes: set[str], rids: set[str]) -> dict[str, dict]:
    facts = {}
    for line, row in dictionary.rows("mp.csv"):
        code = drug_key(row[2:5], dictionary.files["mp.csv"], line)
        rid = row[0]
        if code not in codes and rid not in rids:
            continue
        if not rid or rid in facts:
            raise ValueError(f"MP.csv 第 {line} 行的目标 RID 为空或重复")
        facts[rid] = {"code": code, "rid": rid, "name": row[8], "specifier": row[9],
                      "form_id": row[5][-3:], "strength_id": row[6][-6:],
                      "country_id": row[13], "holder_id": row[15], "atc": [],
                      "archived": None, "source": f"MP.csv:{line}"}
    if not facts:
        return facts

    for field, filename in (("form", "pf.csv"), ("strength", "str.csv"),
                            ("country", "ccode.csv"), ("holder", "org.csv")):
        keys = {fact[f"{field}_id"] for fact in facts.values() if fact[f"{field}_id"]}
        names = {row[0]: row[1] for _, row in dictionary.rows(filename) if row[0] in keys}
        for fact in facts.values():
            fact[field] = names.get(fact[f"{field}_id"], "")

    atc_names = atc_index(dictionary, "atc.csv")
    for line, row in dictionary.rows("thg.csv"):
        if row[4] in facts:
            facts[row[4]]["atc"].append(atc_entry(row[1], row[3], atc_names, f"ThG.csv:{line}"))
    if "archived record.csv" in dictionary.files:
        archived = {row[0] for _, row in dictionary.rows("archived record.csv") if row[0] in facts}
        for rid, fact in facts.items():
            fact["archived"] = rid in archived
    return facts


def compare_b3(row: dict[str, str], fact: dict) -> list[str]:
    findings = []
    if not row["coded_name"].strip():
        findings.append("编码药名缺失")
    elif not fact["name"] or comparison_text(row["coded_name"]) != comparison_text(fact["name"]):
        findings.append("编码药名与B3显示名有差异")

    ingredients = [comparison_text(part) for part in re.split("[;；]", row["ingredients"]) if part.strip()]
    cas_groups = [set(map(comparison_text, entry["names"])) for entry in fact["ingredients"].values()]
    count = fact["ingredient_count"]
    if count.isdigit() and int(count) != len(cas_groups):
        findings.append("B3成分数与本地关联记录数有差异")
    if not ingredients and (cas_groups or count not in ("", "0", "00")):
        findings.append("表内成分缺失")
    if ingredients:
        if not cas_groups or any(len(names) != 1 for names in cas_groups):
            findings.append("B3成分关联需人工核对")
        elif Counter(ingredients) != Counter(next(iter(names)) for names in cas_groups):
            findings.append("表内成分与B3有差异")

    atc = row["atc_code"].strip().upper()
    names = {entry["code"]: entry["name"] for entry in fact["atc"]}
    if not atc:
        findings.append("所选ATC缺失")
    elif atc not in names:
        if not names:
            findings.append("本地B3未取到ATC挂接")
        elif any(code.startswith(atc) for code in names):
            findings.append("所选ATC仅匹配挂接码前缀，核对层级口径")
        else:
            findings.append("所选ATC未命中B3挂接")
    elif row.get("atc_name", "").strip():
        if not names[atc]:
            findings.append("本地INA未取到所选ATC名称")
        elif comparison_text(row["atc_name"]) != comparison_text(names[atc]):
            findings.append("所选ATC名称与词典有差异")
    if len(names) > 1:
        findings.append("B3有多个ATC，结合用药信息审核所选分类")
    if fact["designation"] == "U":
        findings.append("B3为伞状记录，核对原始信息充分性")
    return findings


def compare_c3(row: dict[str, str], code: str | None, fact: dict | None, available: bool) -> list[str]:
    if not available:
        return ["有RID但未配置C3"]
    if fact is None:
        return ["RID未命中本地C3"]
    if code != fact["code"]:
        return ["RID关联药码与输入药码有差异"]
    findings = []
    if fact["archived"] is True:
        findings.append("C3 RID已归档")
    elif fact["archived"] is None:
        findings.append("C3 RID归档状态未核查")
    atc = row["atc_code"].strip().upper()
    if atc and atc not in {entry["code"] for entry in fact["atc"]}:
        findings.append("所选ATC未命中该RID挂接" if fact["atc"] else "本地C3未取到该RID的ATC")
    return findings


def read_input(path: Path, release: str, language: str) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        fields = reader.fieldnames or []
        if missing := INPUT_FIELDS - set(fields):
            raise ValueError(f"输入 CSV 缺列 {', '.join(sorted(missing))}")
        if len(fields) != len(set(fields)) or set(fields).intersection(OUTPUT_FIELDS):
            raise ValueError("输入 CSV 有重名列或已有同名核查列")
        rows, seen = [], set()
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"输入 CSV 第 {reader.line_num} 行列数不一致")
            key = row["row_ref"].strip()
            if not key or key in seen:
                raise ValueError(f"输入 CSV 第 {reader.line_num} 行的 row_ref 为空或重复")
            version = row.get("dictionary", "").strip()
            if version and release_date(version) != release:
                raise ValueError(f"输入 CSV 第 {reader.line_num} 行的词典发行日不同")
            declared = ("zh" if re.search(r"chinese|中文", version, re.I)
                        else "en" if re.search(r"english|英文", version, re.I) else None)
            if declared and declared != language:
                raise ValueError(f"输入 CSV 第 {reader.line_num} 行声明的词典语言与本次要求不同")
            seen.add(key)
            rows.append(row)
    if not rows:
        raise ValueError("输入 CSV 没有用药记录")
    return fields, rows


def json_text(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def audit_rows(rows: list[dict[str, str]], b3: Dictionary, c3: Dictionary | None):
    codes = {code for row in rows if (code := drug_code(row["drug_code"]))}
    rids = {rid for row in rows if (rid := row.get("rid", "").strip())}
    b3_records = b3_facts(b3, codes) if codes else {}
    products = c3_facts(c3, codes, rids) if c3 and (codes or rids) else {}
    candidates = Counter(product["code"] for product in products.values())
    for row in rows:
        code = drug_code(row["drug_code"])
        rid = row.get("rid", "").strip()
        fact = b3_records.get(code)
        product = products.get(rid)
        if fact is not None:
            findings = compare_b3(row, fact)
        elif not row["drug_code"].strip():
            findings = ["药码缺失"]
        elif not code:
            findings = ["药码格式待核，检查原表前导零或数字转换"]
        else:
            findings = ["药码未命中本地B3"]
        if rid:
            findings.extend(compare_c3(row, code, product, c3 is not None))
        elif re.search(r"\bC3\b", row.get("dictionary", ""), re.I):
            findings.append("原表声明C3，产品级匹配待核")
        if not row["verbatim"].strip():
            findings.append("原始药名缺失")
        yield {
            **row, "whodrug_release": b3.release, "whodrug_language": b3.language,
            "whodrug_b3_version": b3.version, "whodrug_b3_name": fact["name"] if fact else "",
            "whodrug_b3_ingredients": json_text(fact["ingredients"]) if fact else "",
            "whodrug_b3_atc": json_text(fact["atc"]) if fact else "",
            "whodrug_b3_reference": fact["source"] if fact else "",
            "whodrug_c3_version": c3.version if c3 else "",
            "whodrug_c3_candidate_count": candidates[code] if c3 and code else "",
            "whodrug_c3_rid_evidence": json_text(product) if product else "",
            "whodrug_findings": "｜".join(findings) if findings else "所核词典字段匹配",
        }


def verify(dictionary: Dictionary) -> dict:
    counts = {}
    for name, path in dictionary.files.items():
        count = 0
        for line, row in dictionary.rows(name):
            if name in ("dd.csv", "dda.csv", "ing.csv"):
                drug_key(row[:3], path, line)
            elif name == "mp.csv":
                drug_key(row[2:5], path, line)
            count += 1
        counts[path.name] = count
    return {"version": dictionary.version, "release": dictionary.release,
            "language": dictionary.language, "rows": counts}


def configured_package(config: Path, language: str, release: str) -> Path:
    if not config.is_file():
        raise ValueError("请先安装并配置词典，或使用 --package 指定官方 ZIP")
    settings = json.loads(config.read_text(encoding="utf-8"))
    if not isinstance(settings, dict) or settings.get("release") != release:
        raise ValueError("本地配置发行日与研究发行日不同，可用 --package 指定正确版本")
    packages = settings.get("packages")
    if not isinstance(packages, dict) or not isinstance(packages.get(language), str):
        raise ValueError(f"本地配置缺少语言 {language} 的词典路径")
    return Path(packages[language]).expanduser()


def run(args, b3: Dictionary, c3: Dictionary | None) -> None:
    validate_release(b3, args.release)
    if c3:
        validate_release(c3, args.release)
    if args.command == "verify":
        print(json_text({"b3": verify(b3), "c3": verify(c3) if c3 else None}))
    elif args.command == "lookup":
        code = drug_code(args.code) if args.code is not None else None
        name = comparison_text(args.name) if args.name is not None else ""
        if not (code or name) or args.c3_limit < 1:
            raise ValueError("请输入完整药码或非空药名，并使用正数 C3 条目上限")
        result = b3_facts(b3, {code} if code else set(), name)
        codes = set(result) | ({code} if code else set())
        products = c3_facts(c3, codes, set()) if c3 and codes else {}
        print(json_text({"release": b3.release, "language": b3.language,
                         "b3_version": b3.version, "b3": list(result.values()),
                         "c3_version": c3.version if c3 else None, "c3_total": len(products),
                         "c3": list(products.values())[:args.c3_limit]}))
    else:
        columns, rows = read_input(args.input, b3.release, b3.language)
        results = list(audit_rows(rows, b3, c3))
        with args.out.open("x", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=[*columns, *OUTPUT_FIELDS])
            writer.writeheader()
            writer.writerows(results)
        print(json_text({"rows": len(results), "no_flags": sum(row["whodrug_findings"] == "所核词典字段匹配"
                                                             for row in results), "output": str(args.out)}))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--package", type=Path, help="官方完整 ZIP，可使用 Google Drive 桌面路径")
    source.add_argument("--b3", type=Path, help="已解压的 B3 CSV 目录")
    parser.add_argument("--c3", type=Path, help="配合 --b3 使用的同版 C3 CSV 目录")
    parser.add_argument("--with-c3", action="store_true", help="从 ZIP 中查询同版 C3")
    parser.add_argument("--config", type=Path, default=Path(__file__).resolve().parents[1] / "local-dictionaries.json",
                        help="安装程序生成的本机词典配置")
    parser.add_argument("--language", choices=("zh", "en"), default="zh", help="词典语言，默认中文")
    parser.add_argument("--release", required=True, help="研究锁定的词典发行日 YYYY-MM-DD")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("verify", help="核对版本、数据语言、CSV 结构与行数")
    lookup = commands.add_parser("lookup", help="按完整药码或精确名称查词典")
    key = lookup.add_mutually_exclusive_group(required=True)
    key.add_argument("--code")
    key.add_argument("--name")
    lookup.add_argument("--c3-limit", type=int, default=30)
    check = commands.add_parser("check", help="批量核对已编码用药 CSV")
    check.add_argument("input", type=Path)
    check.add_argument("--out", type=Path, required=True, help="新建结果 CSV")
    args = parser.parse_args()

    if (args.c3 and not args.b3) or (args.b3 and args.with_c3):
        parser.error("解压目录请使用 --b3 和可选 --c3，ZIP 请使用可选 --with-c3")
    with ExitStack() as stack:
        if args.b3:
            b3 = Dictionary.from_directory(args.b3, "B3", args.language)
            c3 = Dictionary.from_directory(args.c3, "C3", args.language) if args.c3 else None
        else:
            path = args.package or configured_package(args.config, args.language, args.release)
            b3, c3 = open_package(path, args.language, stack, with_c3=args.with_c3)
        run(args, b3, c3)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, csv.Error, BadZipFile) as error:
        print(f"核查中止 — {error}", file=sys.stderr)
        raise SystemExit(2) from None
