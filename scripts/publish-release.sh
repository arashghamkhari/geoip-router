#!/bin/bash
set -euo pipefail
: "${VERSION:?Package version required}"
: "${GITHUB_SHA:?Source commit required}"
: "${GH_REPO:?Repository required}"
tag="v${VERSION}"
# Refuse to publish incomplete or damaged architecture sets.
for arch in amd64 arm64; do
    package="geoip-router-${VERSION}-${arch}.deb"
    test -f "dist/$package"
    (cd dist && sha256sum -c "$package.sha256")
done
# A manual build must never attach packages from another commit to an old tag.
if tagged_commit=$(gh api "repos/$GH_REPO/commits/$tag" --jq .sha 2>/dev/null); then
    if [[ "$tagged_commit" != "$GITHUB_SHA" ]]; then
        echo "Tag $tag points to another commit; choose a new version." >&2
        exit 1
    fi
fi
assets=(dist/"geoip-router-${VERSION}-"*.deb dist/"geoip-router-${VERSION}-"*.deb.sha256)
if gh release view "$tag" >/dev/null 2>&1; then
    gh release upload "$tag" "${assets[@]}" --clobber
else
    # Passing assets here uploads them before the release is published.
    gh release create "$tag" "${assets[@]}" --target "$GITHUB_SHA" --title "$tag" --generate-notes
fi
