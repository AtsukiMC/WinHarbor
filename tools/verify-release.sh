#!/bin/bash
# Validate an already published release. Never execute binaries from the network.
set -euo pipefail
repo=${GITHUB_REPOSITORY:-AtsukiMC/WinHarbor}
tag=${1:-}
if [[ ! "$tag" =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]]; then
    echo 'Usage: bash tools/verify-release.sh vX.Y.Z' >&2
    exit 2
fi
version=${tag#v}
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
deb="winharbor_${version}_amd64.deb"
rpm="winharbor-$version-1.x86_64.rpm"
arch="winharbor-$version-1-x86_64.pkg.tar.zst"
app="WinHarbor-$version-linux-x86_64"
sums="SHA256SUMS-$version"
payload=("$deb" "$rpm" "$arch" "$app" "$app.tar.gz")
assets=("${payload[@]}" "$sums")
api="repos/$repo/releases/tags/$tag"

gh api "$api" --jq '.assets[] | [.name,.state,.digest] | @tsv' | sort > remote
printf '%s\n' "${assets[@]}" | sort | diff - <(cut -f1 remote)
for asset in "${assets[@]}"; do
    gh release download "$tag" --repo "$repo" --pattern "$asset"
    printf '%s\tuploaded\tsha256:%s\n' "$asset" "$(sha256sum "$asset" | cut -d ' ' -f1)"
done | sort | diff - remote
# Reconstruct the manifest rather than treating remote filenames as paths to read.
sha256sum "${payload[@]}" | sort | diff - <(sort "$sums")
test "$(dpkg-deb -f "$deb" Version)" = "$version"
dpkg-deb --fsys-tarfile "$deb" | tar -xO ./usr/bin/winharbor | cmp - "$app"
rpm -K "$rpm"
test "$(rpm -qp --qf '%{VERSION}' "$rpm")" = "$version"
rpm2cpio "$rpm" | cpio --quiet -i --to-stdout ./usr/bin/winharbor | cmp - "$app"
tar --zstd -xOf "$arch" .PKGINFO | grep -Fx "pkgver = $version-1"
tar --zstd -xOf "$arch" usr/bin/winharbor | cmp - "$app"
tar -xOf "$app.tar.gz" "WinHarbor-$version/dist/winharbor" | cmp - "$app"
printf '%s %s passed all file and digest checks.\n' "$repo" "$tag"
