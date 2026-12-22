#!/bin/bash
# Run from this clone's post-commit hook, or manually to retry a failed check.
set -euo pipefail
repo=AtsukiMC/WinHarbor
branch=$(git branch --show-current)
[[ $branch =~ ^release/([0-9]+\.[0-9]+\.[0-9]+)$ ]] || exit 0
version=${BASH_REMATCH[1]}
tag=v$version
commit=$(git rev-parse HEAD)
git show HEAD:winharbor/__init__.py | grep -Fx "VERSION = \"$version\"" >/dev/null || exit 0
if [[ ${1:-} == --hook ]]; then
    git diff --quiet HEAD^ HEAD -- winharbor/__init__.py && exit 0
fi
verify_remote() {
    test "$(git remote get-url --push --all origin)" = "https://github.com/$repo.git"
    test "$(gh api user --jq .login)" = AtsukiMC
    test "$(gh api "repos/$repo" --jq '[.full_name,.private,.default_branch]|@tsv')" = $'AtsukiMC/WinHarbor\ttrue\tmain'
    latest=$(gh release view -R "$repo" --json tagName --jq .tagName)
    dpkg --compare-versions "$version" gt "${latest#v}"
    test -z "$(git ls-remote origin "refs/tags/$tag")"
}
verify_remote
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
git archive "$commit" | tar -x -C "$work"
(
    cd "$work"
    timeout 15m make check
    timeout 3m make test-report-ui test-presentation deb rpm arch
    cd dist
    sha256sum -c SHA256SUMS
    test "$(./winharbor --version)" = "WinHarbor $version"
    deb="winharbor_${version}_amd64.deb"
    test "$(dpkg-deb -f "$deb" Version)" = "$version"
    dpkg-deb --fsys-tarfile "$deb" | tar -xO ./usr/bin/winharbor | cmp - winharbor
    cmp winharbor "WinHarbor-$version-linux-x86_64"
    rpm="winharbor-$version-1.x86_64.rpm"
    rpm -K "$rpm"
    test "$(rpm -qp --qf '%{VERSION}' "$rpm")" = "$version"
    arch="winharbor-$version-1-x86_64.pkg.tar.zst"
    tar --zstd -xOf "$arch" .PKGINFO | grep -Fx "pkgver = $version-1"
    sha256sum "$deb" "$rpm" "$arch" "WinHarbor-$version-linux-x86_64"{,.tar.gz} > "SHA256SUMS-$version"
)
test "$(git rev-parse HEAD)" = "$commit"
test "$(git branch --show-current)" = "$branch"
verify_remote
git push -u origin "$commit:refs/heads/$branch"
test "$(gh api "repos/$repo/commits/$branch" --jq .sha)" = "$commit"
notes="$work/notes.txt"
git log -1 --format=%B "$commit" > "$notes"
if [[ -z $(gh pr list -R "$repo" --base main --head "$branch" --json number --jq '.[].number') ]]; then
    gh pr create -R "$repo" --base main --head "$branch" --title "WinHarbor $version" --body-file "$notes"
fi
cd "$work/dist"
assets=("winharbor_${version}_amd64.deb" "winharbor-$version-1.x86_64.rpm" "winharbor-$version-1-x86_64.pkg.tar.zst" "WinHarbor-$version-linux-x86_64"{,.tar.gz} "SHA256SUMS-$version")
gh release create "$tag" -R "$repo" --target "$commit" --draft --title "WinHarbor $version" \
    --notes-file "$notes" "${assets[@]}"
release_url=$(gh release view "$tag" -R "$repo" --json apiUrl --jq .apiUrl)
gh api "$release_url" --jq '.assets[]|[.name,.state,.digest]|@tsv' | sort > "$work/remote"
for asset in "${assets[@]}"; do
    printf '%s\tuploaded\tsha256:%s\n' "$asset" "$(sha256sum "$asset" | cut -d ' ' -f1)"
done | sort | diff - "$work/remote"
gh release edit "$tag" -R "$repo" --draft=false --latest
test "$(gh api "repos/$repo/commits/$tag" --jq .sha)" = "$commit"
