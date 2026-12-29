#!/bin/bash
# Run only on a fresh runner or in a disposable Homebrew prefix.
set -euo pipefail
export HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_CLEANUP=1
if [[ -n ${BREW_TEST_PREFIX:-} ]]; then
    export PATH="$BREW_TEST_PREFIX/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    unset GOROOT
    test "$(brew --prefix)" = "$BREW_TEST_PREFIX"
else
    test "${GITHUB_ACTIONS:-}" = true
    if [[ $(uname) == Linux ]]; then eval "$(/home/linuxbrew/.linuxbrew/bin/brew shellenv)"; fi
fi
prefix=$(brew --prefix)
tap=$(brew --repository nashabanov/tap)
test ! -e "$tap"
case "${1:-}" in
    moth)
        test "$(uname -sm)" = "Darwin arm64"
        names=(moth moth-xray moth-menu)
        ;;
    testolint) names=(testolint) ;;
    *) exit 2 ;;
esac
formulae=()
for name in "${names[@]}"; do
    test ! -e "$prefix/Cellar/$name"
    test ! -L "$prefix/opt/$name"
    formulae+=("nashabanov/tap/$name")
done

# Homebrew clones HEAD. For an automated update, start with the previous release.
brew tap nashabanov/tap "$PWD"
git -C "$tap" remote set-url origin https://github.com/nashabanov/homebrew-tap
brew trust --formula "${formulae[@]}"
clients=("nashabanov/tap/$1")
if [[ $1 == moth ]]; then clients+=(nashabanov/tap/moth-menu); fi
operation=install
if ! cmp -s "Formula/$1.rb" "$tap/Formula/$1.rb"; then
    brew install "${clients[@]}"
    operation=upgrade
fi
cp Formula/*.rb "$tap/Formula/"
brew style --formula "${formulae[@]}"
brew audit --formula "${formulae[@]}"
brew info --json=v2 --formula "${formulae[@]}" | jq -e '
  all(.formulae[]; .tap == "nashabanov/tap" and .versions.stable and .license)' >/dev/null

brew "$operation" "${clients[@]}"
if [[ $operation == upgrade ]]; then brew cleanup "${clients[@]}"; fi
if [[ $1 == testolint ]]; then
    brew test nashabanov/tap/testolint
    brew uninstall testolint
else
    test "$prefix" = /opt/homebrew
    check_pair() {
        for name in moth moth-menu; do
            jq -e '.poured_from_bottle and .source.tap == "nashabanov/tap" and
              [.runtime_dependencies[].full_name] == ["nashabanov/tap/moth-xray"]' \
              "$prefix/opt/$name/INSTALL_RECEIPT.json" >/dev/null
            brew test "nashabanov/tap/$name"
        done
        brew test nashabanov/tap/moth-xray
        digest=$(shasum -a 256 < "$prefix/bin/moth-tunnel-helper")
        LC_ALL=C grep -aFq "${digest%% *}" "$prefix/bin/moth"
        plist="$prefix/opt/moth-menu/libexec/Moth.app/Contents/Info.plist"
        test "$(plutil -extract MothXrayDirectory raw "$plist")" = "$prefix/opt/moth-xray/bin"
    }
    check_pair
    brew reinstall nashabanov/tap/moth nashabanov/tap/moth-menu
    check_pair
    brew uninstall moth-menu
    brew test nashabanov/tap/moth
    brew test nashabanov/tap/moth-xray
    brew uninstall moth
    if test -e "$prefix/opt/moth-xray"; then brew uninstall moth-xray; fi
fi
brew untap nashabanov/tap
