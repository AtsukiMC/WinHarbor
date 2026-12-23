# Releasing WinHarbor

Publish a patch for compatible fixes, a minor version for compatible features and a major version for breaking changes. Document any migration in the release notes. Test release candidates from their branch before publishing a stable tag. Keep previous stable tags and downloads available for comparison and rollback.

## 1. Prepare a release

1. Start a branch named `release/X.Y.Z` from the current `main`. Update `VERSION` in `winharbor/__init__.py`, the changelog and the website downloads. Check the links in both languages.
2. Commit the intended changes. Review the full diff against `main`. The script works from a Git archive, so uncommitted changes and untracked files will be absent.
3. Open a pull request against `main`. The optional `bash tools/release.sh --prepare` runs the local checks, pushes the branch and opens a PR if needed. Review the PR description when the scope changes.
4. Check the **Checks** and **Wine** jobs on the final PR revision. Review all comments and merge when ready. Wait for CI to pass on the resulting `main` commit as well.

CI checks the Japanese and English site in Chrome, including downloads and video controls. It also compiles its own Windows test programs and runs them under Ubuntu Wine. Compatibility claims about a particular product still require testing that product. Use [the test guide](TESTING.md) to choose additional checks for the affected features.

## 2. Build and publish

Use a clean x86_64 Linux checkout on `main` with the package tools in [the build guide](TESTING.md), GNU coreutils, gettext, Node.js and an authenticated GitHub CLI. Install the report-service requirements and lint tools in a virtual environment. Keep the system Python available for PyGObject.

```sh
/usr/bin/python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r issue_service/requirements.txt ruff==0.17.8
gh auth status
git status --short --branch
git rev-parse HEAD
```

Install ShellCheck on the build host and make sure `makepkg` can use fakeroot, bsdtar, zstd and pacman. Use a clean packaging environment. Inspect the Arch package's `.BUILDINFO` for local paths and package metadata before publishing.

To compare local builds, use the release commit's timestamp in both builds. Record compiler, Python, rpm, makepkg and compression tool versions. Changing the toolchain can change the output.

```sh
SOURCE_DATE_EPOCH=$(git show -s --format=%ct HEAD)
export SOURCE_DATE_EPOCH
make deb rpm arch
sha256sum dist/*.deb dist/*.rpm dist/*.pkg.tar.zst dist/*.tar.gz dist/winharbor
```

Prepare a bilingual Markdown file describing features that ship enabled, limitations, installation options and changes since the previous stable release. Verify the account, repository, commit and notes. **The following command publishes the release.**

```sh
bash tools/release.sh --publish /path/to/release-notes.md
```

The script checks the repository identity, write access, published versions, CI result and remote commit. It runs the tests in a fresh directory, builds the packages and checks that a second RPM build is byte-identical. It compares the six draft asset names and GitHub digests with the local files, rechecks `main` and the tag, then publishes. Never replace an existing tag. If a check fails, inspect the draft, tags and logs before retrying.

## 3. Verify delivery

The read-only **Verify release** workflow runs on publication. It downloads the five artifacts and checksum file, verifies their digests and compares the launchers inside all four archives. Re-run it manually for a stable version or run this locally with the packaging tools and GitHub CLI:

```sh
bash tools/verify-release.sh vX.Y.Z
```

These checks detect damaged or inconsistent files. They rely on GitHub as the release source. For immutable releases, also review the release attestation on GitHub. Confirm the official site points to the published assets, then try a fresh install and an upgrade with existing preferences.

## Monitor upstream files

The weekly **Upstream downloads** workflow checks the HTTP status and expected size for each pinned installer or prerequisite. It checks both Wine providers even on machines that use only one. The same test runs before publishing.

```sh
/usr/bin/python3 -I tools/check_downloads.py
```

Pass `--verify` to fetch and check SHA-256 digests as well. This downloads over 1 GB and runs no installers. A failed check requires review of the publisher, version, file size, digest and any applicable signature. Keep the existing pins until a replacement has been verified.
