class Testolint < Formula
  desc "Go linter for tests written with Testo"
  homepage "https://github.com/nashabanov/testolint"
  url "https://github.com/nashabanov/testolint.git",
      tag:      "v0.11.2",
      revision: "e7da4f271821c283e3a4144fa16b5e57bfde2a0c"
  license "MIT"

  depends_on "go"

  def install
    system "go", "build", *std_go_args, "./cmd/testolint"
  end

  test do
    ENV["GOPROXY"] = "off"
    ENV["GOTOOLCHAIN"] = "local"
    (testpath/"go.mod").write "module github.com/ozontech/testo\n\ngo 1.23\n"
    (testpath/"suite.go").write <<~GO
      package testo
      type T struct{}
      type Suite[T any] struct{}
      func (Suite[T]) private() {}
      type Example struct{ Suite[*T] }
      func (Example) TestBroken() {}
    GO
    assert_match "TESTO001:", shell_output("#{bin}/testolint . 2>&1", 3)
    system bin/"testolint", "-disable=TESTO001", "."
  end
end
