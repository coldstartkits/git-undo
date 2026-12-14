# Changelog

## v1.0.1 - 2026-12-13

No change to the tool. This release is about proving the thing it prints.

Added:

- Six tests that take the command `git-undo` recommends, run it in a throwaway repository, and check the repository ends up where the tool promised: `reset --soft` leaving the change staged with uncommitted work untouched, `revert` undoing a pushed commit while keeping history, `revert -m 1` dropping what a merge brought in, `update-ref -d HEAD` removing the only commit with its files still staged, and `merge --abort` returning to a clean tree.

  The advice is the product here, so a test that only compares the string would pass while the advice quietly stopped being true. Checked that the new tests have teeth by breaking the recommendation for a pushed commit: two of them fail.

- 22 tests, up from 16.

## v1.0.0

First tagged release.

## v1.0.2 - 2026-12-14

The number of tests on the tests line is now checked.

Added:

- A test that reads the count out of README.md and compares it with the number of tests the suite actually runs. Writing the number down and never checking it is how a page ends up claiming a count the suite has left behind; adding a test now fails until the README says the new number. Teeth checked by adding a throwaway test and watching it fail.

- 23 tests, up from 22.

## v1.0.3 - 2026-12-14

"No dependencies" is now checked rather than stated.

Added:

- Two tests: the repository holds exactly one Python file, and every import in it is in the standard library. A third-party import would only have shown up when someone ran the tool on a machine without that package. The import check skips itself on Python before 3.10, where `sys.stdlib_module_names` does not exist, and CI runs 3.12 as well.

- 25 tests, up from 23.
