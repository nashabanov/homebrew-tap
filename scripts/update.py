"""Poll public stable releases. Never execute release content or rewrite a published version."""
import argparse
import difflib
import functools
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import tarfile
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
VERSION = r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}"
HEX = r"[0-9a-f]{64}"
GITHUB = "https://github.com/nashabanov"
GHCR = "https://ghcr.io/v2/nashabanov/moth"
CLIENTS = ("moth", "moth-menu")
TARGET = "arm64_tahoe"
PLATFORMS = {
    "darwin-arm64": b"\xcf\xfa\xed\xfe\x0c\x00\x00\x01",
    "darwin-amd64": b"\xcf\xfa\xed\xfe\x07\x00\x00\x01",
    "linux-arm64": b"\xb7\x00",
    "linux-amd64": b"\x3e\x00",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def get(url, token=None, accept="application/json"):
    request = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "nashabanov/homebrew-tap"})
    if token:
        request.add_unredirected_header("Authorization", "Bearer " + token)
    limit = 128 * 1024 * 1024
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read(limit + 1)
    except urllib.error.HTTPError as error:
        raise ValueError(f"{url}: HTTP {error.code}") from None
    require(0 < len(data) <= limit, f"Empty or oversized download: {url}")
    return data


def api(package, path):
    return json.loads(get(f"https://api.github.com/repos/nashabanov/{package}/{path}", os.getenv("GH_TOKEN")))


def semver(version):
    require(re.fullmatch(VERSION, version), "Invalid stable version")
    return tuple(map(int, version.split(".")))


def latest(package):
    stable = {}
    page = 1
    while True:
        releases = api(package, f"releases?per_page=100&page={page}")
        for release in releases:
            tag = release["tag_name"]
            if not release["draft"] and not release["prerelease"] and re.fullmatch("v" + VERSION, tag):
                stable[semver(tag[1:])] = release
        if len(releases) < 100:
            break
        page += 1
    require(stable, "No stable release")
    return stable[max(stable)]


def asset(package, release, name):
    url = f"{GITHUB}/{package}/releases/download/{release['tag_name']}/{name}"
    matches = [a for a in release["assets"] if a["name"] == name]
    require(len(matches) == 1, f"Missing or duplicate release asset: {name}")
    item = matches[0]
    require(item["state"] == "uploaded" and item["browser_download_url"] == url, f"Invalid asset: {name}")
    data = get(url, accept="application/octet-stream")
    require(len(data) == item["size"], f"Wrong size: {name}")
    if item.get("digest"):
        require(item["digest"] == "sha256:" + sha(data), f"Invalid GitHub checksum: {name}")
    return data


def checked_assets(package, release, names, sums):
    expected = {}
    for line in asset(package, release, sums).decode("ascii").splitlines():
        match = re.fullmatch(f"({HEX})  ([a-zA-Z0-9._-]+)", line)
        require(match and match[2] not in expected, f"Invalid checksum file: {sums}")
        expected[match[2]] = match[1]
    require(set(expected) == set(names), f"Missing or unexpected filename in {sums}")
    for name in names:
        data = asset(package, release, name)
        require(sha(data) == expected[name], f"Checksum mismatch: {name}")
        yield data


def field(text, pattern):
    values = re.findall(pattern, text, re.MULTILINE)
    require(len(values) == 1, f"Expected exactly one match for {pattern}")
    return values[0]


def check_binary(data, platform):
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        members = archive.getmembers()
        require(sorted(m.name for m in members) == ["LICENSE", "testolint"] and
                all(m.isfile() for m in members), f"Invalid {platform} archive")
        binary = archive.getmember("testolint")
        require(binary.mode & 0o111, f"Non-executable {platform} binary")
        header = archive.extractfile(binary).read(20)
        if platform.startswith("linux-"):
            require(header.startswith(b"\x7fELF\x02\x01"), "Expected 64-bit ELF")
            header = header[18:]
        require(header.startswith(PLATFORMS[platform]), f"Wrong architecture: {platform}")


def testolint(release, version, files):
    text = files["testolint"]
    if version == "0.11.2" and re.search(r'tag: +"v0\.11\.2"', text):
        # The last source-only release predates the binary workflow.
        require(api("testolint", "commits/v0.11.2")["sha"] == field(text, r'revision: "([0-9a-f]{40})"'),
                "Source tag moved")
        require(not release["assets"], "Source-only release acquired assets. Review manually.")
        return files

    names = [f"testolint-{version}-{platform}.tar.gz" for platform in PLATFORMS]
    hashes = {}
    for platform, data in zip(PLATFORMS, checked_assets("testolint", release, names, "SHA256SUMS")):
        check_binary(data, platform)
        hashes[platform] = sha(data)

    lines = ['  license "MIT"', "", '  depends_on "go"', ""]
    for os_name, system in (("macos", "darwin"), ("linux", "linux")):
        lines.append(f"  on_{os_name} do")
        for cpu, arch in (("arm", "arm64"), ("intel", "amd64")):
            platform = f"{system}-{arch}"
            url = f"{GITHUB}/testolint/releases/download/v{version}/testolint-{version}-{platform}.tar.gz"
            lines += [f"    on_{cpu} do", f'      url "{url}"', f'      sha256 "{hashes[platform]}"', "    end"]
        lines += ["  end", ""]
    header, rest = text.split('  homepage "https://github.com/nashabanov/testolint"\n')
    _, test = rest.split("  test do\n")
    lines += ["  def install", '    bin.install "testolint"', "  end", ""]
    if "std_go_args" in rest:
        test = '    assert_match "testolint v#{version}", shell_output("#{bin}/testolint --version")\n' + test
    return {"testolint": header + f'  homepage "{GITHUB}/testolint"\n' + "\n".join(lines) + "\n  test do\n" + test}


@functools.cache
def registry_token(name):
    scope = f"repository:nashabanov/moth/{name}:pull"
    return json.loads(get(f"https://ghcr.io/token?service=ghcr.io&scope={scope}"))["token"]


def registry(name, kind, ref):
    accept = "application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json"
    return get(f"{GHCR}/{name}/{kind}/{ref}", registry_token(name), accept if kind == "manifests" else "*/*")


def bottle(name, version, review, legacy):
    entry = review["packages"][name]
    ref = entry["ref"]
    require(re.fullmatch(re.escape(version) + r"(-[1-9][0-9]*)?", ref) and entry["target"] == TARGET,
            f"Unexpected {name} bottle version or target")
    raw = registry(name, "manifests", ref)
    require(sha(raw) == entry["index"], f"Incorrect {name} OCI index")
    index = json.loads(raw)
    labels = index["annotations"]
    expected = {"title": name, "version": version, "source": f"{GITHUB}/moth", "revision": review["source"],
                "ref.name": ref, "licenses": "MIT"}
    require(all(labels["org.opencontainers.image." + k] == v for k, v in expected.items()),
            f"Incorrect {name} OCI metadata")
    descriptor, = index["manifests"]
    require(descriptor["platform"] == {"os": "darwin", "architecture": "arm64"}, "Wrong bottle platform")
    notes = descriptor["annotations"]
    tab = json.loads(notes["sh.brew.tab"])
    dep, = tab["runtime_dependencies"]
    tap = "moth" if legacy else "tap"
    require(tab["arch"] == "arm64" and tab["source"]["scm_revision"] == review["source"] and
            dep["full_name"] == f"nashabanov/{tap}/moth-xray" and dep["version"] == review["xray"]["version"]
            and dep["declared_directly"] is True, f"Incorrect {name} receipt or Xray dependency")
    digest = entry["sha256"]
    require(re.fullmatch(HEX, digest) and digest == notes["sh.brew.bottle.digest"], "Invalid bottle checksum")
    require(re.fullmatch("sha256:" + HEX, descriptor["digest"]), "Invalid manifest digest")
    manifest = registry(name, "manifests", descriptor["digest"])
    require("sha256:" + sha(manifest) == descriptor["digest"], "Manifest digest mismatch")
    layer, = json.loads(manifest)["layers"]
    require(layer["digest"] == "sha256:" + digest, "Incorrect bottle layer")
    data = registry(name, "blobs", layer["digest"])
    require(len(data) == layer["size"] and sha(data) == digest, f"Checksum mismatch: {name} bottle")
    cellar = entry["cellar"]
    require(cellar in ("any_skip_relocation", "any", "/opt/homebrew/Cellar"), "Unsupported cellar")
    cellar_arg = "" if cellar.startswith("/") else f"cellar: :{cellar}, "
    _, _, rebuild = ref.partition("-")
    label = f"{version}.{TARGET}" + (f".{rebuild}" if rebuild else "")
    require(notes["org.opencontainers.image.ref.name"] == label, "Wrong Homebrew bottle tag")
    lines = ["  bottle do", f'    root_url "{GHCR}"']
    if rebuild:
        lines.append(f"    rebuild {rebuild}")
    return "\n".join([*lines, f'    sha256 {cellar_arg}{TARGET}: "{digest}"', "  end"])


def moth(release, version, files):
    legacy = version == "0.1.1"
    if legacy:
        # Preserved byte-for-byte from the original protected promotion.
        review = json.loads((ROOT / "scripts/moth-0.1.1.json").read_bytes())
        review["xray"] = dict(version="26.11.9", sha256="233f0c66681cd0726f81a6b2b6ed6a5710869e312047b522e46ed53035bebd26")
    else:
        marker = json.loads(registry("moth", "manifests", f"homebrew-{version}"))["annotations"]
        raw = marker["io.github.nashabanov.moth.review"].encode()
        require(sha(raw) == marker["io.github.nashabanov.moth.approved"], "Invalid promotion digest")
        review = json.loads(raw)
    # The first bottle qualification preceded the 0.1.1 tag.
    commit = "c18f2162c744f16feb26250a66eab24cea55ee81" if legacy else review["source"]
    require(api("moth", f"commits/v{version}")["sha"] == commit, "Unexpected Moth release commit")
    require(review["version"] == version and re.fullmatch("[0-9a-f]{40}", review["source"])
            and set(review["packages"]) == set(CLIENTS), "Wrong or incomplete Homebrew review")
    name = f"moth-{version}-macos-arm64.tar.gz"
    list(checked_assets("moth", release, [name], name + ".sha256"))
    pin = review["xray"]
    xray = files["moth-xray"]
    require(re.fullmatch(VERSION, pin["version"]) and field(xray, r'^  sha256 "(.+)"$') == pin["sha256"],
            "Xray changed. Review the pin manually.")
    url = f'https://github.com/XTLS/Xray-core/releases/download/v{pin["version"]}/Xray-macos-arm64-v8a.zip'
    require(field(xray, r'^  url "(.+)"$') == url and sha(get(url)) == pin["sha256"], "Invalid Xray archive")
    result = {"moth-xray": xray}
    for name in CLIENTS:
        text = files[name]
        require('  depends_on "nashabanov/tap/moth-xray"' in text, "Missing shared tap dependency")
        text = re.sub(r'revision: "[0-9a-f]{40}"', f'revision: "{review["source"]}"', text)
        text = re.sub(r'^  version ".+"$', f'  version "{version}"', text, flags=re.MULTILINE)
        block = bottle(name, version, review, legacy)
        text, count = re.subn(r"^  bottle do\n.*?^  end$", block, text, flags=re.MULTILINE | re.DOTALL)
        require(count == 1, f"Expected one bottle block in {name}")
        result[name] = text
    if not legacy:
        require(review["formulae"] == {k: sha(v.encode()) for k, v in result.items()},
                "Formulae differ from the approved recipes")
    return result


def update(package, directory, dry_run):
    names = (*CLIENTS, "moth-xray") if package == "moth" else ("testolint",)
    files = {name: (directory / f"{name}.rb").read_text() for name in names}
    release = latest(package)
    version = release["tag_name"][1:]
    if package == "moth":
        current = field(files["moth"], rf'^  version "({VERSION})"$')
        require(field(files["moth-menu"], r'^  version "(.+)"$') == current, "Moth clients out of sync")
    elif "std_go_args" in files[package]:
        current = field(files[package], rf'^ +tag: +"v({VERSION})",$')
    else:
        versions = re.findall(rf'/releases/download/v({VERSION})/', files[package])
        require(len(versions) == len(PLATFORMS) and len(set(versions)) == 1, "Inconsistent testolint URLs")
        current = versions[0]
    require(semver(version) >= semver(current), f"Refusing downgrade from {current} to {version}")
    result = (moth if package == "moth" else testolint)(release, version, files)
    if result == files:
        print(f"{package} {current} verified", file=sys.stderr)
        return
    require(current != version, f"Refusing to replace checksums or metadata for {package} {version}")
    for name, text in result.items():
        if text == files[name]:
            continue
        path = directory / f"{name}.rb"
        print("".join(difflib.unified_diff(files[name].splitlines(True), text.splitlines(True),
                                           f"a/Formula/{path.name}", f"b/Formula/{path.name}")), end="")
        if not dry_run:
            path.write_text(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", choices=["all", "moth", "testolint"], default="all")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    failed = False
    for package in (("moth", "testolint") if args.package == "all" else (args.package,)):
        try:
            update(package, ROOT / "Formula", args.dry_run)
        except (ValueError, KeyError, TypeError, OSError, tarfile.TarError, EOFError) as error:
            print(f"{package}: {error}", file=sys.stderr)
            failed = True
    sys.exit(failed)
