class Moth < Formula
  desc "Xray client for macOS with a terminal dashboard and system tunnel"
  homepage "https://github.com/nashabanov/moth"
  url "https://github.com/nashabanov/moth.git", revision: "9a82df64e67365ec4bf3e84f56ad79a9e2831953"
  version "0.1.2"
  license "MIT"
  head "https://github.com/nashabanov/moth.git", branch: "main"

  bottle do
    root_url "https://ghcr.io/v2/nashabanov/moth"
    sha256 cellar: :any_skip_relocation, arm64_tahoe: "a3d9159bfc50fbba1d0e46596c43f3d6aef4a061968a2e889e6b6e9dbc201e44"
  end

  depends_on "rust" => :build
  depends_on arch: :arm64
  depends_on :macos
  depends_on "nashabanov/tap/moth-xray"

  def install
    ENV["MOTH_PACKAGE_XRAY"] = (HOMEBREW_PREFIX/"opt/moth-xray/bin/xray").to_s
    ENV["CARGO_TARGET_DIR"] = buildpath/"target"
    system "scripts/build-macos-tunnel.sh"
    bin.install "target/release/moth", "target/release/moth-tunnel-helper"
  end

  def caveats
    <<~EOS
      Run moth edit to save a profile. Xray on PATH takes priority over moth-xray.
      Stop the daemon with the old client before upgrading.
      For system tunnels, run moth tunnel setup after installation or upgrade.
      If enrolled, run moth tunnel uninstall before removing the CLI.
    EOS
  end

  test do
    assert_match version.to_s, shell_output("#{bin}/moth --version") unless build.head?
    assert_path_exists bin/"moth-tunnel-helper"
    assert_match "setup", shell_output("#{bin}/moth tunnel --help")
  end
end
