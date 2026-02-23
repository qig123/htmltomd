from __future__ import annotations

import sys
from html.parser import HTMLParser
from typing import Dict, List, Optional, Tuple


class Node:
    def __init__(self, tag: str, attrs: Optional[Dict[str, str]] = None, text: str = "") -> None:
        self.tag = tag
        self.attrs = attrs or {}
        self.text = text
        self.children: List[Node] = []
        self.parent: Optional[Node] = None

    def append(self, node: "Node") -> None:
        node.parent = self
        self.children.append(node)


class TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        # Build a minimal DOM tree with a manual stack.
        self.root = Node("document")
        self.stack: List[Node] = [self.root]

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        attrs_dict = {k: (v or "") for k, v in attrs}
        node = Node(tag.lower(), attrs_dict)
        self.stack[-1].append(node)
        self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        attrs_dict = {k: (v or "") for k, v in attrs}
        node = Node(tag.lower(), attrs_dict)
        self.stack[-1].append(node)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data: str) -> None:
        if not data:
            return
        self.stack[-1].append(Node("#text", text=data))

    def handle_comment(self, data: str) -> None:
        return


REMOVE_TAGS = {
    "script",
    "style",
    "noscript",
    "iframe",
    "svg",
    "canvas",
}

REMOVE_KEYWORDS = {
    "nav",
    "navbar",
    "footer",
    "foot",
    "copyright",
    "ad",
    "ads",
    "advert",
    "advertisement",
    "banner",
    "sponsor",
    "promo",
    "recommend",
    "related",
    "readmore",
    "comment",
    "comments",
    "reply",
    "sidebar",
    "social",
    "share",
}

BLOCK_TAGS = {
    "article",
    "main",
    "section",
    "div",
    "p",
    "ul",
    "ol",
    "li",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
    "pre",
    "code",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
}


def read_text(path: str) -> str:
    data = open(path, "rb").read()
    # Best-effort decode for UTF-8 or common Chinese encodings.
    for enc in ("utf-8", "gb18030", "gbk"):
        try:
            return data.decode(enc)
        except Exception:
            continue
    return data.decode("utf-8", errors="ignore")


def is_unwanted(node: Node) -> bool:
    if node.tag in REMOVE_TAGS:
        return True
    if node.tag in {"nav", "footer", "aside"}:
        return True
    # Heuristic: filter nodes by common id/class/role keywords.
    attrs_text = " ".join(
        [
            node.attrs.get("id", ""),
            node.attrs.get("class", ""),
            node.attrs.get("role", ""),
            node.attrs.get("aria-label", ""),
        ]
    ).lower()
    for kw in REMOVE_KEYWORDS:
        if kw in attrs_text:
            return True
    return False


def prune_unwanted(node: Node) -> None:
    # Drop unwanted nodes and empty containers recursively.
    kept: List[Node] = []
    for child in node.children:
        if child.tag != "#text" and is_unwanted(child):
            continue
        if child.tag != "#text":
            prune_unwanted(child)
            if child.tag != "#text" and not child.children and not child.text.strip():
                continue
        kept.append(child)
    node.children = kept


def find_first(node: Node, tag: str) -> Optional[Node]:
    if node.tag == tag:
        return node
    for child in node.children:
        if child.tag == "#text":
            continue
        found = find_first(child, tag)
        if found:
            return found
    return None


def text_len(node: Node, inside_link: bool = False) -> Tuple[int, int]:
    if node.tag == "#text":
        t = " ".join(node.text.split())
        length = len(t)
        return (length, length if inside_link else 0)
    if node.tag in REMOVE_TAGS:
        return (0, 0)
    in_link = inside_link or node.tag == "a"
    total = 0
    link_total = 0
    for child in node.children:
        t_len, l_len = text_len(child, in_link)
        total += t_len
        link_total += l_len
    return (total, link_total)


def choose_main(node: Node) -> Node:
    candidates: List[Node] = []

    def collect(n: Node) -> None:
        if n.tag in {"article", "main", "section", "div", "body"}:
            candidates.append(n)
        for c in n.children:
            if c.tag != "#text":
                collect(c)

    collect(node)
    if not candidates:
        return node
    # Prefer large text blocks with low link density.
    best = candidates[0]
    best_score = -1.0
    for c in candidates:
        total, link_total = text_len(c)
        if total <= 0:
            continue
        link_density = link_total / total if total else 0.0
        score = total * (1.0 - link_density) - link_total * 2.0
        if score > best_score:
            best = c
            best_score = score
    return best


def normalize_ws(text: str) -> str:
    return " ".join(text.split())


def inline_code(text: str) -> str:
    if "`" in text:
        return "``" + text.replace("``", "` `") + "``"
    return "`" + text + "`"


def render_inline(node: Node) -> str:
    # Render inline content for paragraphs, list items, etc.
    if node.tag == "#text":
        return node.text
    if node.tag == "br":
        return "\n"
    if node.tag == "code":
        text = normalize_ws(text_content_raw(node))
        return inline_code(text)
    if node.tag == "img":
        return img_placeholder(node)
    if node.tag == "a":
        text = normalize_ws("".join(render_inline(c) for c in node.children))
        href = node.attrs.get("href", "").strip()
        if href:
            return f"[{text or href}]({href})"
        return text
    return "".join(render_inline(c) for c in node.children)


def text_content_raw(node: Node) -> str:
    if node.tag == "#text":
        return node.text
    return "".join(text_content_raw(c) for c in node.children)


def img_placeholder(node: Node) -> str:
    for key in ("src", "data-src", "data-original", "data-lazy-src"):
        val = node.attrs.get(key, "").strip()
        if val:
            return f"![image]({val})"
    return "![image](placeholder)"


def render_list(node: Node, ordered: bool, indent: int = 0) -> str:
    # Flat list rendering (no nested list handling).
    lines: List[str] = []
    index = 1
    for child in node.children:
        if child.tag != "li":
            continue
        prefix = f"{index}. " if ordered else "- "
        item_text = normalize_ws(render_inline(child))
        if not item_text:
            index += 1
            continue
        line = (" " * indent) + prefix + item_text
        lines.append(line)
        index += 1
    return "\n".join(lines) + "\n\n" if lines else ""


def render_table(node: Node) -> str:
    # Convert table rows to a simple Markdown table.
    rows: List[List[str]] = []

    def extract_row(tr: Node) -> None:
        cells = []
        for c in tr.children:
            if c.tag in {"th", "td"}:
                cell = normalize_ws(render_inline(c))
                cell = cell.replace("|", "\\|")
                cell = cell.replace("\n", " ")
                cells.append(cell)
        if cells:
            rows.append(cells)

    def walk(n: Node) -> None:
        if n.tag == "tr":
            extract_row(n)
            return
        for c in n.children:
            if c.tag != "#text":
                walk(c)

    walk(node)
    if not rows:
        return ""
    col_count = max(len(r) for r in rows)
    rows = [r + [""] * (col_count - len(r)) for r in rows]
    header = rows[0]
    sep = ["---"] * col_count
    out_lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(sep) + " |",
    ]
    for r in rows[1:]:
        out_lines.append("| " + " | ".join(r) + " |")
    return "\n".join(out_lines) + "\n\n"


def render_blocks(node: Node) -> str:
    out = []
    for child in node.children:
        out.append(render_block(child))
    return "".join(out)


def render_block(node: Node) -> str:
    # Render block-level elements into Markdown.
    if node.tag == "#text":
        return ""
    if node.tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
        level = int(node.tag[1])
        text = normalize_ws(render_inline(node))
        return f"{'#' * level} {text}\n\n" if text else ""
    if node.tag == "p":
        text = normalize_ws(render_inline(node))
        return text + "\n\n" if text else ""
    if node.tag == "ul":
        return render_list(node, ordered=False)
    if node.tag == "ol":
        return render_list(node, ordered=True)
    if node.tag == "table":
        return render_table(node)
    if node.tag == "pre":
        text = text_content_raw(node)
        if text.startswith("\n"):
            text = text[1:]
        text = text.rstrip("\n")
        return "```\n" + text + "\n```\n\n"
    if node.tag == "code":
        text = normalize_ws(text_content_raw(node))
        return inline_code(text) + "\n\n" if text else ""
    if node.tag == "img":
        return img_placeholder(node) + "\n\n"
    if node.tag in {"div", "section", "article", "main", "body"}:
        return render_blocks(node)
    if node.tag == "li":
        text = normalize_ws(render_inline(node))
        return text + "\n\n" if text else ""
    return render_blocks(node)


def html_to_markdown(html: str) -> str:
    parser = TreeBuilder()
    parser.feed(html)
    parser.close()
    root = parser.root
    # Remove unwanted sections before extracting main content.
    prune_unwanted(root)
    body = find_first(root, "body") or root
    # Choose the most likely main content container.
    main_node = find_first(body, "article") or find_first(body, "main") or choose_main(body)
    markdown = render_block(main_node)
    return markdown.strip() + "\n"


def main() -> None:
    src = sys.argv[1] if len(sys.argv) > 1 else "example.html"
    out = sys.argv[2] if len(sys.argv) > 2 else "output.md"
    html = read_text(src)
    markdown = html_to_markdown(html)
    with open(out, "w", encoding="utf-8") as f:
        f.write(markdown)
    sys.stdout.write(markdown)


if __name__ == "__main__":
    main()
