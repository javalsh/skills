#!/usr/bin/env python3
"""Regression tests for shared-module importer reverse lookup."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("shared_module_impact.py")


class SharedModuleImpactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.repo = self.base / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "--initial-branch=main")
        (self.repo / "package.json").write_text('{"name":"demo"}', encoding="utf-8")

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.repo),
             "-c", "user.email=test@example.invalid", "-c", "user.name=test", *args],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)

    def write(self, path, content):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "case")
        return self.git("rev-parse", "HEAD").stdout.decode().strip()

    def module(self, name="use-alert-info"):
        return {"type": "shared-modules", "name": name, "scope": "extensions/shared-modules",
                "url": "host.local/extensions/shared-modules/" + name}

    def page(self, name="home"):
        return {"type": "pages", "name": name, "scope": "pages", "url": "host.local/" + name}

    def widget(self, name="clock"):
        return {"type": "widgets", "name": name, "scope": "widgets", "url": "host.local/widgets/" + name}

    def invoke(self, artifacts, changed, rev=None, repo=None, extra=()):
        payload = json.dumps(artifacts)
        record = self.base / "artifacts.json"
        record.write_text(payload, encoding="utf-8")
        listing = self.base / "changed.json"
        listing.write_text(json.dumps(changed), encoding="utf-8")
        command = [sys.executable, "-B", str(SCRIPT), "--repo",
                   str(self.repo if repo is None else repo), "--artifacts", str(record),
                   "--files-json", str(listing), *extra]
        if rev:
            command += ["--rev", rev]
        return subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)

    def result(self, artifacts, changed, rev=None, code=0, **kwargs):
        process = self.invoke(artifacts, changed, rev, **kwargs)
        self.assertEqual(process.returncode, code, process.stderr.decode("utf-8"))
        self.assertNotIn(b"Traceback", process.stderr)
        return json.loads(process.stdout)

    def test_module_change_without_referrers_reports_module_only(self):
        rev = self.commit()
        output = self.result([self.module()], ["extensions/shared-modules/use-alert-info/index.js"], rev)
        self.assertEqual(output["summary"]["module_count"], 1)
        self.assertEqual(output["runtime_referrers"], [])
        self.assertEqual(output["modules"][0]["importers"], [])

    def test_bare_and_relative_alias_imports_are_found(self):
        self.write("extensions/shared-modules/use-alert-info/index.js", "export default 1\n")
        self.write("pages/home/index.js", "import a from 'extensions/shared-modules/use-alert-info'\n")
        self.write("pages/home/index.server.js",
                   "import b from '../../extensions/shared-modules/use-alert-info'\n")
        rev = self.commit()
        output = self.result([self.module(), self.page()],
                             ["extensions/shared-modules/use-alert-info/index.js"], rev)
        self.assertEqual(sorted(item["file"] for item in output["modules"][0]["importers"]),
                         ["pages/home/index.js", "pages/home/index.server.js"])
        self.assertEqual([item["artifact"]["name"] for item in output["runtime_referrers"]], ["home"])
        self.assertEqual(output["unresolved"], [])

    def test_one_host_listing_two_modules_is_reported_once(self):
        self.write("extensions/shared-modules/a-mod/index.js", "export default 1\n")
        self.write("extensions/shared-modules/b-mod/index.js", "export default 2\n")
        self.write("pages/home/index.js",
                   "import a from 'extensions/shared-modules/a-mod'\n"
                   "import b from 'extensions/shared-modules/b-mod'\n")
        rev = self.commit()
        output = self.result([self.module("a-mod"), self.module("b-mod"), self.page()],
                             ["extensions/shared-modules/a-mod/index.js",
                              "extensions/shared-modules/b-mod/index.js"], rev)
        self.assertEqual([item["artifact"]["name"] for item in output["runtime_referrers"]], ["home"])
        self.assertEqual(sorted(item["via"] for item in output["runtime_referrers"])[0], ["a-mod", "b-mod"])

    def test_prefix_names_do_not_collide(self):
        self.write("extensions/shared-modules/use-alert/index.js", "export default 1\n")
        self.write("extensions/shared-modules/use-alert-info/index.js", "export default 2\n")
        self.write("pages/home/index.js", "import a from 'extensions/shared-modules/use-alert-info'\n")
        rev = self.commit()
        output = self.result([self.module("use-alert"), self.module("use-alert-info"), self.page()],
                             ["extensions/shared-modules/use-alert/index.js"], rev)
        self.assertEqual(output["runtime_referrers"], [])

    def test_transitive_module_dependency_is_closed(self):
        self.write("extensions/shared-modules/base-mod/index.js", "export default 1\n")
        self.write("extensions/shared-modules/mid-mod/index.js",
                   "import a from 'extensions/shared-modules/base-mod'\n")
        self.write("pages/home/index.js", "import m from 'extensions/shared-modules/mid-mod'\n")
        self.write("widgets/clock/index.js", "import m from 'extensions/shared-modules/base-mod'\n")
        rev = self.commit()
        output = self.result([self.module("base-mod"), self.module("mid-mod"),
                              self.page(), self.widget()],
                             ["extensions/shared-modules/base-mod/index.js"], rev)
        self.assertEqual(sorted(item["artifact"]["name"] for item in output["runtime_referrers"]),
                         ["clock", "home", "mid-mod"])
        self.assertEqual(output["summary"]["depth"], 2)

    def test_importer_in_source_dir_is_compile_time_information(self):
        self.write("extensions/shared-modules/use-alert-info/index.js", "export default 1\n")
        self.write("src/helper.js", "import a from 'extensions/shared-modules/use-alert-info'\n")
        rev = self.commit()
        output = self.result([self.module(), self.page()],
                             ["extensions/shared-modules/use-alert-info/index.js"], rev)
        self.assertEqual(output["compile_time_paths"][0]["file"], "src/helper.js")
        self.assertEqual(output["runtime_referrers"], [])
        self.assertEqual(output["unresolved"], [])
        self.assertFalse(output["summary"]["manual_review_required"])
        self.assertIn("compile_time_paths", output["summary"]["message"])

    def test_referrer_owned_by_two_artifacts_still_blocks(self):
        self.write("extensions/shared-modules/use-alert-info/index.js", "export default 1\n")
        self.write("pages/a.b/index.js", "export default 1\n")
        self.write("pages/a/b/index.js", "export default 1\n")
        self.write("pages/a.b/index.js", "import a from 'extensions/shared-modules/use-alert-info'\n")
        self.write("pages/a/b/index.js", "import a from 'extensions/shared-modules/use-alert-info'\n")
        rev = self.commit()
        items = [self.module(), self.page("a.b")]
        output = self.result(items, ["extensions/shared-modules/use-alert-info/index.js"], rev,
                             code=3)
        self.assertTrue(output["unresolved"])
        self.assertTrue(output["summary"]["manual_review_required"])

    def test_module_directory_without_single_artifact_owner_blocks(self):
        rev = self.commit()
        output = self.result([self.page()],
                             ["extensions/shared-modules/use-alert-info/index.js"], rev, code=3)
        self.assertEqual(output["unresolved"][0]["module"], "use-alert-info")
        self.assertTrue(output["unresolved"][0]["reason"])

    def test_module_self_reference_is_not_an_importer(self):
        self.write("extensions/shared-modules/use-alert-info/index.js",
                   "import a from 'extensions/shared-modules/use-alert-info/helper'\n")
        self.write("extensions/shared-modules/use-alert-info/helper.js", "export default 1\n")
        rev = self.commit()
        output = self.result([self.module()],
                             ["extensions/shared-modules/use-alert-info/index.js"], rev)
        self.assertEqual(output["modules"][0]["importers"], [])

    def test_comment_and_non_code_matches_are_filtered(self):
        self.write("extensions/shared-modules/use-alert-info/index.js", "export default 1\n")
        self.write("docs/guide.md", "see extensions/shared-modules/use-alert-info for details\n")
        self.write("pages/home/notes.txt", "extensions/shared-modules/use-alert-info\n")
        rev = self.commit()
        output = self.result([self.module(), self.page()],
                             ["extensions/shared-modules/use-alert-info/index.js"], rev)
        self.assertEqual(output["modules"][0]["importers"], [])

    def test_non_module_changes_do_not_scan(self):
        self.write("extensions/shared-modules/use-alert-info/index.js", "export default 1\n")
        self.write("pages/home/index.js", "import a from 'extensions/shared-modules/use-alert-info'\n")
        rev = self.commit()
        output = self.result([self.module(), self.page()], ["pages/home/index.js"], rev)
        self.assertEqual(output["summary"]["module_count"], 0)
        self.assertEqual(output["runtime_referrers"], [])

    def test_referrers_are_not_build_candidates_by_default(self):
        self.write("extensions/shared-modules/use-alert-info/index.js", "export default 1\n")
        self.write("pages/home/index.js", "import a from 'extensions/shared-modules/use-alert-info'\n")
        rev = self.commit()
        output = self.result([self.module(), self.page()],
                             ["extensions/shared-modules/use-alert-info/index.js"], rev)
        self.assertFalse(output["summary"]["manual_review_required"])
        self.assertEqual(output["summary"]["runtime_referrer_count"], 1)
        self.assertIn("no host rebuild", output["summary"]["message"])
        self.assertEqual([item["artifact"]["name"] for item in output["runtime_referrers"]],
                         ["home"])

    def test_deleted_module_still_resolves_referrers_from_revision(self):
        self.write("extensions/shared-modules/use-alert-info/index.js", "export default 1\n")
        self.write("pages/home/index.js", "import a from 'extensions/shared-modules/use-alert-info'\n")
        rev = self.commit()
        shutil.rmtree(self.repo / "extensions/shared-modules/use-alert-info")
        self.commit()
        output = self.result([self.module(), self.page()],
                             ["extensions/shared-modules/use-alert-info/index.js"], rev)
        self.assertEqual([item["artifact"]["name"] for item in output["runtime_referrers"]], ["home"])

    def test_missing_revision_and_bad_repo_are_input_errors(self):
        self.write("extensions/shared-modules/use-alert-info/index.js", "export default 1\n")
        rev = self.commit()
        self.assertEqual(self.invoke([self.module()], [], rev="no-such-rev").returncode, 2)
        self.assertEqual(self.invoke([self.module()], [], rev="--help").returncode, 2)
        self.assertEqual(self.invoke([self.module()], [], rev=rev,
                                     repo=self.base / "missing").returncode, 2)

    def test_empty_change_list_is_valid(self):
        rev = self.commit()
        output = self.result([self.module(), self.page()], [], rev)
        self.assertEqual(output["summary"]["module_count"], 0)
        self.assertFalse(output["summary"]["manual_review_required"])


if __name__ == "__main__":
    unittest.main()
