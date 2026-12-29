# Homebrew tap

Homebrew formulae for my open-source tools.

| Formula | Platform | Description |
| --- | --- | --- |
| [moth](https://github.com/nashabanov/moth) | macOS, Apple silicon | CLI, dashboard and tunnel helper |
| [moth-menu](https://github.com/nashabanov/moth/blob/main/docs/menu-bar.md) | macOS, Apple silicon | Optional menu bar app |
| [moth-xray](https://github.com/XTLS/Xray-core) | macOS, Apple silicon | Pinned, keg-only Xray for both clients |
| [testolint](https://github.com/nashabanov/testolint) | macOS and Linux, arm64 and amd64 | Go linter for Testo suites |

## Install

Already using `nashabanov/moth`? [Move the old clients and Xray together](https://github.com/nashabanov/moth/blob/main/docs/installation.md#move-from-the-old-tap) before installing.

A fully qualified install [trusts the requested formula](https://docs.brew.sh/Tap-Trust).
For either Moth client, trust its third-party dependency separately.

```sh
brew tap nashabanov/tap
brew trust --formula nashabanov/tap/moth-xray
brew install nashabanov/tap/moth
```

For the optional menu bar app, use `brew install nashabanov/tap/moth-menu`
and `open "$(brew --prefix)/opt/moth-menu/libexec/Moth.app"`.
Both clients have bottles for Apple silicon on macOS Tahoe with the standard
Homebrew prefix. Source builds require Rust and the macOS command line tools.

```sh
brew install nashabanov/tap/testolint
testolint ./...
```

Testolint uses Go to load packages. Homebrew supplies Go. Version 0.11.2 builds
from its pinned source commit. The first subsequent stable release with all
four CLI archives switches the formula to prebuilt binaries.

## Upgrade or remove

Quit the menu and stop Moth with `moth daemon down` before replacing it.
If you use the system tunnel, repeat `moth tunnel setup` after upgrading or run
`moth tunnel uninstall` before removing the CLI. See the [Moth guide](https://github.com/nashabanov/moth/blob/main/docs/installation.md)
for menu-only installations and rollback.

```sh
brew upgrade
```

To remove an installed tool, use `brew uninstall moth`, `brew uninstall moth-menu`
or `brew uninstall testolint`. Homebrew can remove Xray with the last client.

## Updates

GitHub Actions checks stable releases every six hours. Moth also requires
an approved pair of GHCR bottles. Xray changes require separate review.
The workflow verifies checksums and tests changed packages before pushing.
Run **Update formulae** manually for one package or both, or preview a patch
with `python3 -B scripts/update.py --dry-run`.
