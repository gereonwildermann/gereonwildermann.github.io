"""Generate a LaTeX CV (moderncv, classic style) from the website's HTML pages.

The website is the single source of truth: this script reads

  * index.html     - research interests (second bio paragraph)
  * cv.html        - name, title, social links, education, experience
  * contact.html   - email address
  * research.html  - journal papers, conference papers, talks
  * teaching.html  - teaching experience, thesis supervision

and writes files/cv.tex. Compile it with  latexmk -pdf cv.tex  inside files/
(the GitHub Action .github/workflows/build-cv.yml does this on every push that
changes one of the pages and commits files/cv.pdf).

Usage:
  python tools/cv_generator.py          # write files/cv.tex
  python tools/cv_generator.py --pdf    # ... and compile it (needs latexmk)

Uses only the Python standard library. If you change the HTML structure of a
section (class names such as "education-item" or "paper-item"), update the
matching parse_* function below.
"""

import argparse
import re
import shutil
import subprocess
import sys
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "files"
OUT_TEX = OUT_DIR / "cv.tex"
HOMEPAGE = "gereonwildermann.github.io"

# Logos on the website stand for institutions; "KIT Logo" -> full name.
INSTITUTIONS = {"KIT": "Karlsruhe Institute of Technology"}


# --------------------------------------------------------------------------
# Minimal DOM built on html.parser
# --------------------------------------------------------------------------
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "source", "track", "wbr"}


class Node:
    def __init__(self, tag, attrs=None, parent=None):
        self.tag = tag
        self.attrs = dict(attrs or {})
        self.children = []
        self.parent = parent

    @property
    def classes(self):
        return (self.attrs.get("class") or "").split()

    def iter(self):
        for c in self.children:
            if isinstance(c, Node):
                yield c
                yield from c.iter()

    def find_all(self, tag=None, cls=None, id=None):
        return [n for n in self.iter()
                if (tag is None or n.tag == tag)
                and (cls is None or cls in n.classes)
                and (id is None or n.attrs.get("id") == id)]

    def find(self, tag=None, cls=None, id=None):
        found = self.find_all(tag, cls, id)
        return found[0] if found else None

    def child_elements(self, tag=None):
        return [c for c in self.children
                if isinstance(c, Node) and (tag is None or c.tag == tag)]

    def text(self):
        parts = []
        for c in self.children:
            parts.append(c if isinstance(c, str) else c.text())
        return clean("".join(parts))


class TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root")
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs, self.cur)
        self.cur.children.append(node)
        if tag not in VOID:
            self.cur = node

    def handle_startendtag(self, tag, attrs):
        self.cur.children.append(Node(tag, attrs, self.cur))

    def handle_endtag(self, tag):
        n = self.cur
        while n is not self.root and n.tag != tag:
            n = n.parent
        if n is not self.root:
            self.cur = n.parent

    def handle_data(self, data):
        self.cur.children.append(data)

    # Commented-out HTML (e.g. hidden sections) is ignored on purpose.
    def handle_comment(self, data):
        pass


def load(name):
    builder = TreeBuilder()
    builder.feed((ROOT / name).read_text(encoding="utf-8"))
    return builder.root


def clean(s):
    return re.sub(r"\s+", " ", s).strip()


# --------------------------------------------------------------------------
# HTML -> LaTeX
# --------------------------------------------------------------------------
_ESC = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$",
        "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}",
        "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}


def esc(s):
    s = "".join(_ESC.get(ch, ch) for ch in s)
    s = re.sub(r'"([^"]*)"', r"``\1''", s)
    s = s.replace("–", "--").replace("—", "---").replace(" ", "~")
    return s


def esc_url(url):
    return url.replace("\\", "/").replace("%", r"\%").replace("#", r"\#")


def tex(node, links=True):
    """Convert an element's inline content to LaTeX (bold, italics, links)."""
    out = []
    for c in node.children:
        if isinstance(c, str):
            out.append(esc(c))
            continue
        inner = tex(c, links)
        if c.tag in ("b", "strong"):
            out.append(r"\textbf{" + inner + "}")
        elif c.tag in ("em", "i") and not c.classes:
            out.append(r"\emph{" + inner + "}")
        elif c.tag == "a" and links and c.attrs.get("href", "").startswith("http"):
            out.append(r"\href{" + esc_url(c.attrs["href"]) + "}{" + inner + "}")
        elif c.tag == "br":
            out.append(" ")
        elif c.tag in ("i", "span", "img") and c.attrs.get("aria-hidden") == "true":
            continue  # icons
        else:
            out.append(inner)
    return clean("".join(out))


def period(s):
    """'2024 – Present' -> '2024--present'."""
    s = clean(s).replace("Present", "present")
    return esc(re.sub(r"\s*[–—-]\s*", "–", s))


def institution_from_logo(item):
    img = item.find("img")
    alt = (img.attrs.get("alt", "") if img else "").replace("Logo", "").strip()
    return INSTITUTIONS.get(alt, alt)


def short_date(ddmmyyyy):
    try:
        return datetime.strptime(ddmmyyyy.strip(), "%d.%m.%Y").strftime("%b %Y")
    except ValueError:
        return ddmmyyyy


# --------------------------------------------------------------------------
# Parsers, one per website section
# --------------------------------------------------------------------------
def parse_personal(cv, contact, index):
    side = cv.find("aside", cls="sidebar")
    name = side.find("h1").text()
    first, _, last = name.rpartition(" ")
    socials = {}
    for a in side.find("div", cls="social-links").find_all("a"):
        href = a.attrs["href"].rstrip("/")
        if "orcid.org" in href:
            socials["orcid"] = href.rsplit("/", 1)[-1]
        elif "github.com" in href:
            socials["github"] = href.rsplit("/", 1)[-1]
        # Other profiles (LinkedIn, ResearchGate, Scholar, ...), the postal
        # address, phone number and photo are deliberately left out of the CV.

    email = None
    for a in contact.find("main").find_all("a"):
        href = a.attrs.get("href", "")
        if href.startswith("mailto:"):
            email = href[7:]

    interests = None
    bio = index.find("div", cls="bio")
    if bio:
        for p in bio.child_elements("p"):
            if "research interests" in p.text().lower():
                interests = tex(p, links=False)

    return {
        "first": first, "last": last,
        "title": side.find("p", cls="title").text(),
        "email": email, "socials": socials, "interests": interests,
    }


def parse_education(cv):
    return [{
        "period": period(it.find(cls="education-period").text()),
        "degree": tex(it.find(cls="education-degree")),
        "institution": tex(it.find(cls="education-institution")),
    } for it in cv.find_all(cls="education-item")]


def parse_experience(cv):
    items = []
    for it in cv.find_all(cls="experience-item"):
        desc = it.find(cls="experience-description")
        items.append({
            "period": period(it.find(cls="experience-period").text()),
            "title": tex(it.find(cls="experience-title")),
            "organization": tex(it.find(cls="experience-organization")),
            "description": tex(desc) if desc else "",
        })
    return items


def parse_papers(research, section_id):
    sec = research.find("section", id=section_id)
    if not sec:
        return []
    papers = []
    for it in sec.find_all("li", cls="paper-item"):
        content = it.find(cls="paper-content")
        title_node = content.find("strong")
        authors = next((s for s in content.child_elements("span") if not s.classes), None)
        venue = content.find("em")
        doi = content.find(cls="paper-doi")
        doi_link = doi.find("a") if doi else None
        venue_text = venue.text() if venue else ""
        m = re.search(r"(\d{4})\s*$", venue_text)
        papers.append({
            "year": m.group(1) if m else "",
            "title": tex(title_node),
            "authors": tex(authors) if authors else "",
            "venue": tex(venue) if venue else "",
            "doi": (doi_link.text(), doi_link.attrs["href"]) if doi_link else None,
        })
    return papers


def parse_talks(research):
    sec = research.find("section", id="talks_presentations")
    if not sec:
        return []
    talks = []
    for it in sec.find_all("li", cls="event-item"):
        content = it.find(cls="event-content")
        event = next((s for s in content.child_elements("span")), None)
        meta = [s.text() for s in content.find(cls="event-meta").child_elements("span")]
        talks.append({
            "title": tex(content.find("strong")),
            "event": tex(event) if event else "",
            "location": esc(meta[0]) if meta else "",
            "date": esc(short_date(meta[1])) if len(meta) > 1 else "",
        })
    return talks


def parse_teaching(teaching):
    items = []
    for it in teaching.find_all(cls="teaching-item"):
        desc = it.find(cls="teaching-description")
        role_node = desc.find("em") if desc else None
        role = role_node.text() if role_node else ""
        # description text without the role line
        body = Node("p")
        if desc:
            body.children = [c for c in desc.children if c is not role_node]
        items.append({
            # "Winter Term 2024/25–2025/26" -> "WS 24/25–25/26" (fits the date column)
            "period": esc(re.sub(r"\b20(\d\d/\d\d)", r"\1",
                                 it.find(cls="teaching-period").text()
                                 .replace("Summer Term", "SS").replace("Winter Term", "WS"))),
            "title": tex(it.find(cls="teaching-title")),
            "role": esc(role),
            "institution": esc(institution_from_logo(it)),
            "description": tex(body),
        })
    return items


def parse_supervision(teaching):
    sec = teaching.find("section", id="supervision")
    if not sec:
        return []
    items = []
    for li in sec.find_all("li"):
        head = li.find("strong")
        head_text = head.text() if head else ""
        m = re.match(r"(.*?)\s*\((\d{4})\)", head_text)
        kind, year = (m.group(1), m.group(2)) if m else (head_text, "")
        rest = Node("li")
        rest.children = [c for c in li.children if c is not head]
        items.append({"year": year, "kind": esc(kind), "text": tex(rest)})
    return items


# --------------------------------------------------------------------------
# LaTeX document
# --------------------------------------------------------------------------
def build(p, edu, exp, journal, conference, talks, teach, sup):
    L = []
    w = L.append
    w("% !TeX program = pdflatex")
    w("% AUTO-GENERATED by tools/cv_generator.py from the website's HTML pages.")
    w("% Do not edit by hand -- edit the website and re-run the script.")
    w(r"\documentclass[11pt,a4paper,sans]{moderncv}")
    w(r"\moderncvstyle{classic}")
    w(r"\moderncvcolor{green}")
    w(r"\definecolor{color1}{HTML}{0D7377}  % website accent colour")
    w(r"\usepackage[utf8]{inputenc}")
    w(r"\usepackage[T1]{fontenc}")
    w(r"\usepackage[scale=0.8]{geometry}")
    w(r"\setlength{\hintscolumnwidth}{3.2cm}")
    w(r"\usepackage{needspace}")
    w(r"\pretocmd{\section}{\needspace{6\baselineskip}}{}{}  % no orphaned headings")
    w("")
    w(r"\name{%s}{%s}" % (esc(p["first"]), esc(p["last"])))
    w(r"\title{%s}" % esc(p["title"]))
    if p["email"]:
        w(r"\email{%s}" % esc(p["email"]))
    w(r"\homepage{%s}" % HOMEPAGE)
    for key, value in p["socials"].items():
        w(r"\social[%s]{%s}" % (key, esc(value)))
    w("")
    w(r"\begin{document}")
    w(r"\makecvtitle")
    w("")

    if p["interests"]:
        w(r"\section{Research Interests}")
        w(r"\cvitem{}{%s}" % p["interests"])
        w("")
    if edu:
        w(r"\section{Education}")
        for e in edu:
            w(r"\cventry{%s}{%s}{%s}{}{}{}" % (e["period"], e["degree"], e["institution"]))
        w("")
    if exp:
        w(r"\section{Professional Experience}")
        for e in exp:
            w(r"\cventry{%s}{%s}{%s}{}{}{%s}" % (
                e["period"], e["title"], e["organization"], e["description"]))
        w("")

    def papers(heading, items):
        if not items:
            return
        w(r"\subsection{%s}" % heading)
        for x in items:
            line = r"%s. \textbf{%s}. %s." % (x["authors"], x["title"], x["venue"])
            if x["doi"]:
                line += r" DOI: \href{%s}{%s}" % (esc_url(x["doi"][1]), esc(x["doi"][0]))
            w(r"\cvitem{%s}{%s}" % (x["year"], line))

    if journal or conference:
        w(r"\section{Publications}")
        papers("Journal Papers", journal)
        papers("Conference Papers", conference)
        w("")
    if talks:
        w(r"\section{Talks and Presentations}")
        for t in talks:
            w(r"\cvitem{%s}{\textbf{%s}\newline \emph{%s}, %s}" % (
                t["date"], t["title"], t["event"], t["location"]))
        w("")
    if teach:
        w(r"\section{Teaching Experience}")
        for t in teach:
            w(r"\cventry{%s}{%s}{%s}{%s}{}{%s}" % (
                t["period"], t["title"], t["role"], t["institution"], t["description"]))
        w("")
    if sup:
        w(r"\section{Thesis Supervision}")
        for s in sup:
            w(r"\cvitem{%s}{%s: %s}" % (s["year"], s["kind"], s["text"]))
        w("")

    w(r"\end{document}")
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pdf", action="store_true", help="also compile with latexmk")
    args = ap.parse_args()

    cv, contact, index = load("cv.html"), load("contact.html"), load("index.html")
    research, teaching = load("research.html"), load("teaching.html")
    doc = build(
        parse_personal(cv, contact, index),
        parse_education(cv), parse_experience(cv),
        parse_papers(research, "journal_papers"),
        parse_papers(research, "conference_papers"),
        parse_talks(research),
        parse_teaching(teaching), parse_supervision(teaching),
    )
    OUT_DIR.mkdir(exist_ok=True)
    OUT_TEX.write_text(doc, encoding="utf-8", newline="\n")
    print(f"Wrote {OUT_TEX.relative_to(ROOT)}")

    if args.pdf:
        if not shutil.which("latexmk"):
            sys.exit("latexmk not found - install a TeX distribution or let the GitHub Action build the PDF.")
        subprocess.run(["latexmk", "-pdf", "-interaction=nonstopmode", "cv.tex"],
                       cwd=OUT_DIR, check=True)
        subprocess.run(["latexmk", "-c", "cv.tex"], cwd=OUT_DIR, check=True)
        print(f"Wrote {(OUT_DIR / 'cv.pdf').relative_to(ROOT)}")


if __name__ == "__main__":
    main()
