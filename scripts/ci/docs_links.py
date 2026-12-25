"""Check repository-local references in the before and after Git trees."""

from collections import Counter
from html.parser import HTMLParser
from pathlib import PurePosixPath
import posixpath
import sys
import unicodedata
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt

from changes import git

PARSER = MarkdownIt("commonmark")


class HtmlReferences(HTMLParser):
    def __init__(self):
        super().__init__()
        self.anchors = set()
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"):
            self.anchors.add(attrs["id"])
        if tag == "a" and attrs.get("name"):
            self.anchors.add(attrs["name"])
        attribute = {"a": "href", "img": "src"}.get(tag)
        if attrs.get(attribute):
            self.links.append(attrs[attribute])


def markdown(content):
    links = []
    anchors = set()
    tokens = PARSER.parse(content)
    for index, token in enumerate(tokens):
        if token.type == "heading_open":
            text = "".join(child.content for child in tokens[index + 1].children or []
                           if child.type in {"text", "code_inline"})
            slug = "".join(char for char in text.lower()
                           if char in "-_ " or unicodedata.category(char)[0] in "LMN")
            slug = slug.replace(" ", "-")
            candidate, suffix = slug, 1
            while candidate in anchors:
                candidate = f"{slug}-{suffix}"
                suffix += 1
            anchors.add(candidate)
        for child in [token, *(token.children or [])]:
            target = {"link_open": "href", "image": "src"}.get(child.type)
            if target and child.attrGet(target):
                links.append((child.attrGet(target), (token.map or [0])[0] + 1))
            if child.type in {"html_inline", "html_block"}:
                html = HtmlReferences()
                html.feed(child.content)
                anchors.update(html.anchors)
                links.extend((link, (token.map or [0])[0] + 1) for link in html.links)
    return links, anchors


def repository(tree):
    entries = {}
    for entry in git("ls-tree", "-r", "-t", "-z", tree).split(b"\0"):
        if entry:
            metadata, path = entry.split(b"\t", 1)
            entries[path.decode()] = metadata.decode().split()
    documents = {}
    for path, (mode, _, oid) in entries.items():
        if mode in {"100644", "100755"} and PurePosixPath(path).suffix.lower() == ".md":
            documents[path] = markdown(git("cat-file", "blob", oid).decode("utf-8"))
    return entries, documents


def broken_target(path, link, entries, documents):
    try:
        url = urlsplit(link)
    except ValueError:
        return True
    # Absolute external URLs, including commit-pinned historical evidence, are inert.
    if url.scheme or url.netloc:
        return False
    relative = unquote(url.path)
    if relative:
        target = posixpath.normpath(posixpath.join(posixpath.dirname(path), relative)
                                    if not relative.startswith("/") else relative.lstrip("/"))
    else:
        target = path
    if target != "." and (target not in entries or entries[target][0] in {"120000", "160000"}):
        return True
    fragment = unquote(url.fragment)
    return bool(fragment and target in documents and fragment not in documents[target][1])


def issues(tree):
    entries, documents = repository(tree)
    return [(path, link, line) for path, (links, _) in documents.items()
            for link, line in links if broken_target(path, link, entries, documents)]


def check(base, head):
    # Preserve existing broken references across renames. A reference that
    # worked in the old document is never carried forward as baseline debt.
    renames = {}
    fields = iter(git("diff", "--name-status", "-z", "--find-renames",
                      "--diff-filter=R", base, head, "--").decode().split("\0"))
    for status in fields:
        if status.startswith("R"):
            previous, current = next(fields), next(fields)
            renames[previous] = current
    old = Counter((renames.get(path, path), link) for path, link, _ in issues(base))
    baseline = sum(old.values())
    errors = 0
    for path, link, line in issues(head):
        if old[path, link]:
            old[path, link] -= 1
        else:
            print(f"{path}:{line}: unresolved repository link {link!r}")
            errors += 1
    print(f"Documentation links checked across {base}..{head}. "
          f"Existing failures at base: {baseline}. New failures: {errors}.")
    return bool(errors)


if __name__ == "__main__":
    sys.exit(check(*sys.argv[1:]))
