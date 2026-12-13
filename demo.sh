#!/bin/sh
# Two repositories with the same bad commit: one local, one already pushed.
# The advice differs, which is the point. Nothing outside a temp directory is
# touched.
set -u

here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

export GIT_AUTHOR_NAME=Demo GIT_AUTHOR_EMAIL=demo@example.com
export GIT_COMMITTER_NAME=Demo GIT_COMMITTER_EMAIL=demo@example.com

git init -q -b main "$work/local"
cd "$work/local" || exit 1
printf 'DB_HOST=localhost\n' > config.txt
git add config.txt
git commit -qm "Add config"
printf 'DB_HOST=localhost\nDB_PASSWORD=hunter2\n' > config.txt
git add config.txt
git commit -qm "Add the database password to config"

echo "1. A commit you regret, not pushed yet:"
echo
python3 "$here/git_undo.py"
echo
echo "----------------------------------------------------------------------"
echo
git init -q --bare "$work/remote.git"
git push -q "$work/remote.git" main
git update-ref refs/remotes/origin/main "$(git rev-parse HEAD)"

echo "2. The same commit, after someone pushed it:"
echo
python3 "$here/git_undo.py"
echo
echo "Nothing above was run. git-undo reads the repository and prints the"
echo "command; running it is your decision."
exit 0
