#!/usr/bin/env python3
"""Regression tests using synthetic metadata and disposable repositories."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("affected_artifacts.py")
SPEC = importlib.util.spec_from_file_location("affected_artifacts", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def artifact(name="home", type_="pages", **fields):
    return dict(name=name, type=type_, url="opaque:unchanged/" + name, **fields)


class AffectedArtifactsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.repo = self.base / "repo"
        self.repo.mkdir()
        self.artifacts = self.base / "artifacts.json"
        self.artifacts.write_text(json.dumps([artifact()]), encoding="utf-8")

    def directory(self, path):
        (self.repo / path).mkdir(parents=True, exist_ok=True)

    def invoke(self, paths="", artifacts=None, flags=(), repo=True):
        if artifacts is not None:
            self.artifacts.write_text(json.dumps(artifacts), encoding="utf-8")
        command = [sys.executable, "-B", str(SCRIPT), "--artifacts", str(self.artifacts)]
        if repo:
            command += ["--repo", str(self.repo)]
        command += list(flags)
        payload = paths.encode("utf-8") if isinstance(paths, str) else paths
        return subprocess.run(command, input=payload, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, check=False)

    def result(self, paths="", artifacts=None, flags=(), code=0):
        process = self.invoke(paths, artifacts, flags)
        self.assertEqual(process.returncode, code, process.stderr.decode("utf-8"))
        self.assertEqual(process.stderr, b"")
        output = json.loads(process.stdout)
        for key in ("matched", "ignored", "unmatched", "ambiguous"):
            self.assertIsInstance(output[key], list)
        return output

    def invalid(self, **kwargs):
        process = self.invoke(**kwargs)
        self.assertEqual(process.returncode, 2)
        self.assertEqual(process.stdout, b"")
        self.assertTrue(process.stderr)
        self.assertNotIn(b"Traceback", process.stderr)

    def test_normalization_preserves_significant_characters(self):
        for path in (".env", "..hidden", " pages/home/a ", "pages/home/中文\n a.md"):
            with self.subTest(path=path):
                self.assertEqual(MODULE.normalize_path(path), path)
        self.assertEqual(MODULE.normalize_path("././.hidden/a"), ".hidden/a")

    def test_normalization_rejects_unsafe_paths(self):
        for path in ("/etc/passwd", "../home", "./../home", "pages/../home", "",
                     ".", "./", "pages/\x00bad", "C:/absolute", "C:\\absolute",
                     "\\\\server\\share"):
            with self.subTest(path=path):
                with self.assertRaises(ValueError):
                    MODULE.normalize_path(path)

    def test_all_supported_types_and_opaque_metadata(self):
        items = [artifact(), artifact("clock", "widgets"),
                 artifact("util", "shared-modules"),
                 artifact("@team/ui", "shared-packages", scope="extensions/shared-packages")]
        items[0]["url"] = "  ada:opaque?x=%2F#DoNotRewrite  "
        items[0]["details"] = {"revision": 7}
        roots = ["pages/home", "widgets/clock", "extensions/shared-modules/util",
                 "node_modules/@team/ui"]
        for root in roots:
            self.directory(root)
        paths = [root + "/index.ts" for root in roots]
        output = self.result("\n".join(paths), items)
        self.assertEqual(output["matched"], [
            {"artifact": item, "files": [path]} for item, path in zip(items, paths)])
        self.assertEqual(output["unmatched"], [])
        self.assertEqual(output["ambiguous"], [])

    def test_scope_overrides_default_type_root(self):
        for scope in ("pages", "widgets", "extensions/shared-modules"):
            with self.subTest(scope=scope):
                self.directory(scope + "/scoped")
                item = artifact("scoped", "shared-modules", scope=scope)
                output = self.result(scope + "/scoped/index.ts", [item])
                self.assertEqual(output["matched"], [
                    {"artifact": item, "files": [scope + "/scoped/index.ts"]}])
        output = self.result("pages/home/a.ts", [artifact(scope="widgets")], code=3)
        self.assertEqual(output["unmatched"], ["pages/home/a.ts"])

    def test_shared_packages_never_use_extensions_scope(self):
        path = "extensions/shared-packages/ui/a.ts"
        self.directory("extensions/shared-packages/ui")
        output = self.result(path, [artifact("ui", "shared-packages",
                                             scope="extensions/shared-packages")], code=3)
        self.assertEqual(output["unmatched"], [path])

    def test_literal_and_slashed_names_with_single_layout(self):
        for type_ in ("pages", "widgets"):
            for name, suffix in (("one.two", "one.two"), ("three.four", "three/four")):
                with self.subTest(type_=type_, suffix=suffix):
                    root = type_ + "/" + suffix
                    self.directory(root)
                    item = artifact(name, type_)
                    output = self.result(root + "/index.ts", [item])
                    self.assertEqual(output["matched"], [
                        {"artifact": item, "files": [root + "/index.ts"]}])

    def test_two_existing_layouts_are_not_automatically_expanded(self):
        self.directory("pages/one.two")
        self.directory("pages/one/two")
        path = "pages/one.two/index.ts"
        output = self.result(path, [artifact("one.two")], code=3)
        self.assertEqual(output["matched"], [])
        self.assertEqual(output["ambiguous"][0]["file"], path)
        self.assertTrue(output["ambiguous"][0]["reason"])
        self.assertEqual(output["ambiguous"][0]["candidates"][0]["directories"],
                         ["pages/one.two", "pages/one/two"])

    def test_deleted_directories_still_have_exact_metadata_owners(self):
        for type_, root in (("pages", "pages/one.two"), ("pages", "pages/one/two"),
                            ("widgets", "widgets/one/two"),
                            ("shared-modules", "extensions/shared-modules/one.two"),
                            ("shared-packages", "node_modules/one.two")):
            with self.subTest(root=root):
                item = artifact("one.two", type_)
                output = self.result(root + "/deleted.ts", [item])
                self.assertEqual(output["matched"], [
                    {"artifact": item, "files": [root + "/deleted.ts"]}])

    def test_deleted_alias_and_existing_layout_require_review(self):
        self.directory("widgets/one.two")
        output = self.result("widgets/one/two/deleted.ts", [artifact("one.two", "widgets")], code=3)
        self.assertEqual(output["matched"], [])
        self.assertEqual(len(output["ambiguous"]), 1)

    def test_two_deleted_layouts_require_review(self):
        output = self.result("pages/a.b/old.ts\npages/a/b/old.ts", [artifact("a.b")], code=3)
        self.assertEqual(output["matched"], [])
        self.assertEqual(len(output["ambiguous"]), 2)

    def test_multiple_artifacts_are_ambiguous_even_when_deleted(self):
        items = [artifact("a.b"), artifact("a/b")]
        output = self.result("pages/a/b/old.ts", items, code=3)
        self.assertEqual(output["matched"], [])
        self.assertEqual([candidate["artifact"] for candidate in output["ambiguous"][0]["candidates"]], items)
        self.assertEqual(output["unmatched"], [])

    def test_nested_owners_are_not_resolved_by_longest_prefix(self):
        output = self.result("pages/home/child/index.ts", [artifact(), artifact("home/child")], code=3)
        self.assertEqual(len(output["ambiguous"][0]["candidates"]), 2)
        self.assertEqual(output["matched"], [])

    def test_duplicate_artifacts_and_paths_are_deduplicated(self):
        output = self.result("pages/home/a.ts\n./pages/home/a.ts\npages/home/a.ts\n",
                             [artifact(), artifact()])
        self.assertEqual(output["matched"], [{"artifact": artifact(), "files": ["pages/home/a.ts"]}])

    def test_tooling_agent_and_type_declaration_files_have_ignore_evidence(self):
        paths = [".cursor/commands/opsx-apply.md", ".vscode/settings.json", ".qoder/mcp.json",
                 ".ai-tracker/events.json", ".idea/workspace.xml", ".github/workflows/ci.yml",
                 ".gitlab/merge_request_templates/default.md", "types/shims-vue.d.ts",
                 "pages/home/env.d.ts", "AGENTS.md", "CLAUDE.md", ".cursorrules"]
        output = self.result("\n".join(paths))
        self.assertEqual(output["matched"], [])
        self.assertEqual([item["file"] for item in output["ignored"]], paths)
        self.assertTrue(all(item["reason"] for item in output["ignored"]))
        self.assertEqual(output["unmatched"], [])

    def test_build_and_ci_configuration_still_requires_review(self):
        paths = [".gitlab-ci.yml", ".eslintrc.js", ".eslintignore", ".stylelintrc.js",
                 ".gitignore", "babel.config.js", "tsconfig.json", ".browserslistrc",
                 "env/pre.json", "hosts-config.json", ".handoff-unresolved-items.md"]
        output = self.result("\n".join(paths), code=3)
        self.assertEqual(output["unmatched"], paths)
        self.assertEqual(output["ignored"], [])

    def test_tooling_directory_rule_matches_repository_root_only(self):
        paths = ["common/.vscode/settings.json", "common/.cursor/rules.md", "common/.idea/x.xml"]
        output = self.result("\n".join(paths), code=3)
        self.assertEqual(output["ignored"], [])
        self.assertEqual(output["unmatched"], paths)

    def test_agent_documents_and_type_declarations_are_ignored_at_any_depth(self):
        paths = ["common/AGENTS.md", "pages/home/CLAUDE.md", "common/types/lib.d.ts"]
        output = self.result("\n".join(paths))
        self.assertEqual([item["file"] for item in output["ignored"]], paths)
        self.assertTrue(all(item["reason"] for item in output["ignored"]))
        self.assertEqual(output["unmatched"], [])

    def test_known_documentation_has_ignore_evidence(self):
        paths = ["openspec/change/code.ts", "README.md", "CHANGELOG.txt", "CONTRIBUTING.rst",
                 "LICENSE", "docs/guide.md", "pages/home/docs/guide.txt", "pages/home/README.md"]
        output = self.result("\n".join(paths))
        self.assertEqual(output["matched"], [])
        self.assertEqual([item["file"] for item in output["ignored"]], paths)
        self.assertTrue(all(item["reason"] for item in output["ignored"]))
        self.assertEqual(output["unmatched"], [])

    def test_runtime_markdown_and_code_are_not_documentation(self):
        paths = ["pages/home/content.md", "pages/home/view.mdx", "pages/home/README.mdx",
                 "pages/home/README.ts", "pages/home/docs/view.mdx", "pages/home/docs/helper.ts"]
        output = self.result("\n".join(paths))
        self.assertEqual(output["matched"], [{"artifact": artifact(), "files": paths}])
        self.assertEqual(output["ignored"], [])
        unknown = ["docs/runtime.ts", "docs/view.mdx", "content.md", "README.json"]
        output = self.result("\n".join(unknown), code=3)
        self.assertEqual(output["unmatched"], unknown)

    def test_configuration_dependencies_and_unknown_code_require_review(self):
        paths = ["package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lockb",
                 ".env", "vite.config.ts", "src/index.ts", "pages/unknown/index.ts",
                 "pages/home/package.json", "pages/home/yarn.lock", "pages/home-other/a.ts"]
        output = self.result("\n".join(paths), code=3)
        self.assertEqual(output["unmatched"], paths)
        self.assertEqual(output["matched"], [])
        self.assertTrue(output["summary"]["manual_review_required"])

    def test_unsupported_type_is_never_guessed_from_scope(self):
        output = self.result("pages/home/a.ts", [artifact(type_="unknown", scope="pages")], code=3)
        self.assertEqual(output["unmatched"], ["pages/home/a.ts"])
        self.assertEqual(output["matched"], [])

    def test_api_entries_type_uses_literal_dot_layout(self):
        item = artifact("activity.getCumulativeOrders", "entries", scope="entries")
        root = "entries/activity.getCumulativeOrders"
        self.directory(root)
        output = self.result(root + "/index.js", [item])
        self.assertEqual(output["matched"], [{"artifact": item, "files": [root + "/index.js"]}])
        self.assertEqual(output["summary"]["unsupported_types"], [])

    def test_entries_type_also_accepts_nested_layout(self):
        item = artifact("activity.getCumulativeOrders", "entries", scope="entries")
        self.directory("entries/activity/getCumulativeOrders")
        output = self.result("entries/activity/getCumulativeOrders/index.js", [item])
        self.assertEqual(output["matched"], [
            {"artifact": item, "files": ["entries/activity/getCumulativeOrders/index.js"]}])

    def test_unsupported_types_are_listed_with_counts(self):
        items = [artifact("worker", "server-workers"), artifact("other", "extensions")]
        output = self.result("extensions/server-worker.js", items, code=3)
        self.assertEqual(output["summary"]["unsupported_types"],
                         [{"type": "extensions"}, {"type": "server-workers"}])
        self.assertIn("unsupported", output["summary"]["message"])

    def test_existing_non_directory_is_not_an_artifact_root(self):
        self.directory("pages")
        (self.repo / "pages/home").write_text("not a directory", encoding="utf-8")
        output = self.result("pages/home", code=3)
        self.assertEqual(output["unmatched"], ["pages/home"])

    def test_null_input_preserves_unicode_spaces_newlines_and_dots(self):
        paths = ["pages/home/中文\n 新文件.ts", "pages/home/ spaced .ts ",
                 ".env", "..hidden/file", "pages/home/with\rreturn.ts", "pages/home/with\\slash.ts"]
        output = self.result("\x00".join(paths + [paths[0]]) + "\x00", flags=["--null"], code=3)
        self.assertEqual(output["matched"][0]["files"], paths[:2] + paths[4:])
        self.assertEqual(output["unmatched"], paths[2:4])

    def test_text_file_and_stdin_preserve_whitespace(self):
        paths = "pages/home/ leading.ts \npages/home/中文.ts\n"
        file = self.base / "changed files.txt"
        file.write_bytes(paths.encode("utf-8"))
        output = self.result(flags=["--files", str(file)])
        self.assertEqual(output["matched"][0]["files"], ["pages/home/ leading.ts ", "pages/home/中文.ts"])
        self.assertEqual(self.result(paths, flags=["--files", "-"]), output)

    def test_null_file_preserves_both_rename_paths(self):
        paths = ["pages/old/旧\n名.ts", "widgets/new/新 名.ts"]
        file = self.base / "git-diff.z"
        file.write_bytes(("\x00".join(paths) + "\x00").encode("utf-8"))
        output = self.result(artifacts=[artifact("old"), artifact("new", "widgets")],
                             flags=["--null", "--files", str(file)])
        self.assertEqual([item["files"] for item in output["matched"]], [[paths[0]], [paths[1]]])

    def test_mr_json_merged_old_and_new_paths(self):
        paths = ["pages/old/deleted.ts", "widgets/new/新\n名.ts", "./pages/old/deleted.ts"]
        file = self.base / "mr.json"
        file.write_text(json.dumps(paths), encoding="utf-8")
        items = [artifact("old"), artifact("new", "widgets")]
        output = self.result(artifacts=items, flags=["--files-json", str(file)])
        self.assertEqual([item["files"] for item in output["matched"]], [[paths[0]], [paths[1]]])
        self.assertEqual(self.result(json.dumps(paths), items, ["--files-json", "-"]), output)

    def test_empty_input_and_zero_artifacts_are_explicit(self):
        for paths, flags in (("", []), ("", ["--null"]), ("[]", ["--files-json", "-"])):
            with self.subTest(flags=flags):
                output = self.result(paths, [], flags)
                self.assertEqual(output["summary"]["artifact_count"], 0)
                self.assertEqual(output["summary"]["matched_artifact_count"], 0)
                self.assertTrue(output["summary"]["message"])
                self.assertFalse(output["summary"]["manual_review_required"])
                self.assertTrue(all(output[key] == [] for key in ("matched", "ignored", "unmatched", "ambiguous")))
        self.assertEqual(self.result("src/a.ts", [], code=3)["unmatched"], ["src/a.ts"])

    def test_invalid_metadata_is_reported_without_traceback(self):
        invalid = [{}, [None], ["home"], [1], [{"name": "home", "type": "pages"}]]
        for key in ("name", "type", "url"):
            for value in (None, 3, True, [], {}, "", "  "):
                invalid.append([dict(artifact(), **{key: value})])
        for scope in (None, 1, [], {}):
            invalid.append([dict(artifact(), scope=scope)])
        for items in invalid:
            with self.subTest(items=items):
                self.invalid(artifacts=items)

    def test_unsafe_metadata_is_rejected(self):
        for key in ("name", "scope"):
            for value in ("../bad", "/tmp/bad", "./../bad", "pages/../bad", "C:/bad", "bad\x00name"):
                with self.subTest(key=key, value=value):
                    self.invalid(artifacts=[dict(artifact(), **{key: value})])

    def test_unsafe_changed_paths_are_rejected_before_ignoring(self):
        for path in ("/pages/home/a.ts", "../pages/home/a.ts", "openspec/../secret.ts", "docs/../../README.md"):
            with self.subTest(path=path):
                self.invalid(paths=path)

    def test_symlinks_cannot_escape_the_repository(self):
        (self.repo / "pages").symlink_to(self.base, target_is_directory=True)
        self.invalid(paths="pages/home/a.ts")

    def test_invalid_json_encoding_and_missing_inputs(self):
        for content in (b"{", b"\xff"):
            self.artifacts.write_bytes(content)
            self.invalid()
        self.artifacts.write_text(json.dumps([artifact()]), encoding="utf-8")
        for content in ("{}", '["a", 1]', '[""]', '[null]', '["../a"]', "{", '["a\\u0000b"]'):
            with self.subTest(content=content):
                self.invalid(paths=content, flags=["--files-json", "-"])
        self.invalid(paths=b"\xff")
        self.invalid(paths="pages/home/a.ts\x00")
        self.invalid(paths="a\x00\x00b", flags=["--null"])
        self.invalid(flags=["--files", str(self.base / "missing")])
        self.invalid(flags=["--files-json", str(self.base / "missing")])
        self.artifacts.unlink()
        self.invalid()

    def test_repo_is_required_and_must_be_a_directory(self):
        self.invalid(repo=False)
        self.invalid(flags=["--repo", str(self.base / "missing")])
        self.invalid(flags=["--repo", str(self.artifacts)])

    def test_incompatible_input_flags_are_rejected(self):
        self.invalid(paths="[]", flags=["--files", "-", "--files-json", "-"])
        self.invalid(paths="[]", flags=["--null", "--files-json", "-"])

    def test_partial_match_keeps_evidence_and_returns_three(self):
        output = self.result("pages/home/a.ts\nREADME.md\nsrc/unknown.ts", code=3)
        self.assertEqual(output["matched"], [{"artifact": artifact(), "files": ["pages/home/a.ts"]}])
        self.assertEqual(output["ignored"][0]["file"], "README.md")
        self.assertEqual(output["unmatched"], ["src/unknown.ts"])


if __name__ == "__main__":
    unittest.main()
