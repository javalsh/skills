import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path


SKILL_DIR = Path(__file__).resolve().parents[1]


class DeployDiffWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="fe-deploy-git-test-")
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.env = os.environ.copy()
        self.env.update(
            GIT_AUTHOR_NAME="Deploy Test",
            GIT_AUTHOR_EMAIL="test@example.invalid",
            GIT_COMMITTER_NAME="Deploy Test",
            GIT_COMMITTER_EMAIL="test@example.invalid",
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
        )
        self.git("init", "-q")
        self.base_files = {"base.txt": "base"}
        self.feature = "extensions/shared-modules/header/index.js"
        self.other = "pages/unrelated/index.js"
        self.base = self.commit(self.base_files, [], "base")
        self.work = self.commit(
            dict(self.base_files, **{self.feature: "feature"}), [self.base], "feature"
        )
        self.target_before = self.commit(
            dict(self.base_files, **{self.other: "other"}), [self.base], "other change"
        )
        self.merged_files = dict(
            self.base_files, **{self.feature: "feature", self.other: "other"}
        )

    def git(self, *args, input=None):
        return subprocess.check_output(
            ["git", "-C", str(self.repo), *args],
            input=input,
            env=self.env,
        ).decode().strip()

    def commit(self, files, parents, message):
        self.git("read-tree", "--empty")
        for path, content in files.items():
            blob = self.git("hash-object", "-w", "--stdin", input=content.encode())
            self.git("update-index", "--add", "--cacheinfo", "100644", blob, path)
        args = ["commit-tree", self.git("write-tree")]
        for parent in parents:
            args.extend(["-p", parent])
        return self.git(*args, "-m", message)

    def run_documented_diff(self, document, marker, **variables):
        text = (SKILL_DIR / document).read_text(encoding="utf-8")
        blocks = re.findall(r"```bash\n(.*?)\n\s*```", text, re.DOTALL)
        commands = [block for block in blocks if marker in block]
        self.assertEqual(len(commands), 1)
        output = self.repo / "changed.bin"
        env = dict(self.env, repo=str(self.repo), changed_file=str(output), **variables)
        subprocess.run(["bash", "-eu", "-c", commands[0]], env=env, check=True)
        raw = output.read_bytes()
        self.assertTrue(not raw or raw.endswith(b"\0"))
        return {path.decode() for path in raw.split(b"\0") if path}

    def branch_diff(self, target, base=None):
        return self.run_documented_diff(
            "SKILL.md", '"$base_sha" "$target_sha"',
            base_sha=base or self.base, target_sha=target,
        )

    def test_normal_merge_retains_feature_and_concurrent_target_change(self):
        merged = self.commit(self.merged_files, [self.target_before, self.work], "merge")
        self.assertEqual(self.git("merge-base", self.work, merged), self.work)
        self.assertEqual(self.branch_diff(merged), {self.feature, self.other})

    def test_fast_forward_uses_historical_base(self):
        self.assertEqual(self.git("merge-base", self.work, self.work), self.work)
        self.assertEqual(self.branch_diff(self.work), {self.feature})

    def test_squash_does_not_require_source_head_ancestry(self):
        squash = self.commit(self.merged_files, [self.target_before], "squash")
        source_check = subprocess.run(
            ["git", "-C", str(self.repo), "merge-base", "--is-ancestor", self.work, squash],
            env=self.env,
        )
        self.assertEqual(source_check.returncode, 1)
        self.git("merge-base", "--is-ancestor", squash, squash)
        self.assertEqual(self.branch_diff(squash), {self.feature, self.other})

    def test_rebased_result_can_be_verified_without_original_head(self):
        rebased = self.commit(self.merged_files, [self.target_before], "rebased feature")
        target = self.commit(self.merged_files, [rebased], "later commit")
        self.git("merge-base", "--is-ancestor", rebased, target)
        self.assertEqual(self.branch_diff(target), {self.feature, self.other})

    def test_mr_fallback_excludes_other_target_changes(self):
        self.commit(self.merged_files, [self.target_before, self.work], "merged MR")
        files = self.run_documented_diff(
            "references/ada-publish-flow.md", '"$mr_base_sha" "$mr_head_sha"',
            mr_base_sha=self.base, mr_head_sha=self.work,
        )
        self.assertEqual(files, {self.feature})

    def test_rename_retains_both_paths_and_filename_characters(self):
        old = "pages/旧页面/a b\nc.vue"
        new = "widgets/新组件/a b\nc.vue"
        before = self.commit({old: "same content"}, [self.base], "before")
        after = self.commit({new: "same content"}, [before], "rename")
        self.assertEqual(self.branch_diff(after, base=before), {old, new})

    def test_empty_diff_is_empty(self):
        self.assertEqual(self.branch_diff(self.base), set())


if __name__ == "__main__":
    unittest.main()
