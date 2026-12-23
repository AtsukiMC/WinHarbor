#!/bin/bash
# A local hook may prepare a PR. Only a separate request on main can publish it.
set -euo pipefail
repo=AtsukiMC/WinHarbor
repo_id=1505427500
source_epoch=$(git show -s --format=%ct HEAD)
export SOURCE_DATE_EPOCH="$source_epoch"
branch=$(git branch --show-current)
commit=$(git rev-parse HEAD)
version=$(git show HEAD:winharbor/__init__.py | sed -n 's/^VERSION = "\([0-9.]*\)"$/\1/p')
tag=v$version
mode=${1:---prepare}
case "$mode" in
    --hook)
        [[ "$branch" == "release/$version" ]] || exit 0
        git diff --quiet HEAD^ HEAD -- winharbor/__init__.py && exit 0
        ;;
    --prepare) test "$branch" = "release/$version" ;;
    --publish)
        test "$branch" = main
        if [[ $# != 2 || ! -s $2 ]]; then
            echo 'Pass a release notes file.' >&2
            exit 1
        fi
        ;;
    *) echo "Usage: $0 [--prepare | --publish NOTES.md]" >&2; exit 2 ;;
esac
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
verify_main() {
    test "$(gh api "repos/$repo/commits/main" --jq .sha)" = "$commit"
    local status
    status=$(gh api "repos/$repo/actions/workflows/ci.yml/runs?branch=main&event=push&head_sha=$commit" \
        --jq '.workflow_runs[0].conclusion')
    if [[ "$status" != success ]]; then
        echo "A successful CI run on main is required for $commit." >&2
        exit 1
    fi
}

verify_remote() {
    local remote repository
    remote=$(git remote get-url --push --all origin)
    case "$remote" in
        "https://github.com/$repo.git"|"git@github.com:$repo.git") ;;
        *) echo "Expected origin to point to $repo." >&2; exit 1 ;;
    esac
    # Check the immutable repository ID and the caller's current permissions.
    # Keep credentials in gh. Individual collaborators may change over time.
    repository=$(gh api "repos/$repo" --jq '[.id,.full_name,.visibility,.default_branch,.permissions.push]|@tsv')
    test "$repository" = "$(printf '%s\t%s\tpublic\tmain\ttrue' "$repo_id" "$repo")"
    gh api user --jq '.login'
    if [[ $mode == --publish ]]; then
        verify_main
    fi
    latest=$(gh api "repos/$repo/releases/latest" --jq .tag_name)
    dpkg --compare-versions "$version" gt "${latest#v}"
    # A failed request must not be mistaken for an unused tag.
    refs=$(git ls-remote "https://github.com/$repo.git" "refs/tags/$tag")
    test -z "$refs"
    existing=$(gh api --paginate "repos/$repo/releases?per_page=100" --jq ".[] | select(.tag_name == \"$tag\") | .id")
    test -z "$existing"
}
verify_remote
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
notes="$work/notes.txt"
if [[ $mode == --publish ]]; then
    cp -- "$2" "$notes"
else
    git log -1 --format=%B "$commit" > "$notes"
fi
git archive "$commit" | tar -x -C "$work"
(
    cd "$work"
    timeout 15m make check
    ruff check --isolated --no-cache issue_service
    timeout 2m python3 -m unittest discover -s issue_service -t . -v
    for script in website/*.js; do node --check "$script"; done
    timeout 10m /usr/bin/python3 -I tools/check_downloads.py
    timeout 2m sh tools/isolated.sh tests/inbox_ui.py
    timeout 3m make test-report-ui test-presentation deb rpm arch
    timeout 2m sh tools/isolated.sh tests/update_ui.py
    # A second independent staging directory must yield the same RPM metadata.
    rpm="winharbor-$version-1.x86_64.rpm"
    cp "dist/$rpm" "$work/first.rpm"
    timeout 2m /usr/bin/python3 -I tools/native.py rpm
    cd dist
    cmp "$work/first.rpm" "$rpm"
    sha256sum -c SHA256SUMS
    test "$(./winharbor --version)" = "WinHarbor $version"
    deb="winharbor_${version}_amd64.deb"
    test "$(dpkg-deb -f "$deb" Version)" = "$version"
    dpkg-deb --fsys-tarfile "$deb" | tar -xO ./usr/bin/winharbor | cmp - winharbor
    cmp winharbor "WinHarbor-$version-linux-x86_64"
    rpm -K "$rpm"
    test "$(rpm -qp --qf '%{VERSION}' "$rpm")" = "$version"
    arch="winharbor-$version-1-x86_64.pkg.tar.zst"
    tar --zstd -xOf "$arch" .PKGINFO | grep -Fx "pkgver = $version-1"
    tar -xOf "WinHarbor-$version-linux-x86_64.tar.gz" "WinHarbor-$version/dist/winharbor" | cmp - winharbor
    sha256sum "$deb" "$rpm" "$arch" "WinHarbor-$version-linux-x86_64"{,.tar.gz} > "SHA256SUMS-$version"
)
test "$(git rev-parse HEAD)" = "$commit"
test "$(git branch --show-current)" = "$branch"
verify_remote
if [[ $mode != --publish ]]; then
    git push -u origin "$commit:refs/heads/$branch"
    test "$(gh api "repos/$repo/commits/$branch" --jq .sha)" = "$commit"
    if [[ -z $(gh pr list -R "$repo" --base main --head "$branch" --json number --jq '.[].number') ]]; then
        gh pr create -R "$repo" --base main --head "$branch" --title "WinHarbor $version" --body-file "$notes"
    fi
    exit 0
fi
cd "$work/dist"
assets=("winharbor_${version}_amd64.deb" "winharbor-$version-1.x86_64.rpm" "winharbor-$version-1-x86_64.pkg.tar.zst" "WinHarbor-$version-linux-x86_64"{,.tar.gz} "SHA256SUMS-$version")
gh release create "$tag" -R "$repo" --target "$commit" --draft --title "WinHarbor $version" \
    --notes-file "$notes" "${assets[@]}"
release_url=$(gh api "repos/$repo/releases" --jq ".[] | select(.tag_name == \"$tag\" and .draft) | .url")
test -n "$release_url"
test "$(gh api "$release_url" --jq .target_commitish)" = "$commit"
gh api "$release_url" --jq '.assets[]|[.name,.state,.digest]|@tsv' | sort > "$work/remote"
for asset in "${assets[@]}"; do
    printf '%s\tuploaded\tsha256:%s\n' "$asset" "$(sha256sum "$asset" | cut -d ' ' -f1)"
done | sort | diff - "$work/remote"
verify_main
refs=$(git ls-remote "https://github.com/$repo.git" "refs/tags/$tag")
test -z "$refs"
gh release edit "$tag" -R "$repo" --draft=false --latest
test "$(gh api "repos/$repo/commits/$tag" --jq .sha)" = "$commit"
test "$(gh api "repos/$repo/releases/latest" --jq .tag_name)" = "$tag"
GITHUB_REPOSITORY="$repo" bash "$work/tools/verify-release.sh" "$tag"
