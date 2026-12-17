"""解析逻辑的单元测试：只喂 HTML 字符串，不联网。"""

from __future__ import annotations

from robobo.services.bts import parse_bug_page
from robobo.services.tracker import format_package, parse_package_page

TRACKER_HTML = """
<html><body>
  <h1>hello</h1>
  <div class="panel panel-default">
    <div class="panel-heading"><h4>versions</h4></div>
    <div class="panel-body">
      <ul class="list-group list-group-flush">
        <li class="list-group-item">
          <span class="list-item-key versions-repository"
                title="Debian 12 (bookworm / oldstable)"><b>oldstable:</b></span>
          <a href="https://packages.debian.org/source/oldstable/hello">2.<wbr>10-<wbr>3</a>
        </li>
        <li class="list-group-item">
          <span class="list-item-key versions-repository"
                title="Debian 13 (trixie / stable)"><b>stable:</b></span>
          <a href="https://packages.debian.org/source/stable/hello">2.<wbr>10-<wbr>3</a>
        </li>
        <li class="list-group-item">
          <span class="list-item-key versions-repository"
                title="Debian Unstable (sid / unstable)"><b>unstable:</b></span>
          2.10-4
        </li>
      </ul>
    </div>
  </div>
</body></html>
"""


def test_parse_tracker_versions() -> None:
    info = parse_package_page(TRACKER_HTML, fallback_name="hello")

    assert info.name == "hello"
    assert [(v.suite, v.version) for v in info.versions] == [
        ("oldstable", "2.10-3"),
        ("stable", "2.10-3"),
        ("unstable", "2.10-4"),
    ]


def test_parse_tracker_joins_wbr() -> None:
    """真实页面用 <wbr> 拆版本号，套件名按页面原始 label（如 o-o-stable）。"""
    html = """
    <html><body>
      <h1>x</h1>
      <div class="panel panel-default">
        <div class="panel-heading"><h4>versions</h4></div>
        <div class="panel-body"><ul>
          <li>
            <span class="list-item-key versions-repository"
                  title="Debian 11 (bullseye / oldoldstable)"><b>o-o-stable:</b></span>
            <a href="/pkg/x">1:1.<wbr>90.<wbr>7-<wbr>2</a>
          </li>
        </ul></div>
      </div>
    </body></html>
    """

    info = parse_package_page(html, fallback_name="x")

    assert [(v.suite, v.version) for v in info.versions] == [("o-o-stable", "1:1.90.7-2")]


def test_parse_tracker_without_versions_panel() -> None:
    info = parse_package_page("<html><body><h1>gone</h1></body></html>", "gone")

    assert info.name == "gone"
    assert info.versions == ()


def test_parse_tracker_falls_back_to_requested_name() -> None:
    info = parse_package_page("<html><body></body></html>", "libc6")

    assert info.name == "libc6"


def test_format_package_escapes_html() -> None:
    info = parse_package_page(
        "<html><body><h1>&lt;script&gt;alert(1)&lt;/script&gt;</h1></body></html>",
        "evil",
    )
    text = format_package(info)

    assert "<script>" not in text
    assert "&lt;script&gt;" in text


def test_format_package_mentions_structure_change() -> None:
    text = format_package(parse_package_page("<html></html>", "foo"))

    assert "页面结构可能变了" in text


def test_parse_bug_page_strips_number_prefix() -> None:
    info = parse_bug_page(
        "<html><body><h1>#861234. hello: buffer overflow</h1></body></html>",
        bug_id="861234",
    )

    assert info.bug_id == "861234"
    assert info.title == "hello: buffer overflow"


def test_parse_bug_page_without_dot() -> None:
    info = parse_bug_page("<html><body><h1>#123 hello: crash</h1></body></html>", bug_id="123")

    assert info.title == "hello: crash"


def test_parse_bug_page_falls_back_to_title_tag() -> None:
    info = parse_bug_page(
        "<html><head><title>Debian Bug report logs - weird bug</title></head><body></body></html>",
        bug_id="42",
    )

    assert info.title == "weird bug"


def test_parse_bug_page_without_any_title() -> None:
    info = parse_bug_page("<html><body></body></html>", bug_id="7")

    assert info.title == "Bug #7"


def test_parse_bug_page_keeps_title_after_the_bug_number() -> None:
    info = parse_bug_page(
        "<html><body><h1>Debian Bug report logs - \n"
        '<a href="mailto:1102132@bugs.debian.org">#1102132</a><br>\n'
        "ITP: anubis -- Weigh the soul of incoming HTTP requests</h1></body></html>",
        bug_id="1102132",
    )

    assert info.title == "ITP: anubis -- Weigh the soul of incoming HTTP requests"


def test_parse_bug_page_reads_status_fields() -> None:
    markup = """
    <html><body>
      <h1>Debian Bug report logs - <a href="mailto:1060001@bugs.debian.org">#1060001</a><br>
      libgcc-s1: DEP17</h1>
      <div class="pkginfo">
        <p>Package: <a class="submitter" href="pkgreport.cgi?package=libgcc-s1">libgcc-s1</a>;</p>
      </div>
      <div class="buginfo">
        <p>Severity: important</p>
        <p>Tags: patch, wontfix</p>
        <p>Found in version gcc-13/13.2.0-8</p>
        <p>Fixed in version gcc-13/13.2.0-10</p>
        <p><strong>Done:</strong> Matthias Klose &lt;doko@debian.org&gt;</p>
        <p>Bug is archived. No further changes may be made.<p>
      </div>
    </body></html>
    """

    info = parse_bug_page(markup, bug_id="1060001")

    assert info.package == "libgcc-s1"
    assert info.severity == "important"
    assert info.tags == ("patch", "wontfix")
    assert "已归档" in info.status
    assert "Fixed in gcc-13/13.2.0-10" in info.status


def test_parse_bug_page_open_bug_has_no_done() -> None:
    markup = """
    <html><body>
    <h1>Debian Bug report logs - <a href="mailto:1099999@bugs.debian.org">#1099999</a><br>
    dh-elpa: review</h1>
    <div class="buginfo"><p>Severity: normal</p></div></body></html>
    """

    info = parse_bug_page(markup, bug_id="1099999")

    assert info.status == "Open"
    assert info.tags == ()
