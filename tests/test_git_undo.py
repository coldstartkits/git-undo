import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import git_undo  # noqa: E402

ENV = dict(os.environ)
ENV.update({
    "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_EDITOR": "true", "GIT_SEQUENCE_EDITOR": "true",
})


class RepoCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        self.git("init", "-b", "main")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, *args, check=True):
        done = subprocess.run(["git", "-C", self.repo] + list(args), env=ENV,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if check:
            self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def write(self, name, text):
        with open(os.path.join(self.repo, name), "w", encoding="utf-8") as handle:
            handle.write(text)

    def commit(self, name, text, message):
        self.write(name, text)
        self.git("add", name)
        self.git("commit", "-m", message)

    def mark_pushed(self):
        """A remote-tracking ref that contains HEAD, without configuring a remote."""
        sha = self.git("rev-parse", "HEAD").strip()
        self.git("update-ref", "refs/remotes/origin/main", sha)

    def run_tool(self, *args):
        out, err = io.StringIO(), io.StringIO()
        cwd = os.getcwd()
        os.chdir(self.repo)
        try:
            with redirect_stdout(out), redirect_stderr(err):
                code = git_undo.main(["git_undo.py"] + list(args))
        finally:
            os.chdir(cwd)
        return code, out.getvalue(), err.getvalue()


class Advice(RepoCase):
    def test_unpushed_clean_tree_keeps_the_changes_staged(self):
        self.commit("f", "a\n", "base")
        self.commit("f", "b\n", "the commit I regret")
        current = git_undo.state(self.repo)
        plan = git_undo.advice(current)
        self.assertFalse(current["pushed"])
        self.assertEqual(current["dirty_files"], 0)
        self.assertEqual(plan["safe"], "git reset --soft HEAD~1")
        self.assertIsNone(plan["avoid"])

    def test_uncommitted_work_makes_hard_reset_the_thing_to_avoid(self):
        self.commit("f", "a\n", "base")
        self.commit("f", "b\n", "bad")
        self.write("f", "uncommitted change\n")
        current = git_undo.state(self.repo)
        plan = git_undo.advice(current)
        self.assertEqual(current["dirty_files"], 1)
        self.assertEqual(plan["safe"], "git reset --soft HEAD~1")
        self.assertIn("--hard", plan["avoid"])
        self.assertIn("uncommitted", plan["note"])

    def test_pushed_commit_is_undone_with_revert(self):
        self.commit("f", "a\n", "base")
        self.commit("f", "b\n", "bad pushed commit")
        self.mark_pushed()
        current = git_undo.state(self.repo)
        plan = git_undo.advice(current)
        self.assertTrue(current["pushed"])
        self.assertEqual(plan["safe"], "git revert HEAD")
        self.assertIn("force-with-lease", plan["note"])

    def test_the_only_commit_is_removed_with_update_ref(self):
        self.commit("f", "a\n", "the first commit")
        current = git_undo.state(self.repo)
        plan = git_undo.advice(current)
        self.assertTrue(current["commit"]["is_root"])
        self.assertEqual(plan["safe"], "git update-ref -d HEAD")

    def test_a_merge_is_reverted_with_the_first_parent(self):
        self.commit("f", "a\n", "base")
        self.git("checkout", "-b", "side")
        self.commit("g", "s\n", "side work")
        self.git("checkout", "main")
        self.commit("h", "m\n", "main work")
        self.git("merge", "--no-ff", "side", "-m", "merge side")
        self.mark_pushed()
        current = git_undo.state(self.repo)
        plan = git_undo.advice(current)
        self.assertTrue(current["commit"]["is_merge"])
        self.assertEqual(plan["safe"], "git revert -m 1 HEAD")

    def test_an_unpushed_merge_can_simply_be_reset(self):
        self.commit("f", "a\n", "base")
        self.git("checkout", "-b", "side")
        self.commit("g", "s\n", "side work")
        self.git("checkout", "main")
        self.commit("h", "m\n", "main work")
        self.git("merge", "--no-ff", "side", "-m", "merge side")
        plan = git_undo.advice(git_undo.state(self.repo))
        self.assertEqual(plan["safe"], "git reset --soft HEAD~1")

    def test_an_unfinished_merge_is_aborted_before_anything_else(self):
        self.commit("f", "1\n", "base")
        self.git("checkout", "-b", "other")
        self.commit("f", "2\n", "other")
        self.git("checkout", "main")
        self.commit("f", "3\n", "main")
        self.git("merge", "other", check=False)
        current = git_undo.state(self.repo)
        plan = git_undo.advice(current)
        self.assertEqual(current["in_progress"]["command"], "git merge --abort")
        self.assertEqual(plan["safe"], "git merge --abort")

    def test_detached_head_is_reported(self):
        self.commit("f", "a\n", "one")
        self.commit("f", "b\n", "two")
        self.git("checkout", "--detach", "HEAD")
        current = git_undo.state(self.repo)
        self.assertTrue(current["detached"])
        self.assertIn("detached", git_undo.render(current, git_undo.advice(current)))

    def test_no_commits_says_there_is_nothing_to_undo(self):
        current = git_undo.state(self.repo)
        plan = git_undo.advice(current)
        self.assertIsNone(current["commit"])
        self.assertIsNone(plan["safe"])
        self.assertIn("no commits", plan["note"])


class FileCounts(RepoCase):
    def test_the_first_commit_reports_its_files(self):
        self.commit("f", "a\n", "the first commit")
        current = git_undo.state(self.repo)
        self.assertEqual(current["commit"]["files"], ["f"])

    def test_a_merge_reports_the_files_it_brought_in(self):
        self.commit("f", "a\n", "base")
        self.git("checkout", "-b", "side")
        self.commit("g", "s\n", "side work")
        self.git("checkout", "main")
        self.commit("h", "m\n", "main work")
        self.git("merge", "--no-ff", "side", "-m", "merge side")
        current = git_undo.state(self.repo)
        self.assertEqual(current["commit"]["files"], ["g"])


class TheAdviceIsTrue(RepoCase):
    """Run the command git-undo recommends, and check it does what the tool says.

    This is the claim that matters: a tool that tells you to run something has
    to be right about the effect. Each test asks for the advice, runs it, and
    checks the repository ended up where the tool promised.
    """

    def advise_and_run(self):
        current = git_undo.state(self.repo)
        plan = git_undo.advice(current)
        self.assertTrue(plan["safe"], "the tool offered no command")
        done = subprocess.run(shlex.split(plan["safe"]), cwd=self.repo, env=ENV,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return plan

    def test_reset_soft_keeps_the_change_staged(self):
        self.commit("f", "one\n", "base")
        self.commit("f", "two\n", "the commit I regret")
        plan = self.advise_and_run()
        self.assertEqual(plan["safe"], "git reset --soft HEAD~1")
        self.assertEqual(self.git("rev-list", "--count", "HEAD").strip(), "1")
        self.assertEqual(self.git("diff", "--cached", "--name-only").strip(), "f")
        with open(os.path.join(self.repo, "f"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "two\n")

    def test_reset_soft_leaves_uncommitted_work_alone(self):
        self.commit("f", "one\n", "base")
        self.commit("f", "two\n", "bad")
        self.write("g", "new file\n")
        self.git("add", "g")
        self.git("commit", "-m", "second bad")
        self.write("f", "work in progress\n")
        plan = self.advise_and_run()
        self.assertEqual(plan["safe"], "git reset --soft HEAD~1")
        with open(os.path.join(self.repo, "f"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "work in progress\n")
        self.assertIn("g", self.git("diff", "--cached", "--name-only"))

    def test_revert_undoes_a_pushed_commit_and_keeps_history(self):
        self.commit("f", "one\n", "base")
        self.commit("f", "two\n", "bad pushed commit")
        self.mark_pushed()
        plan = self.advise_and_run()
        self.assertEqual(plan["safe"], "git revert HEAD")
        self.assertEqual(self.git("rev-list", "--count", "HEAD").strip(), "3")
        with open(os.path.join(self.repo, "f"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "one\n")

    def test_revert_of_a_pushed_merge_drops_what_the_merge_brought(self):
        self.commit("f", "base\n", "base")
        self.git("checkout", "-b", "side")
        self.commit("s", "side\n", "side work")
        self.git("checkout", "main")
        self.commit("m", "main\n", "main work")
        self.git("merge", "--no-ff", "side", "-m", "merge side")
        self.mark_pushed()
        plan = self.advise_and_run()
        self.assertEqual(plan["safe"], "git revert -m 1 HEAD")
        self.assertFalse(os.path.exists(os.path.join(self.repo, "s")))
        self.assertTrue(os.path.exists(os.path.join(self.repo, "m")))

    def test_update_ref_keeps_the_files_staged(self):
        self.commit("f", "one\n", "the only commit")
        plan = self.advise_and_run()
        self.assertEqual(plan["safe"], "git update-ref -d HEAD")
        self.assertNotEqual(subprocess.run(["git", "-C", self.repo, "rev-parse", "--verify", "HEAD"],
                                           env=ENV, stdout=subprocess.PIPE,
                                           stderr=subprocess.PIPE).returncode, 0)
        self.assertIn("f", self.git("diff", "--cached", "--name-only"))
        with open(os.path.join(self.repo, "f"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "one\n")

    def test_merge_abort_returns_to_a_clean_tree(self):
        self.commit("f", "1\n", "base")
        self.git("checkout", "-b", "other")
        self.commit("f", "2\n", "other")
        self.git("checkout", "main")
        self.commit("f", "3\n", "main")
        self.git("merge", "other", check=False)
        plan = self.advise_and_run()
        self.assertEqual(plan["safe"], "git merge --abort")
        self.assertEqual(self.git("status", "--porcelain"), "")
        with open(os.path.join(self.repo, "f"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "3\n")


class Command(RepoCase):
    def test_json_has_state_and_advice(self):
        self.commit("f", "a\n", "base")
        self.commit("f", "b\n", "bad")
        code, out, _ = self.run_tool("--json")
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertIn("state", payload)
        self.assertIn("advice", payload)
        self.assertEqual(payload["advice"]["safe"], "git reset --soft HEAD~1")
        self.assertEqual(payload["state"]["commit"]["subject"], "bad")

    def test_plain_output_names_the_command(self):
        self.commit("f", "a\n", "base")
        self.commit("f", "b\n", "bad")
        code, out, _ = self.run_tool()
        self.assertEqual(code, 0)
        self.assertIn("git reset --soft HEAD~1", out)

    def test_not_a_repository_exits_two(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = git_undo.main(["git_undo.py", self.tmp])
        self.assertEqual(code, 2)
        self.assertIn("not a git repository", err.getvalue())

    def test_unknown_option_exits_two(self):
        code, _, err = self.run_tool("--force-it")
        self.assertEqual(code, 2)
        self.assertIn("unknown option", err)

    def test_help_exits_zero(self):
        code, out, _ = self.run_tool("--help")
        self.assertEqual(code, 0)
        self.assertIn("git-undo", out)


def count_tests(suite):
    total = 0
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            total += count_tests(item)
        else:
            total += 1
    return total


class TheReadmeCount(unittest.TestCase):
    """The number of tests in the README has to be the number this suite runs.

    It is the first number a stranger reads on the tests line. Writing it down
    and never checking it is how a page ends up claiming a count the suite has
    left behind; adding a test now fails until the README says the new number.
    """

    def test_the_readme_states_the_number_of_tests_this_suite_runs(self):
        here = os.path.dirname(os.path.abspath(__file__))
        readme = open(os.path.join(here, "..", "README.md"), encoding="utf-8").read()
        claimed = int(re.search(r"(\d+) tests\.", readme).group(1))
        self.assertEqual(count_tests(unittest.defaultTestLoader.discover(here)), claimed)


class TheDependencies(unittest.TestCase):
    """The README says "No dependencies". This checks the sentence.

    A third-party import would only show up when someone ran the tool on a
    machine without that package, which is the worst possible time to find out.
    """

    def test_it_is_one_file(self):
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
        modules = sorted(name for name in os.listdir(root) if name.endswith(".py"))
        self.assertEqual(modules, ["git_undo.py"])

    def test_it_imports_only_the_standard_library(self):
        import ast
        import sys
        if not hasattr(sys, "stdlib_module_names"):
            self.skipTest("sys.stdlib_module_names arrived in Python 3.10")
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
        tree = ast.parse(open(os.path.join(root, "git_undo.py"), encoding="utf-8").read())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module.split(".")[0])
        outside = sorted(name for name in names if name not in sys.stdlib_module_names)
        self.assertEqual(outside, [])


if __name__ == "__main__":
    unittest.main()
