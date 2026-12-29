#!/bin/bash
# Exercise the documented fallback on a fresh Mac, with a private catalog and no tunnel.
set -euo pipefail
export HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_CLEANUP=1
if [[ -n ${BREW_TEST_PREFIX:-} ]]; then
    export PATH="$BREW_TEST_PREFIX/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    test "$(brew --prefix)" = "$BREW_TEST_PREFIX"
else
    test "${GITHUB_ACTIONS:-}" = true
    test "$(brew --prefix)" = /opt/homebrew
fi
prefix=$(brew --prefix)
for tap in nashabanov/moth nashabanov/tap; do test ! -e "$(brew --repository "$tap")"; done
for name in moth moth-menu moth-xray; do
    test ! -e "$prefix/Cellar/$name"
    test ! -L "$prefix/opt/$name"
done
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
export MOTH_CATALOG_DIR="$stage/catalog" MOTH_RUNTIME_DIR="$stage/run" VISUAL="$stage/editor"
cat > "$VISUAL" <<'EDITOR'
#!/bin/sh
printf '[profiles.migration]\nurl = "trojan://synthetic@proxy.example.invalid:443"\n' > "$1"
EDITOR
chmod 700 "$VISUAL"

brew tap nashabanov/moth https://github.com/nashabanov/moth.git
legacy=$(brew --repository nashabanov/moth)
revision=c18f2162c744f16feb26250a66eab24cea55ee81
if ! git -C "$legacy" cat-file -e "$revision^{commit}"; then
    git -C "$legacy" fetch --no-tags --depth=1 origin "$revision"
fi
git -C "$legacy" checkout -q --detach "$revision"
brew trust --formula nashabanov/moth/moth-xray
brew install nashabanov/moth/moth
if [[ $prefix == /opt/homebrew ]]; then brew install nashabanov/moth/moth-menu; fi
TERM=xterm script -q /dev/null "$prefix/bin/moth" edit </dev/null
grep -Rq migration "$MOTH_CATALOG_DIR"
cp -R "$MOTH_CATALOG_DIR" "$stage/before"

if [[ $prefix == /opt/homebrew ]]; then
    HOMEBREW_NO_AUTOREMOVE=1 brew uninstall nashabanov/moth/moth-menu
fi
HOMEBREW_NO_AUTOREMOVE=1 brew uninstall nashabanov/moth/moth
brew uninstall nashabanov/moth/moth-xray
brew untap nashabanov/moth

brew tap nashabanov/tap "$PWD"
tap=$(brew --repository nashabanov/tap)
cp Formula/*.rb "$tap/Formula/"
git -C "$tap" remote set-url origin https://github.com/nashabanov/homebrew-tap
brew trust --formula nashabanov/tap/moth-xray
brew install nashabanov/tap/moth
if [[ $prefix == /opt/homebrew ]]; then brew install nashabanov/tap/moth-menu; fi
diff -r "$stage/before" "$MOTH_CATALOG_DIR"
jq -e '.source.tap == "nashabanov/tap"' "$prefix/opt/moth-xray/INSTALL_RECEIPT.json"
jq -e '.source.tap == "nashabanov/tap" and .poured_from_bottle and
  [.runtime_dependencies[].full_name] == ["nashabanov/tap/moth-xray"]' "$prefix/opt/moth/INSTALL_RECEIPT.json"
brew test nashabanov/tap/moth
brew uninstall moth
if [[ $prefix == /opt/homebrew ]]; then
    brew test nashabanov/tap/moth-menu
    brew test nashabanov/tap/moth-xray
    brew uninstall moth-menu
fi
if test -e "$prefix/opt/moth-xray"; then brew uninstall moth-xray; fi
brew untap nashabanov/tap
diff -r "$stage/before" "$MOTH_CATALOG_DIR"
