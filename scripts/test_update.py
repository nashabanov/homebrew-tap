"""Offline release and OCI fixtures. No network, Git or Homebrew is required."""
import contextlib
import io
import json
from pathlib import Path
import re
import shutil
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import update as u


def release(version, **flags):
    return {"draft": False, "prerelease": False, "tag_name": "v" + version, "assets": [], **flags}


def archive(platform, payload=b""):
    data = io.BytesIO()
    header = u.PLATFORMS[platform]
    if platform.startswith("linux"):
        header = b"\x7fELF\x02\x01".ljust(18, b"\0") + header
    with tarfile.open(fileobj=data, mode="w:gz") as tar:
        for name, body in (("testolint", header + payload), ("LICENSE", b"MIT")):
            item = tarfile.TarInfo(name)
            item.size, item.mode = len(body), 0o755
            tar.addfile(item, io.BytesIO(body))
    return data.getvalue()


class Updates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / "Formula"
        shutil.copytree(u.ROOT / "Formula", self.directory)
        self.releases = {}
        self.urls = {}
        self.registry = {}
        self.enterContext(patch.object(u, "api", self.api))
        self.enterContext(patch.object(u, "get", lambda url, **kw: self.urls[url]))
        self.enterContext(patch.object(u, "registry", self.oci))
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        # Keep the transition from the old source-only release covered after the first bump.
        self.source = self.directory / "testolint.rb"
        test = self.source.read_text().split("  test do\n")[1]
        test = re.sub(r".*--version.*\n", "", test)
        self.source.write_text('class Testolint < Formula\n  desc "Test"\n'
                               '  homepage "https://github.com/nashabanov/testolint"\n'
                               '  url "https://github.com/nashabanov/testolint.git",\n'
                               '      tag:      "v0.11.2",\n      revision: "' + "a" * 40 + '"\n'
                               '  def install\n    system "go", "build", *std_go_args\n  end\n\n  test do\n' + test)

    def api(self, package, path):
        if path.startswith("commits/"):
            return {"sha": "a" * 40}
        self.assertIn("page=1", path)
        return self.releases[package]

    def oci(self, name, kind, ref):
        key = name, kind, ref
        if key not in self.registry:
            raise ValueError(f"unavailable {name} {ref}")
        return self.registry[key]

    def snapshot(self):
        return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.directory.iterdir()}

    def run_update(self, package="testolint", dry=False):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            u.update(package, self.directory, dry)
        return output.getvalue()

    def attach(self, package, tag, name, data):
        url = f"{u.GITHUB}/{package}/releases/download/{tag['tag_name']}/{name}"
        tag["assets"].append(dict(name=name, browser_download_url=url, state="uploaded",
                                  digest="sha256:" + u.sha(data), size=len(data)))
        self.urls[url] = data

    def binaries(self, version="0.12.0", skip=None, wrong=False, payload=b""):
        tag = release(version)
        self.releases["testolint"] = [tag]
        sums = ""
        for platform in u.PLATFORMS:
            if platform == skip:
                continue
            name = f"testolint-{version}-{platform}.tar.gz"
            data = archive("linux-arm64" if wrong else platform, payload)
            sums += f"{u.sha(data)}  {name}\n"
            self.attach("testolint", tag, name, data)
        self.attach("testolint", tag, "SHA256SUMS", sums.encode())
        return tag

    def test_source_bootstrap_first_binaries_and_repeat(self):
        self.releases["testolint"] = [release("0.11.2")]
        before = self.snapshot()
        self.assertFalse(self.run_update())
        self.assertEqual(self.snapshot(), before)
        self.binaries()
        proposal = self.run_update(dry=True)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.run_update(), proposal)
        recipe = self.source.read_text()
        self.assertIn('bin.install "testolint"', recipe)
        self.assertNotIn('  version "', recipe)
        self.assertLess(recipe.index('depends_on "go"'), recipe.index("on_macos do"))
        self.assertNotIn("std_go_args", recipe)
        for platform in u.PLATFORMS:
            self.assertIn(f"-{platform}.tar.gz", recipe)
        after = self.snapshot()
        self.assertFalse(self.run_update())
        self.assertEqual(self.snapshot(), after)

    def test_semver_order_and_filtering(self):
        self.binaries("0.20.1")
        self.releases["testolint"] += [release("0.9.9"), release("9.0.0-rc.1"), release("1.0.0", draft=True),
                                      release("1.1.0", prerelease=True), release("2.0.0+build"), release("03.1.1"),
                                      release("1.1.0/../../bad")]
        self.assertIn('/download/v0.20.1/', self.run_update())
        self.binaries("1.0.0")
        self.assertIn('/download/v1.0.0/', self.run_update())
        self.assertEqual(self.source.read_text().count("--version"), 1)
        self.binaries("0.99.0")
        with self.assertRaisesRegex(ValueError, "downgrade"):
            self.run_update()

    def test_source_bootstrap_refuses_a_moved_tag(self):
        self.releases["testolint"] = [release("0.11.2")]
        self.source.write_text(self.source.read_text().replace("a" * 40, "b" * 40))
        with self.assertRaisesRegex(ValueError, "Source tag moved"):
            self.run_update()

    def test_partial_or_misdirected_assets(self):
        before = self.snapshot()
        self.binaries(skip="darwin-amd64")
        with self.assertRaisesRegex(ValueError, "filename"):
            self.run_update()
        self.binaries(wrong=True)
        with self.assertRaisesRegex(ValueError, "architecture"):
            self.run_update()
        tag = self.binaries()
        tag["assets"].pop()
        with self.assertRaisesRegex(ValueError, "Missing"):
            self.run_update()
        tag = self.binaries()
        tag["assets"][0]["browser_download_url"] = "https://example.invalid/evil"
        with self.assertRaisesRegex(ValueError, "Invalid asset"):
            self.run_update()
        self.assertEqual(self.snapshot(), before)

    def test_bad_checksums_and_same_version_replacement(self):
        tag = self.binaries()
        sums = tag["assets"][-1]
        sums["digest"] = None
        url = sums["browser_download_url"]
        self.urls[url] = b"0" * 64 + self.urls[url][64:]
        with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
            self.run_update()
        tag = self.binaries()
        tag["assets"][2]["digest"] = "sha256:" + "f" * 64
        with self.assertRaisesRegex(ValueError, "GitHub checksum"):
            self.run_update()
        self.binaries()
        self.run_update()
        before = self.snapshot()
        self.binaries(payload=b"different")
        with self.assertRaisesRegex(ValueError, "Refusing to replace"):
            self.run_update()
        self.assertEqual(self.snapshot(), before)

    def promotion(self):
        version = "1.2.3"
        tag = release(version)
        self.releases["moth"] = [tag]
        archive_name = f"moth-{version}-macos-arm64.tar.gz"
        self.attach("moth", tag, archive_name, b"archive")
        self.attach("moth", tag, archive_name + ".sha256", f"{u.sha(b'archive')}  {archive_name}\n".encode())
        engine = self.directory / "moth-xray.rb"
        xray = u.field(engine.read_text(), rf'/download/v({u.VERSION})/')
        self.urls[u.field(engine.read_text(), r'^  url "(.+)"')] = b"xray"
        engine.write_text(re.sub(u.HEX, u.sha(b"xray"), engine.read_text()))
        review = dict(version=version, source="a" * 40, packages={}, xray=dict(version=xray, sha256=u.sha(b"xray")),
                      formulae={"moth-xray": u.sha(engine.read_bytes())})
        for name in u.CLIENTS:
            recipe = (self.directory / f"{name}.rb").read_text()
            recipe = re.sub(r'^  version ".+"$', '  version "0.1.1"', recipe, flags=re.MULTILINE)
            (self.directory / f"{name}.rb").write_text(recipe)
            data = name.encode()
            digest = u.sha(data)
            dep = dict(full_name="nashabanov/tap/moth-xray", version=xray, declared_directly=True)
            tab = dict(arch="arm64", runtime_dependencies=[dep], source=dict(scm_revision=review["source"]))
            notes = {"sh.brew.tab": json.dumps(tab), "sh.brew.bottle.digest": digest,
                     "org.opencontainers.image.ref.name": version + "." + u.TARGET}
            layer = "sha256:" + digest
            manifest = json.dumps(dict(layers=[dict(digest=layer, size=len(data))])).encode()
            ref = "sha256:" + u.sha(manifest)
            descriptor = dict(platform=dict(architecture="arm64", os="darwin"), digest=ref, annotations=notes)
            labels = {"title": name, "version": version, "revision": review["source"], "ref.name": version,
                      "source": u.GITHUB + "/moth", "licenses": "MIT"}
            index = json.dumps(dict(annotations={"org.opencontainers.image." + k: v for k, v in labels.items()},
                                    manifests=[descriptor])).encode()
            self.registry[name, "manifests", version] = index
            self.registry[name, "manifests", ref] = manifest
            self.registry[name, "blobs", layer] = data
            cellar = "any_skip_relocation" if name == "moth" else "/opt/homebrew/Cellar"
            review["packages"][name] = dict(index=u.sha(index), ref=version, target=u.TARGET, sha256=digest, cellar=cellar)
            wanted = recipe.replace('version "0.1.1"', f'version "{version}"')
            wanted = re.sub(r'(?<=revision: ")[0-9a-f]{40}', review["source"], wanted)
            wanted = re.sub(u.HEX, digest, wanted)
            review["formulae"][name] = u.sha(wanted.encode())
        raw = json.dumps(review)
        self.marker = "moth", "manifests", "homebrew-" + version
        self.registry[self.marker] = json.dumps({"annotations": {"io.github.nashabanov.moth.review": raw,
                                                                "io.github.nashabanov.moth.approved": u.sha(raw.encode())}})

    def test_approved_pair_is_atomic_and_idempotent(self):
        self.promotion()
        before = self.snapshot()
        proposal = self.run_update("moth", dry=True)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.run_update("moth"), proposal)
        for name in u.CLIENTS:
            self.assertIn(f"b/Formula/{name}.rb", proposal)
        after = self.snapshot()
        self.assertEqual(after["moth-xray.rb"], before["moth-xray.rb"])
        self.assertEqual(after["testolint.rb"], before["testolint.rb"])
        self.assertFalse(self.run_update("moth"))
        self.assertEqual(self.snapshot(), after)

    def test_published_release_alone_and_partial_bottles_fail_independently(self):
        self.promotion()
        before = self.snapshot()
        marker = self.registry.pop(self.marker)
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.run_update("moth")
        self.registry[self.marker] = marker
        del self.registry["moth-menu", "manifests", "1.2.3"]
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.run_update("moth")
        self.assertEqual(self.snapshot(), before)
        self.binaries()
        self.assertTrue(self.run_update())
        self.assertEqual(self.snapshot()["moth.rb"], before["moth.rb"])

    def test_reject_marker_drift_and_tampered_bottle(self):
        self.promotion()
        marker = self.registry[self.marker]
        self.registry[self.marker] = marker.replace("approved\": \"", "approved\": \"0")
        with self.assertRaisesRegex(ValueError, "promotion digest"):
            self.run_update("moth")
        self.registry[self.marker] = marker
        self.registry["moth", "blobs", "sha256:" + u.sha(b"moth")] = b"fake"
        with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
            self.run_update("moth")
        self.registry["moth", "blobs", "sha256:" + u.sha(b"moth")] = b"moth"
        with (self.directory / "moth.rb").open("a") as file:
            file.write("# changed\n")
        with self.assertRaisesRegex(ValueError, "approved recipes"):
            self.run_update("moth")

    def test_reject_unapproved_engine_or_same_version_change(self):
        self.promotion()
        self.run_update("moth")
        engine = self.directory / "moth-xray.rb"
        pin = engine.read_text()
        engine.write_text(pin.replace(u.sha(b"xray"), "0" * 64))
        with self.assertRaisesRegex(ValueError, "Xray changed"):
            self.run_update("moth")
        engine.write_text(pin)
        menu = self.directory / "moth-menu.rb"
        menu.write_text(menu.read_text().replace(u.sha(b"moth-menu"), "0" * 64))
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "Refusing to replace"):
            self.run_update("moth")
        self.assertEqual(self.snapshot(), before)

    def test_legacy_review_matches_the_protected_promotion(self):
        # github.com/nashabanov/moth/actions/runs/52035253705
        self.assertEqual(u.sha((u.ROOT / "scripts/moth-0.1.1.json").read_bytes()),
                         "75cd39bcb7e03c2fd349951d7dd09bf4c70aff2a7f791860508f31cf5964ddf9")
