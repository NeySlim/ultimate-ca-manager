#!/bin/bash
# Update all hardcoded version references in the UCM wiki.
# Usage: ./update-wiki-versions.sh 2.113
#
# This updates:
#   - **Version:** headers
#   - Docker pull commands, image tags (:X.Y, :X.Y-fips) and UCM_VERSION=X.Y
#   - DEB/RPM download URLs and install commands
#   - API docs version strings
#   - Version badge on Home.md
#   - "Latest Stable" table row
#   - Helm chart version, image tags quoted in Home.md and Installation-Guide.md
#
# It does NOT touch:
#   - Historical "(vX.Y)" references (feature introduction dates)
#   - Release-Notes-*.md files
#   - Building.md examples

set -euo pipefail

NEW_VERSION="${1:?Usage: $0 <version>  (e.g., 2.113)}"
WIKI_DIR="${2:-/root/ucm-wiki}"

cd "$WIKI_DIR"

echo "📝 Updating wiki to v${NEW_VERSION}..."

# 1. Version badge
sed -i "s|version-[0-9.]*-brightgreen|version-${NEW_VERSION}-brightgreen|g" Home.md

# 2. Docker pull
sed -i "s|docker pull neyslim/ultimate-ca-manager:[0-9.]*|docker pull neyslim/ultimate-ca-manager:${NEW_VERSION}|g" Home.md Installation-Guide.md

sed -i "s|docker pull ghcr.io/neyslim/ultimate-ca-manager:[0-9.]*|docker pull ghcr.io/neyslim/ultimate-ca-manager:${NEW_VERSION}|g" Home.md Installation-Guide.md

# 3. DEB download URLs
for f in Home.md Quick-Start.md Installation-Guide.md; do
    [ -f "$f" ] || continue
    sed -i "s|/releases/download/v[0-9.]*/ucm_[0-9.]*_all\.deb|/releases/download/v${NEW_VERSION}/ucm_${NEW_VERSION}_all.deb|g" "$f"
    sed -i "s|dpkg -i ucm_[0-9.]*_all\.deb|dpkg -i ucm_${NEW_VERSION}_all.deb|g" "$f"
done

# 4. RPM download URLs
for f in Home.md Quick-Start.md Installation-Guide.md; do
    [ -f "$f" ] || continue
    for rpm in ucm-:fc43 ucm-el9-:el9 ucm-el10-:el10; do
        name=${rpm%%:*}; dist=${rpm#*:}
        sed -i "s|/releases/download/v[0-9.]*/${name}[0-9.]*-1\.$dist\.noarch\.rpm|/releases/download/v${NEW_VERSION}/$name${NEW_VERSION}-1.$dist.noarch.rpm|g" "$f"
        sed -i "s|dnf install \./${name}[0-9.]*-1\.$dist\.noarch\.rpm|dnf install ./$name${NEW_VERSION}-1.$dist.noarch.rpm|g" "$f"
    done
done

# 5. **Version:** headers (all wiki pages except Release Notes and Building)
for f in *.md; do
    [[ "$f" == Release-Notes* ]] && continue
    [[ "$f" == Building.md ]] && continue
    sed -i "s/\*\*Version:\*\* [0-9.]*/\*\*Version:\*\* ${NEW_VERSION}/g" "$f"
done

# 5b. UCM_VERSION= and image tags (:X.Y, :X.Y-fips) in examples, same pages.
# A suffix other than -fips (-rc1, -beta) is left alone.
for f in *.md; do
    [[ "$f" == Release-Notes* ]] && continue
    [[ "$f" == Building.md ]] && continue
    sed -E -i \
        -e "s/(UCM_VERSION=)[0-9]+(\.[0-9]+)*(-fips)?([^0-9A-Za-z.-]|$)/\1${NEW_VERSION}\3\4/g" \
        -e "s/(ultimate-ca-manager:)[0-9]+(\.[0-9]+)*(-fips)?([^0-9A-Za-z.-]|$)/\1${NEW_VERSION}\3\4/g" \
        "$f"
done

# 6. API version strings
sed -i "s/\"version\": \"[0-9.]*\"/\"version\": \"${NEW_VERSION}\"/g" API-Documentation.md API-Reference.md Architecture.md Monitoring.md 2>/dev/null || true

# 7. API docs title
sed -i "s/Ultimate Certificate Manager v[0-9.]*/Ultimate Certificate Manager v${NEW_VERSION}/g" API-Documentation.md API-Reference.md 2>/dev/null || true

# 8. Latest Stable table
sed -i "s/| Latest Stable | [0-9.]* |/| Latest Stable | ${NEW_VERSION} |/" Home.md

# 9. Helm chart version (UCM X.Y is chart X.Y.0), image tags quoted alone, page footer
sed -E -i "s/(charts\/ucm --version )[0-9]+\.[0-9]+\.0/\1${NEW_VERSION}.0/g" ./*.md
sed -E -i \
    -e "s/UCM [0-9]+\.[0-9]+ is chart \`[0-9]+\.[0-9]+\.0\`/UCM ${NEW_VERSION} is chart \`${NEW_VERSION}.0\`/" \
    -e "s/^(\*\*Image tags\.\*\* \`)[0-9]+\.[0-9]+\`/\1${NEW_VERSION}\`/" \
    -e "s/^(\*\*Version\*\*: )[0-9]+\.[0-9]+/\1${NEW_VERSION}/" Installation-Guide.md
sed -E -i "s/\`:?[0-9]+\.[0-9]+-fips\`, \`(:?)3-fips\`/\`\1${NEW_VERSION}-fips\`, \`\13-fips\`/" Installation-Guide.md
sed -E -i "s/\`:[0-9]+\.[0-9]+-fips\` and/\`:${NEW_VERSION}-fips\` and/" Home.md

# Summary
UPDATED=$(git diff --name-only | wc -l)
echo "✅ Updated ${UPDATED} files to v${NEW_VERSION}"
echo ""
echo "Next steps:"
echo "  cd ${WIKI_DIR}"
echo "  git diff --stat"
echo "  git add -A && git commit -m 'docs: update versions to ${NEW_VERSION}'"
echo "  git push origin master"
