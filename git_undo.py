#!/usr/bin/env python3
"""git-undo: the safest way to undo the commit you just made.

Reads the state of the repository, not just the commit: whether it has been
pushed, whether the working tree has other work in it, whether it is a merge,
whether it is the only commit. Then prints the one recipe that fits, and what
it costs. Read-only, standard library only.

    python3 git_undo.py             # the repo you are standing in
    python3 git_undo.py path/to/repo
    python3 git_undo.py --json

Exit codes: 0 advice printed, 2 not a repository or git is missing.
"""

import json
import os
import subprocess
import sys

OK, ERROR = 0, 2

IN_PROGRESS = {
    "MERGE_HEAD": ("a merge", "git merge --abort"),
    "rebase-merge": ("a rebase", "git rebase --abort"),
    "rebase-apply": ("a rebase", "git rebase --abort"),
    "CHERRY_PICK_HEAD": ("a cherry-pick", "git cherry-pick --abort"),
    "REVERT_HEAD": ("a revert", "git revert --abort"),
}


class GitProblem(Exception):
    """git is missing, or this is not a repository we can read."""


def git(repo, *args):
    try:
        done = subprocess.run(["git", "-C", repo] + list(args),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError:
        raise GitProblem("git is not installed or not on PATH")
    return (done.returncode,
            done.stdout.decode("utf-8", "replace").strip(),
            done.stderr.decode("utf-8", "replace").strip())


def state(path):
    code, _, _ = git(path, "rev-parse", "--git-dir")
    if code != 0:
        raise GitProblem("%s is not a git repository" % path)
    _, root, _ = git(path, "rev-parse", "--show-toplevel")
    root = root or path

    result = {"repo": root, "branch": None, "detached": False, "commit": None,
              "pushed": False, "upstream": None, "ahead": None, "dirty_files": 0,
              "in_progress": None, "error": None}

    code, branch, _ = git(root, "symbolic-ref", "-q", "--short", "HEAD")
    if code == 0:
        result["branch"] = branch
    else:
        result["detached"] = True
        result["branch"] = "(detached)"

    for marker, (label, command) in IN_PROGRESS.items():
        _, git_path, _ = git(root, "rev-parse", "--git-path", marker)
        if git_path and os.path.exists(os.path.join(root, git_path)):
            result["in_progress"] = {"what": label, "command": command}
            break

    code, sha, _ = git(root, "rev-parse", "--verify", "HEAD")
    if code != 0:
        return result

    _, log, _ = git(root, "log", "-1", "--format=%H%x1f%s%x1f%ct%x1f%P%x1f%an")
    parts = log.split("\x1f")
    if len(parts) >= 4:
        parents = parts[3].split()
        # --root so the first commit lists its files, and a merge is compared
        # against its first parent because diff-tree prints nothing for merges.
        if len(parents) > 1:
            _, files, _ = git(root, "diff-tree", "--no-commit-id", "--name-only", "-r",
                              "HEAD^1", "HEAD")
        else:
            _, files, _ = git(root, "diff-tree", "--no-commit-id", "--name-only", "-r",
                              "--root", "HEAD")
        result["commit"] = {
            "sha": parts[0],
            "short": parts[0][:8],
            "subject": parts[1],
            "when": int(parts[2]),
            "author": parts[4] if len(parts) > 4 else "",
            "is_merge": len(parents) > 1,
            "is_root": len(parents) == 0,
            "files": [name for name in files.splitlines() if name],
        }

    _, count, _ = git(root, "rev-list", "--count", "HEAD")
    result["total_commits"] = int(count) if count.isdigit() else 0

    _, dirty, _ = git(root, "status", "--porcelain", "--untracked-files=no")
    result["dirty_files"] = len([line for line in dirty.splitlines() if line.strip()])

    code, upstream, _ = git(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if code == 0 and upstream:
        result["upstream"] = upstream
        code, ahead, _ = git(root, "rev-list", "--count", "%s..HEAD" % upstream)
        result["ahead"] = int(ahead) if ahead.isdigit() else None
        code, _, _ = git(root, "merge-base", "--is-ancestor", "HEAD", upstream)
        result["pushed"] = code == 0
    else:
        _, remote_containing, _ = git(root, "branch", "-r", "--contains", "HEAD")
        result["pushed"] = bool(remote_containing.strip())
        if result["pushed"]:
            result["upstream"] = remote_containing.splitlines()[0].strip().split()[0]
    return result


def advice(current):
    """The recipe that fits this repository, and what it costs."""
    if current["in_progress"]:
        what = current["in_progress"]["what"]
        return {"safe": current["in_progress"]["command"], "why": "you are in the middle of %s" % what,
                "keep": None, "avoid": None,
                "note": "Finish or abort %s before undoing anything; a commit made during one is "
                        "not a commit you can simply undo." % what}

    commit = current["commit"]
    if not commit:
        return {"safe": None, "why": "there is no commit to undo", "keep": None, "avoid": None,
                "note": "HEAD points at a branch with no commits yet."}

    if commit["is_root"]:
        return {"safe": "git update-ref -d HEAD",
                "why": "this is the only commit, so there is nothing to reset back to",
                "keep": "the files stay staged, exactly as they were before the commit",
                "avoid": None,
                "note": "git update-ref -d HEAD removes the branch ref and leaves the index alone. "
                        "Your files are not touched."}

    if commit["is_merge"]:
        if current["pushed"]:
            return {"safe": "git revert -m 1 HEAD",
                    "why": "it is a merge and it is already pushed, so the history has to stay",
                    "keep": "both parents' history",
                    "avoid": "git reset",
                    "note": "-m 1 reverts against the first parent, which is the branch you merged into."}
        return {"safe": "git reset --soft HEAD~1",
                "why": "it is a merge and nothing has been pushed, so the merge commit can just go",
                "keep": "every change the merge brought in, staged",
                "avoid": None,
                "note": "The merge is undone; the commits it brought in stay on their own branch."}

    if current["pushed"]:
        return {"safe": "git revert HEAD",
                "why": "the commit is already on a remote, so other clones may have it",
                "keep": "history: the commit stays, and a new commit undoes it",
                "avoid": "git reset, unless this branch is yours alone",
                "note": "If nobody has pulled the branch, git reset --soft HEAD~1 followed by "
                        "git push --force-with-lease rewrites it away, but that is a shared-history "
                        "decision, not a clean-up."}

    if current["dirty_files"]:
        return {"safe": "git reset --soft HEAD~1",
                "why": "nothing has been pushed, and you have %d uncommitted file%s in the tree"
                       % (current["dirty_files"], "" if current["dirty_files"] == 1 else "s"),
                "keep": "the commit's changes, staged, plus your uncommitted work untouched",
                "avoid": "git reset --hard HEAD~1",
                "note": "--hard would throw away your %d uncommitted file%s as well as the commit."
                        % (current["dirty_files"], "" if current["dirty_files"] == 1 else "s")}

    return {"safe": "git reset --soft HEAD~1",
            "why": "nothing has been pushed and the working tree is clean",
            "keep": "the commit's changes, staged, so you can edit and commit again",
            "avoid": None,
            "note": "If you want the changes gone entirely, git reset --hard HEAD~1, which is only "
                    "safe because nothing else is in the working tree."}


def render(current, plan):
    out = ["git-undo: %s (%s)" % (current["repo"], current["branch"])]
    commit = current["commit"]
    if commit:
        out.append("")
        out.append("HEAD is %s  %s" % (commit["short"], commit["subject"]))
        files = len(commit["files"])
        out.append("  %d file%s changed%s"
                   % (files, "" if files == 1 else "s",
                      ", a merge commit" if commit["is_merge"] else ""))
        if current["detached"]:
            out.append("  you are on a detached HEAD: this commit is not on any branch")
        if current["pushed"]:
            out.append("  already pushed: %s contains it" % (current["upstream"] or "a remote branch"))
        else:
            out.append("  not pushed: no remote branch contains it")

    out.append("")
    if not plan["safe"]:
        out.append(plan["note"])
        return "\n".join(out)

    out.append("Do this:  %s" % plan["safe"])
    out.append("  %s" % plan["why"])
    if plan["keep"]:
        out.append("  keeps: %s" % plan["keep"])
    if plan["avoid"]:
        out.append("")
        out.append("Not this:  %s" % plan["avoid"])
    if plan["note"]:
        out.append("")
        for line in wrap(plan["note"]):
            out.append("  %s" % line)
    return "\n".join(out)


def wrap(text, width=76):
    words, lines, line = text.split(), [], ""
    for word in words:
        if len(line) + len(word) + 1 > width:
            lines.append(line)
            line = word
        else:
            line = (line + " " + word).strip()
    if line:
        lines.append(line)
    return lines


def main(argv):
    path, as_json = None, False
    args = argv[1:]
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--json":
            as_json = True
            i += 1
        elif arg in ("-h", "--help"):
            print(__doc__.strip())
            return OK
        elif arg.startswith("-"):
            print("unknown option: %s" % arg, file=sys.stderr)
            return ERROR
        else:
            path = arg
            i += 1

    try:
        current = state(path or ".")
    except GitProblem as err:
        print("git-undo: %s" % err, file=sys.stderr)
        return ERROR

    plan = advice(current)
    if as_json:
        print(json.dumps({"state": current, "advice": plan}, indent=2))
    else:
        print(render(current, plan))
    return OK


if __name__ == "__main__":
    sys.exit(main(sys.argv))
