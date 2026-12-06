"""A very small HTML tree for reading the game's pages. Standard library only.

The site's pages are fragments with the odd unclosed tag, so the builder is forgiving: void tags never take children,
an end tag closes back to the nearest matching open tag, and a stray end tag is ignored.
"""
import re
from html.parser import HTMLParser

VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'}
# tags that end an open <p>, <li>, <td>, <tr> the way browsers do
AUTO_CLOSE = {'tr': {'tr'}, 'td': {'td', 'th'}, 'th': {'td', 'th'}, 'li': {'li'}, 'option': {'option'}}


class Node:
    __slots__ = ('tag', 'attrs', 'children', 'parent')

    def __init__(self, tag, attrs=None, parent=None):
        self.tag = tag
        self.attrs = attrs or {}
        self.children = []
        self.parent = parent

    # ---- reading
    def get(self, k, default=None):
        return self.attrs.get(k, default)

    @property
    def classes(self):
        return (self.attrs.get('class') or '').split()

    def has_class(self, c):
        return c in self.classes

    def text(self, sep=' '):
        out = []

        def walk(n):
            for c in n.children:
                if isinstance(c, str):
                    out.append(c)
                elif c.tag not in ('script', 'style'):
                    walk(c)
        walk(self)
        return re.sub(r'\s+', ' ', sep.join(out)).strip()

    def iter(self):
        for c in self.children:
            if isinstance(c, Node):
                yield c
                yield from c.iter()

    def find_all(self, tag=None, cls=None, **attrs):
        """Descendants matching a tag name, a class (one of the element's classes) and exact attribute values.
        An attribute value of True means 'has the attribute'; a compiled regex matches the value."""
        for n in self.iter():
            if tag and n.tag != tag:
                continue
            if cls and cls not in n.classes:
                continue
            ok = True
            for k, v in attrs.items():
                k = k.rstrip('_').replace('_', '-') if k.endswith('_') else k.replace('__', '-')
                have = n.attrs.get(k)
                if v is True:
                    ok = have is not None
                elif hasattr(v, 'search'):
                    ok = have is not None and v.search(have) is not None
                else:
                    ok = have == v
                if not ok:
                    break
            if ok:
                yield n

    def find(self, tag=None, cls=None, **attrs):
        return next(self.find_all(tag, cls, **attrs), None)

    def by_id(self, ident):
        return self.find(id=ident)

    def kids(self, tag=None):
        return [c for c in self.children if isinstance(c, Node) and (tag is None or c.tag == tag)]

    def __repr__(self):
        return '<%s %s>' % (self.tag, ' '.join('%s=%r' % kv for kv in list(self.attrs.items())[:3]))


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node('#root')
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        a = {k: (v if v is not None else '') for k, v in attrs}
        closes = AUTO_CLOSE.get(tag)
        if closes:                                     # an open <td> ends when the next <td> starts, and so on
            n = self.cur
            while n is not self.root and n.tag not in ('table', 'tbody', 'thead', 'tfoot', 'ul', 'ol', 'select'):
                if n.tag in closes:
                    self.cur = n.parent
                    break
                n = n.parent
        node = Node(tag, a, self.cur)
        self.cur.children.append(node)
        if tag not in VOID:
            self.cur = node

    def handle_startendtag(self, tag, attrs):
        a = {k: (v if v is not None else '') for k, v in attrs}
        self.cur.children.append(Node(tag, a, self.cur))

    def handle_endtag(self, tag):
        n = self.cur
        while n is not self.root:
            if n.tag == tag:
                self.cur = n.parent
                return
            n = n.parent
        # stray end tag: ignore

    def handle_data(self, data):
        if data:
            self.cur.children.append(data)


def parse(page):
    b = _Builder()
    b.feed(page or '')
    b.close()
    return b.root


def num(s, default=None):
    """'1,234' -> 1234, '$53,600' -> 53600, '18.5%' -> 18.5, '' -> default."""
    if s is None:
        return default
    t = re.sub(r'[^\d.\-]', '', str(s))
    if t in ('', '-', '.', '-.'):
        return default
    try:
        return int(t) if re.fullmatch(r'-?\d+', t) else float(t)
    except ValueError:
        return default
