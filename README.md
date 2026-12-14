# git-undo

![tests](https://github.com/coldstartkits/git-undo/actions/workflows/tests.yml/badge.svg)

You just committed something you should not have. The right way to undo it depends on whether you have pushed, and on what else is sitting in your working tree.

For anyone who has just made a commit they regret and wants the one command that fits *this* repository, not the first answer from a search. `git reset --hard` is the answer people reach for, and it is the wrong one as soon as the commit is on a remote, or as soon as there is other work in the tree.

```
python3 git_undo.py
```

```
git-undo: /home/you/project (main)

HEAD is c1fefe50  Add the database password to config
  1 file changed
  not pushed: no remote branch contains it

Do this:  git reset --soft HEAD~1
  nothing has been pushed and the working tree is clean
  keeps: the commit's changes, staged, so you can edit and commit again

  If you want the changes gone entirely, git reset --hard HEAD~1, which is
  only safe because nothing else is in the working tree.
```

The same commit, once it has been pushed:

```
HEAD is c1fefe50  Add the database password to config
  1 file changed
  already pushed: origin/main contains it

Do this:  git revert HEAD
  the commit is already on a remote, so other clones may have it
  keeps: history: the commit stays, and a new commit undoes it

Not this:  git reset, unless this branch is yours alone
```

Exit codes: `0` advice printed, `2` not a repository or git is missing. `--json` for machines.

Run `./demo.sh` to see both cases side by side; it builds the repositories in a temp directory.

Two limits, on the first screen: it only looks at the last commit, because undoing anything older is a rebase and a different, riskier operation; and it prints commands rather than running them, so nothing in your repository changes until you type one.

## What it checks before it answers

- **Is the commit on a remote?** If any remote-tracking branch contains it, other clones may have it and rewriting is a shared-history decision.
- **Is there other work in the tree?** A modified file that has not been committed would go with a `--hard` reset, so it stops recommending one.
- **Is it a merge?** Reverting a merge needs `-m 1`, and resetting one is only safe before it is pushed.
- **Is it the only commit?** There is nothing to reset back to, so the recipe is `git update-ref -d HEAD`, which leaves your files staged.
- **Is a merge, rebase, cherry-pick or revert already in progress?** Then the commit is not the problem; the unfinished operation is, and it says so instead of guessing.

## Why it does not just say "reset --hard"

Because that is the command that turns a small mistake into a lost afternoon. After a push it rewrites history other people may have; with uncommitted work in the tree it deletes that too. Both cases have a better answer, and which one applies is a fact about your repository that the tool can read and you should not have to remember.

## What it does not do

- **Only the last commit.** For anything older it would have to rewrite a range of history, which is a rebase with its own decisions, and this tool will not pretend that is one command.
- **It changes nothing.** No refs move, nothing is reset. Every line it prints is a command you run yourself.
- **"Pushed" is judged from your remote-tracking refs**, which can be stale. If you have not fetched in a while, `git fetch` first and run it again.
- **It cannot know whether a colleague pulled.** That is why it never recommends `--force-with-lease` as the answer, only mentions it as the alternative if the branch is yours alone.
- **It ignores submodules, LFS and signed commits.** A commit with a submodule bump is reported as a file like any other.

## Free, and no product behind it

This is the whole tool, not a sample of one. There is nothing to buy, no account and no email. It is the check we run before undoing a commit, published under the MIT licence because "which reset was it again?" is a question that costs people real work.

## Tests

```
python3 -m unittest discover -s tests
```

23 tests. They build real repositories in a temp directory and check each branch of the decision: unpushed and clean, unpushed with uncommitted work, pushed, the only commit, a merge before and after a push, an unfinished merge, a detached HEAD, a repository with no commits, and that the file counts are right for a first commit and for a merge.

Six of them go further and take the command the tool recommends, run it in the throwaway repository, and check the repository ends up where the tool promised: the change staged, the uncommitted work still there, the merge reverted, the only commit removed with its files still staged. A tool that tells you to run something has to be right about the effect, so the tests run the advice rather than checking the string.

Requires Python 3.8 or newer and `git`. No dependencies, no build step.

## Licence

MIT, see `LICENSE`.
