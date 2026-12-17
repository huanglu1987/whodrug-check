import csv
import json
import subprocess
import sys
import unittest
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
RELEASE = "2026-09-01"
CODE = "ZZTEST01A01"
CSV_COLUMNS = "row_ref,verbatim,drug_code,coded_name,ingredients,atc_code,rid,dictionary".split(",")


def as_csv(*rows):
    text = StringIO(newline="")
    csv.writer(text).writerows(rows)
    return text.getvalue()


def zip_bytes(entries):
    value = BytesIO()
    with ZipFile(value, "w", ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return value.getvalue()


def synthetic_package(language, *, month="September"):
    chinese = language == "zh"
    product = "合成复方" if chinese else "Synthetic product"
    ingredient = "合成成分" if chinese else "Synthetic ingredient"
    atc = as_csv(("Z01AA", "4", "合成分类甲" if chinese else "Synthetic class A"),
                 ("Z02AA", "4", "合成分类乙" if chinese else "Synthetic class B"))

    def version(form):
        return as_csv((f"WHODRUG GLOBAL {form} {month} 1, 2026", "SYNTHETIC"))

    b3 = zip_bytes({
        "Version.csv": version("B3"),
        "DD.csv": as_csv(("ZZTEST", "01", "A01", "0", "T", "", "", "", "01", "", "", product)),
        "DDA.csv": as_csv(("ZZTEST", "01", "001", "0", "Z01AA", "", "Y"),
                          ("ZZTEST", "01", "001", "0", "Z02AA", "", "U")),
        "ING.csv": as_csv(("ZZTEST", "01", "001", "0", "TEST-CAS")),
        "BNA.csv": as_csv(("TEST-CAS", "ZH" if chinese else "EN", ingredient, "", "")),
        "INA.csv": atc,
    })
    c3 = zip_bytes({
        "Version.csv": version("C3"),
        "version_for_e2b_sep_1_2026/Version.csv": "Sep012026\r\n",
        "MP.csv": as_csv(*[(rid, "", "ZZTEST", "01", "A01", form, "000123456",
                           "N", product, "", "", "", "", "ZZZ", "", "TEST", "", "", "")
                          for rid, form in [("101", "000111"), ("102", "000222")]]),
        "ThG.csv": as_csv(("T1", "Z01AA", "", "Y", "101"), ("T2", "Z02AA", "", "U", "102")),
        "ATC.csv": atc,
        "PF.csv": as_csv(("111", "synthetic drop"), ("222", "synthetic tablet")),
        "STR.csv": as_csv(("123456", "synthetic strength")),
        "CCode.csv": as_csv(("ZZZ", "synthetic country")),
        "ORG.csv": as_csv(("TEST", "synthetic holder", "ZZZ")),
    })
    return zip_bytes({
        "whodrug_global_b3_sep_1_2026.zip": b3,
        "whodrug_global_c3_sep_1_2026.zip": c3,
        "additional_features_whodrug_global_c3_sep_1_2026.zip": zip_bytes({
            "Version.csv": version("C3"),
            "archived_record_c3_sep_1_2026/Archived Record.csv": as_csv(("102",)),
        }),
    })


class WorkflowsTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.source = self.base / "Mounted folder"
        self.source.mkdir()
        self.zh = self.source / "WHODrug Global Chinese 2026 Sep 1.zip"
        self.en = self.source / "WHODrug Global 2026 Sep 1.zip"
        self.zh.write_bytes(synthetic_package("zh"))
        self.en.write_bytes(synthetic_package("en"))

    def invoke(self, script, *args, expected=0):
        return self.invoke_python(script, *args, expected=expected)

    def invoke_python(self, *args, expected=0):
        proc = subprocess.run([sys.executable, "-B", *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, expected, proc.stderr)
        return json.loads(proc.stdout) if expected == 0 else proc.stderr

    def install_from_desktop(self, *, expected=0):
        stub = """
import runpy
import sys
from pathlib import Path
from unittest.mock import patch

test_home = Path(sys.argv.pop(1))
script = sys.argv.pop(1)
with patch.object(Path, "home", return_value=test_home):
    runpy.run_path(script, run_name="__main__")
"""
        return self.invoke_python("-c", stub, self.base, ROOT / "install.py",
                                  "--skills-dir", self.base / "skills",
                                  "--data-dir", self.base / "data", expected=expected)

    def test_zip_lookup_keeps_c3_assignments_separate(self):
        result = self.invoke(ROOT / "scripts/whodrug.py", "--package", self.zh,
                             "--release", RELEASE, "--with-c3", "lookup", "--code", CODE)
        self.assertEqual(result["language"], "zh")
        self.assertEqual({x["code"] for x in result["b3"][0]["atc"]}, {"Z01AA", "Z02AA"})
        products = {product["rid"]: product for product in result["c3"]}
        self.assertEqual(products["101"]["atc"][0]["code"], "Z01AA")
        self.assertEqual(products["102"]["atc"][0]["code"], "Z02AA")
        self.assertFalse(products["101"]["archived"])
        self.assertTrue(products["102"]["archived"])

    def test_same_version_labels_do_not_allow_wrong_language(self):
        issue = self.invoke(ROOT / "scripts/whodrug.py", "--package", self.en, "--release", RELEASE,
                            "verify", expected=2)
        self.assertIn("ATC 文本语言", issue)

    def test_install_cache_and_stream(self):
        for mode in ("cache", "stream"):
            with self.subTest(mode=mode):
                skills = self.base / f"skills-{mode}"
                data = self.base / f"data-{mode}"
                mode_args = ("--mode", "stream") if mode == "stream" else ()
                result = self.invoke(ROOT / "install.py", "--source-dir", self.source,
                                     "--skills-dir", skills, "--data-dir", data, *mode_args)
                installed = Path(result["skill_dir"])
                self.assertEqual(result["mode"], mode)
                self.assertTrue((installed / "SKILL.md").is_file())
                if mode == "cache":
                    for language, source in [("zh", self.zh), ("en", self.en)]:
                        target = Path(result["packages"][language])
                        self.assertEqual(target.parent, data / RELEASE)
                        self.assertEqual(target.read_bytes(), source.read_bytes())
                else:
                    self.assertFalse(data.exists())
                    self.assertEqual(Path(result["packages"]["zh"]), self.zh)
                result = self.invoke(installed / "scripts/whodrug.py", "--language", "en", "--release",
                                     RELEASE, "lookup", "--name", "Synthetic product")
                self.assertEqual(result["b3"][0]["code"], CODE)

    def test_default_install_uses_desktop_without_copying(self):
        desktop = self.base / "Desktop"
        self.source.rename(desktop)
        result = self.install_from_desktop()
        self.assertEqual(result["status"], "installed")
        self.assertEqual(result["mode"], "stream")
        self.assertEqual(Path(result["packages"]["zh"]), desktop / self.zh.name)
        self.assertEqual(Path(result["packages"]["en"]), desktop / self.en.name)
        self.assertFalse((self.base / "data").exists())
        script = Path(result["skill_dir"]) / "scripts/whodrug.py"
        verified = self.invoke(script, "--release", RELEASE, "verify")
        self.assertEqual(verified["b3"]["language"], "zh")

    def test_default_install_preserves_existing_data_paths(self):
        result = self.invoke(ROOT / "install.py", "--source-dir", self.source,
                             "--mode", "stream", "--skills-dir", self.base / "skills")
        config = Path(result["skill_dir"]) / "local-dictionaries.json"
        before = config.read_bytes()
        repeat = self.install_from_desktop()
        self.assertEqual(repeat["status"], "already-installed")
        self.assertEqual(repeat["packages"], result["packages"])
        self.assertEqual(config.read_bytes(), before)

    def test_default_install_identifies_missing_desktop_archive(self):
        desktop = self.base / "Desktop"
        desktop.mkdir()
        self.zh.rename(desktop / self.zh.name)
        error = self.install_from_desktop(expected=2)
        self.assertIn(self.en.name, error)
        self.assertNotIn(self.zh.name, error)
        self.assertFalse((self.base / "skills").exists())

    def test_wrong_release_stops_before_installing(self):
        self.en.write_bytes(synthetic_package("en", month="March"))
        skills = self.base / "skills"
        message = self.invoke(ROOT / "install.py", "--source-dir", self.source, "--skills-dir", skills,
                              "--data-dir", self.base / "data", expected=2)
        self.assertIn("发行日不匹配", message)
        self.assertFalse(skills.exists())

    def test_audit_preserves_input_and_reports_rid_mismatch(self):
        source = self.base / "input.csv"
        source.write_text(as_csv(CSV_COLUMNS, ("S!4", "合成原始药名", CODE, "合成复方", "合成成分",
                                              "Z01AA", "102", RELEASE)), encoding="utf-8")
        before = source.read_bytes()
        result_path = self.base / "result.csv"
        result = self.invoke(ROOT / "scripts/whodrug.py", "--package", self.zh, "--release", RELEASE,
                             "--with-c3", "check", source, "--out", result_path)
        self.assertEqual(result["rows"], 1)
        self.assertEqual(source.read_bytes(), before)
        with result_path.open(encoding="utf-8-sig", newline="") as report:
            row = next(csv.DictReader(report))
        self.assertEqual(row["row_ref"], "S!4")
        self.assertIn("所选ATC未命中该RID挂接", row["whodrug_findings"])
        self.assertIn("已归档", row["whodrug_findings"])


if __name__ == "__main__":
    unittest.main()
