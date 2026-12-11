import re
from pathlib import Path

import tackdown

HTML = (Path(tackdown.__file__).parent / "web" / "index.html").read_text()


def test_no_external_resources():
    assert not re.search(r'(src|href)\s*=\s*["\']\s*(https?:)?//', HTML) and "@import" not in HTML


def test_no_raw_html_sinks_for_board_text():
    assert "document.write" not in HTML and "eval(" not in HTML
    assert HTML.count("innerHTML") <= 3      # only the Markdown renderer's escaped output and static templates


def test_uses_every_endpoint():
    for path in ("/api/board", "/api/version", "/api/card/", "/api/draft", "/api/submit", "/api/ack"):
        assert path in HTML


def test_api_applies_a_request_timeout():
    start = HTML.index("async function api(")
    body = HTML[start:HTML.index("function errorText", start)]
    assert "signal" in body and "requestSignal()" in body
    helper = HTML[HTML.index("function requestSignal"):start]
    assert "AbortSignal.timeout" in helper and "AbortController" in helper and "setTimeout" in helper


def _function(name):
    start = HTML.index("function " + name + "(")
    end = HTML.find("\nfunction ", start + 1)
    end2 = HTML.find("\nasync function ", start + 1)
    ends = [e for e in (end, end2) if e > 0]
    return HTML[start:min(ends) if ends else len(HTML)]


def test_uses_the_addendum_endpoints():
    assert 'api("PUT", "/api/views"' in HTML
    assert '"/files/"' in HTML


def test_views_row_controls():
    assert 'id="views"' in HTML and 'role="group"' in HTML
    row = _function("renderViews")
    assert '"aria-pressed"' in row and '"data-key": "vsave"' in row and '"vedit:"' in row
    assert "S.viewError" in row and 'role: "alert"' in row
    # one built-in chip per column card type, not stored
    assert "COLUMN_TYPES.map((t) => ({key: \"type:\" + t" in HTML
    for key in ("milestone", "type", "assignee", "label", "text", "epic"):
        assert key + ":" in HTML[HTML.index("const VIEW_KEYS"):HTML.index("\n", HTML.index("const VIEW_KEYS"))]
    assert "out.group = S.group" in _function("currentViewFilters")


def test_view_writes_send_the_whole_list_and_show_the_server_error():
    put = _function("writeViews")
    assert "{views: list}" in put and "S.data.views = r.data.views" in put and "S.viewError = errorText(r)" in put


def test_group_by_control_and_bands():
    assert '<select id="f-group">' in HTML
    for value in ("none", "epic", "milestone"):
        assert '<option value="' + value + '">' in HTML
    assert 'stored(KEY + "group")' in HTML and 'KEY + "bandsCollapsed"' in HTML
    band = _function("band")
    assert '"aria-expanded"' in band and "openOverlay(b.id)" in band
    css = HTML[:HTML.index("</style>")]
    assert re.search(r"\.band-head \{[^}]*position: sticky", css)
    assert re.search(r"\.grouped \.col-head \{[^}]*position: sticky", css)


def test_board_skips_rebuild_when_nothing_changed():
    assert "if (sig === S.boardSig)" in _function("renderBoard")


def test_links_section_rules():
    link = _function("linkEl")
    assert 'kind === "image"' in link and '"missing"' in link
    # file links use the server's href, which is escaped from the value as written
    assert 'l.href.startsWith(PREFIX + "/files/")' in link and "fileHref" not in HTML
    assert "isWebUrl(value)" in link
    assert 'rel: "noopener noreferrer"' in _function("newTab")
    assert "encodeURIComponent" in _function("filesUrl")
    # plain text is set as text, never parsed as HTML; Markdown resolves from the file's directory
    assert 'h("pre", {class: "file-view", text: got.text})' in link
    assert 'md(got.text, "file-view", value.split("/").slice(0, -1))' in link


def test_file_fetch_is_capped_and_errors_are_retried():
    fetch_file = _function("fetchFile")
    assert "const MAX_SHOW_BYTES = 200000;" in HTML
    assert "MAX_SHOW_BYTES" in fetch_file and "requestSignal()" in fetch_file
    assert "getReader()" in fetch_file and "reader.cancel()" in fetch_file
    assert "S.linkText[href].error) delete S.linkText[href]" in _function("toggleLink")


def test_markdown_images_load_only_repository_files():
    inline = _function("inline")
    assert "<img" in inline and "localTarget(url)" in inline and "IMAGE_EXT.test(local[local.length - 1])" in inline
    target = _function("localTarget")
    assert "safeHref(escapedUrl)" in target and "[a-z][a-z0-9+.\\-]*:" in target


def test_relative_markdown_targets_never_keep_dot_segments():
    target = _function("localTarget")
    assert "map(decodeSegment)" in target            # %2e%2e is checked as ..
    assert 'x === "." || x === ".."' in target        # card text: refused
    assert "if (!out.length) return null;" in target  # shown file: may not leave the root
    href = _function("mdHref")
    assert "if (!isRelative(escapedUrl)) return safeHref(escapedUrl);" in href and ": null;" in href


def test_view_edits_are_keyed_by_name():
    for name in ("renameView", "deleteView"):
        body = _function(name)
        assert "findIndex((v) => v.name ===" in body and "return null;" in body
    write = _function("writeViews")
    assert write.index("await loadBoard();") < write.index("change(storedViews())") < write.index('api("PUT", "/api/views"')
    assert '"This view no longer exists."' in write
    assert "startViewEdit(v.name)" in _function("renderViews")


def test_view_writes_drop_older_board_loads_and_block_while_busy():
    put = _function("writeViews")
    assert "S.appliedSeq = ++S.loadSeq;" in put and "if (S.viewEdit === edit) S.viewEdit = null;" in put
    assert "if (seq < S.appliedSeq) return;" in _function("loadBoard")
    row = _function("renderViews")
    assert row.count("disabled: S.viewBusy") == 2
    assert "if (S.viewBusy) return;" in _function("startViewEdit")


def test_every_epic_card_gets_a_band():
    assert 'c.type === "epic" && !seen.has(c.id)' in _function("allEpics")


# -- shared page server (design section 16.4) ---------------------------------------------

def test_requests_and_files_urls_are_under_the_project_prefix():
    assert r'const PREFIX = (location.pathname.match(/^\/p\/[^\/]+/) || [""])[0].replace(/%40/gi, "@");' in HTML
    assert "fetch(PREFIX + path, opts)" in _function("api")
    assert 'return PREFIX + "/files/" + ' in _function("filesUrl")
    # api() and the fetch of a shown link file, whose href linkEl only accepts under PREFIX + "/files/"
    assert HTML.count("fetch(") == 2 and "await fetch(href, " in _function("fetchFile")
    assert "location.origin" not in HTML


def test_storage_keys_carry_the_project_name():
    assert 'const KEY = "tackdown." + PROJECT + ".";' in HTML
    assert "decodeURIComponent(PREFIX.slice(3))" in HTML
    rest = HTML.replace(_function("adoptOldSettings"), "")
    assert re.findall(r'(?:stored|storedList|store)\("', rest) == []   # no fixed key outside the copy
    for name in ("doneCollapsed", "group", "bandsCollapsed", "headlineOpen"):
        assert f'KEY + "{name}"' in HTML


def test_header_shows_the_project_and_links_to_the_list_when_shared():
    assert 'id="projectName"' in HTML
    header = _function("renderHeader")
    assert "d.project.name" in header and "d.project.served > 1" in header
    assert 'setAttribute("href", "/")' in header and 'removeAttribute("href")' in header


def test_old_unprefixed_settings_are_copied_once_to_a_project_with_none():
    adopt = _function("adoptOldSettings")
    assert 'const STORED_SETTINGS = ["doneCollapsed", "group", "bandsCollapsed", "headlineOpen"];' in HTML
    assert "STORED_SETTINGS.some((name) => stored(KEY + name) !== null)) return;" in adopt
    assert 'stored("tackdown." + name)' in adopt and "store(KEY + name, old)" in adopt
    assert "removeItem" not in HTML                                  # old keys stay
    assert HTML.index("adoptOldSettings();") < HTML.index("const S = {")


def test_card_class_is_not_the_pending_panel_class():
    assert ".card.has-pending" in HTML and ".card.pending" not in HTML
    start = HTML.index('h("article", {class: "card')
    assert '" pending"' not in HTML[start:HTML.index("\n", start)]
    assert '" has-pending"' in HTML[start:HTML.index("\n", start)]
