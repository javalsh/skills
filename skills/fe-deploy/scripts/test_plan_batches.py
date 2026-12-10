#!/usr/bin/env python3
"""Offline CLI regression tests with synthetic, manually selected artifacts."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("plan_batches.py")


def artifact(number=0, **fields):
    return dict({"name": "item-{}".format(number), "type": "pages",
                 "url": "opaque:artifact/{}".format(number)}, **fields)


class PlanBatchesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.input = self.base / "人工核查 artifacts.json"
        self.write_items([artifact()])

    def write_items(self, items):
        self.input.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")

    def invoke(self, flags=(), include_input=True):
        command = [sys.executable, "-B", str(SCRIPT)]
        if include_input:
            command += ["--artifacts", str(self.input)]
        return subprocess.run(command + list(flags), cwd=str(self.base),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, check=False, timeout=10)

    def result(self, items, flags=()):
        self.write_items(items)
        process = self.invoke(flags)
        self.assertEqual(process.returncode, 0, process.stderr.decode("utf-8"))
        self.assertEqual(process.stderr, b"")
        return json.loads(process.stdout.decode("utf-8"))

    def assert_plan(self, output, groups, batch_size=None, mode="list"):
        self.assertEqual(output, {
            "mode": mode,
            "artifact_count": sum(len(group) for group in groups),
            "batch_size": batch_size,
            "batch_count": len(groups),
            "batches": [{"index": index, "count": len(group), "artifacts": group,
                         "urls": [item["url"] for item in group]}
                        for index, group in enumerate(groups, 1)],
        })
        self.assertTrue(all(batch["count"] > 0 for batch in output["batches"]))

    def invalid(self, flags=(), include_input=True):
        process = self.invoke(flags, include_input)
        self.assertEqual(process.returncode, 2)
        self.assertEqual(process.stdout, b"")
        self.assertRegex(process.stderr, b"(?:invalid input:|error:)")
        self.assertNotIn(b"Traceback", process.stderr)
        self.assertLess(len(process.stderr), 1200)

    def test_twenty_artifacts_in_four_batches_of_five(self):
        items = [artifact(i) for i in range(20)]
        self.assert_plan(self.result(items, ["--batch-size", "5"]),
                         [items[:5], items[5:10], items[10:15], items[15:20]], 5)

    def test_twenty_one_artifacts_have_a_final_singleton(self):
        items = [artifact(i) for i in range(21)]
        self.assert_plan(self.result(items, ["--batch-size", "5"]),
                         [items[:5], items[5:10], items[10:15], items[15:20], items[20:]], 5)

    def test_single_artifact(self):
        self.assert_plan(self.result([artifact()]), [[artifact()]])

    def test_empty_artifacts_never_create_empty_batches(self):
        for mode in ("list", "build", "deploy"):
            for size in (None, 1, 5):
                with self.subTest(mode=mode, size=size):
                    flags = ["--mode", mode]
                    if size is not None:
                        flags += ["--batch-size", str(size)]
                    self.assert_plan(self.result([], flags), [], size, mode)

    def test_batch_size_one(self):
        items = [artifact(i) for i in range(3)]
        self.assert_plan(self.result(items, ["--batch-size", "1"]),
                         [[items[0]], [items[1]], [items[2]]], 1)

    def test_batch_size_larger_than_total(self):
        items = [artifact(0), artifact(1)]
        self.assert_plan(self.result(items, ["--batch-size", "100"]), [items], 100)

    def test_omitted_batch_size_means_one_batch_and_null_size(self):
        items = [artifact(i) for i in range(21)]
        self.assert_plan(self.result(items), [items])

    def test_exact_duplicates_are_removed_before_batching(self):
        a, b, c = artifact(0), artifact(1), artifact(2)
        self.assert_plan(self.result([a, a, b, a, c, b, c], ["--batch-size", "2"]),
                         [[a, b], [c]], 2)

    def test_duplicate_object_key_order_does_not_change_metadata(self):
        first = artifact(details={"label": "中文", "enabled": True})
        second = {"details": {"enabled": True, "label": "中文"},
                  "url": first["url"], "type": first["type"], "name": first["name"]}
        self.assert_plan(self.result([first, second]), [[first]])

    def test_same_url_with_conflicting_metadata_is_rejected(self):
        original = artifact(scope="pages", details={"revision": 1})
        for changes in ({"name": "other"}, {"type": "widgets"}, {"scope": "widgets"},
                        {"details": {"revision": 2}}, {"extra": None}):
            with self.subTest(changes=changes):
                self.write_items([original, artifact(1), dict(original, **changes)])
                self.invalid(["--batch-size", "1"])

    def test_same_url_with_missing_metadata_is_a_conflict(self):
        self.write_items([artifact(scope=""), artifact()])
        self.invalid()

    def test_same_url_with_different_json_value_types_is_a_conflict(self):
        for left, right in ((True, 1), (False, 0), (1, 1.0),
                            ({"nested": [True]}, {"nested": [1]})):
            with self.subTest(left=left, right=right):
                self.write_items([artifact(details=left), artifact(details=right)])
                self.invalid()

    def test_first_occurrence_order_is_stable(self):
        a, b, c, d = [artifact(i) for i in (9, 2, 7, 1)]
        self.assert_plan(self.result([a, b, a, c, b, d], ["--batch-size", "2"]),
                         [[a, b], [c, d]], 2)

    def test_same_name_and_type_with_different_urls_count_independently(self):
        items = [artifact(url="opaque:one"), artifact(url="opaque:two")]
        self.assert_plan(self.result(items, ["--batch-size", "1"]),
                         [[items[0]], [items[1]]], 1)

    def test_urls_are_not_trimmed_decoded_or_normalized(self):
        urls = ["  ada:不透明?x=%2F#Keep  ", "ada:不透明?x=%2F#Keep",
                "ada:不透明?x=/#Keep", "HTTP://Example.COM/A", "http://example.com/A",
                "opaque:line\nnext\t", "opaque:\\backslash"]
        items = [artifact(url=url) for url in urls]
        self.assert_plan(self.result(items), [items])

    def test_chinese_is_emitted_as_utf8_not_ascii_escapes(self):
        item = artifact(name="中文页面", url="ada:中文地址", title="人工核查完成")
        self.write_items([item])
        process = self.invoke()
        self.assertEqual(process.returncode, 0, process.stderr.decode("utf-8"))
        self.assertEqual(process.stderr, b"")
        self.assertIn("中文页面".encode("utf-8"), process.stdout)
        self.assertIn("人工核查完成".encode("utf-8"), process.stdout)
        self.assert_plan(json.loads(process.stdout.decode("utf-8")), [[item]])

    def test_original_metadata_and_supported_structure_are_preserved(self):
        items = [artifact(0, name="./nested.page", scope="./pages", type="custom-type",
                          details={"values": [None, True, 1, 1.5, "中文", {"nested": []}]},
                          unknown_field=" keep spaces "),
                 artifact(1, name="@team/ui", type="shared-packages", scope=""),
                 artifact(2, type="shared-modules"), artifact(3, type="widgets")]
        self.assert_plan(self.result(items), [items])

    def test_list_mode(self):
        items = [artifact()]
        self.assert_plan(self.result(items, ["--mode", "list"]), [items], mode="list")

    def test_build_mode(self):
        items = [artifact()]
        self.assert_plan(self.result(items, ["--mode", "build"]), [items], mode="build")

    def test_deploy_mode(self):
        items = [artifact()]
        self.assert_plan(self.result(items, ["--mode", "deploy"]), [items], mode="deploy")

    def test_repeated_planning_is_byte_deterministic_and_does_not_write_files(self):
        self.write_items([artifact(2), artifact(1), artifact(2)])
        before = {path.relative_to(self.base): path.read_bytes()
                  for path in self.base.rglob("*") if path.is_file()}
        for mode in ("list", "build", "deploy"):
            with self.subTest(mode=mode):
                flags = ["--mode", mode, "--batch-size", "1"]
                first, second = self.invoke(flags), self.invoke(flags)
                self.assertEqual(first.returncode, 0, first.stderr.decode("utf-8"))
                self.assertEqual(second.returncode, 0, second.stderr.decode("utf-8"))
                self.assertEqual(first.stderr, b"")
                self.assertEqual(second.stderr, b"")
                self.assertEqual(first.stdout, second.stdout)
                self.assert_plan(json.loads(first.stdout), [[artifact(2)], [artifact(1)]], 1, mode)
        after = {path.relative_to(self.base): path.read_bytes()
                 for path in self.base.rglob("*") if path.is_file()}
        self.assertEqual(after, before)

    def test_artifacts_argument_is_required(self):
        self.invalid(include_input=False)

    def test_missing_option_values(self):
        for flag in ("--artifacts", "--mode", "--batch-size"):
            with self.subTest(flag=flag):
                self.invalid([flag])

    def test_zero_and_negative_batch_sizes(self):
        for value in ("0", "-1", "-5"):
            with self.subTest(value=value):
                self.invalid(["--batch-size", value])

    def test_non_integer_batch_sizes(self):
        for value in ("1.5", "5.0", "1e2", "true", "NaN", "five", "", "1_000"):
            with self.subTest(value=value):
                self.invalid(["--batch-size", value])

    def test_unknown_modes(self):
        for value in ("preview", "release", "LIST", "", "build-and-deploy"):
            with self.subTest(value=value):
                self.invalid(["--mode", value])

    def test_unknown_arguments(self):
        self.invalid(["--output", "result.json"])
        self.invalid(["--batch", "5"])

    def test_non_array_json(self):
        for value in (None, {}, {"artifacts": []}, "text", 3, True):
            with self.subTest(value=value):
                self.write_items(value)
                self.invalid()

    def test_non_object_artifacts(self):
        for value in (None, [], "home", 1, True):
            with self.subTest(value=value):
                self.write_items([artifact(), value])
                self.invalid()

    def test_missing_required_fields(self):
        for field in ("name", "type", "url"):
            with self.subTest(field=field):
                item = artifact()
                del item[field]
                self.write_items([item])
                self.invalid()

    def test_invalid_required_field_values(self):
        for field in ("name", "type", "url"):
            for value in (None, 3, True, [], {}, "", " \t\n"):
                with self.subTest(field=field, value=value):
                    self.write_items([artifact(**{field: value})])
                    self.invalid()

    def test_invalid_scope_values(self):
        for value in (None, 1, True, [], {}):
            with self.subTest(value=value):
                self.write_items([artifact(scope=value)])
                self.invalid()

    def test_unsafe_names_and_scopes_follow_existing_validator(self):
        for field in ("name", "scope"):
            for value in ("../bad", "/tmp/bad", "a/../b", "C:/bad", "a\x00b", ".", "a//b"):
                with self.subTest(field=field, value=value):
                    self.write_items([artifact(**{field: value})])
                    self.invalid()

    def test_malformed_json(self):
        for text in ("", "{", "[", "[{},]", "[] trailing", "[] []", "// comment\n[]"):
            with self.subTest(text=text):
                self.input.write_text(text, encoding="utf-8")
                self.invalid()

    def test_nonfinite_json_metadata_is_rejected(self):
        for value in ("NaN", "Infinity", "-Infinity", "1e999"):
            with self.subTest(value=value):
                text = '[{"name":"home","type":"pages","url":"opaque:x","value":' + value + '}]'
                self.input.write_text(text, encoding="utf-8")
                self.invalid()

    def test_invalid_utf8(self):
        self.input.write_bytes(b"\xff\xfe")
        self.invalid()

    def test_unpaired_unicode_surrogate_is_reported_without_traceback(self):
        self.input.write_text('[{"name":"home","type":"pages","url":"opaque:x",'
                              '"label":"\\ud800"}]', encoding="utf-8")
        self.invalid()

    def test_missing_input_file(self):
        self.input.unlink()
        self.invalid()

    def test_directory_input(self):
        self.invalid(["--artifacts", str(self.base)])

    def test_excessively_nested_json_is_reported_without_traceback(self):
        self.input.write_text("[" * 2000 + "]" * 2000, encoding="utf-8")
        self.invalid()


if __name__ == "__main__":
    unittest.main()
