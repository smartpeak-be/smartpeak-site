"""Build the static SmartPeak website into _site/ (Python 3.10+, stdlib only).

Sources:
  site.json              contact details, navigation, redirects
  templates/layout.html  shared page shell (header, footer)
  pages/*.html           hand-written pages, with a meta block (title, path, ...)
  content/pages/*.html   long text pages imported from WordPress, served at /<slug>/
  content/artikels/*.html  articles, served at /artikels/<slug>/
  content/realisaties.json
"""
import html
import json
import math
import os
import re
import shutil
import subprocess
import urllib.request
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).parent
OUT = ROOT / "_site"
SITE = json.loads((ROOT / "site.json").read_text(encoding="utf-8"))
SITE_URL = os.environ.get("SITE_URL", "http://localhost:8000").rstrip("/")
# GitHub reports http:// until the HTTPS certificate exists; canonical URLs must still be https.
if urlparse(SITE_URL).netloc.removeprefix("www.") == urlparse(SITE["domain"]).netloc:
    SITE_URL = SITE["domain"]
BASE_PATH = urlparse(SITE_URL).path.rstrip("/")
IS_LIVE_DOMAIN = SITE_URL in (SITE["domain"], SITE["domain"].replace("://", "://www."))
# Google Analytics 4 with a consent banner (assets/js/consent.js), only on the real domain so the
# test site on github.io never sends visits. Empty id: no banner, no script, nothing loads.
GA4_ID = SITE.get("analytics", {}).get("ga4_id", "").strip()
if GA4_ID and not re.fullmatch(r"G-[A-Z0-9]{4,16}", GA4_ID):
    raise SystemExit(f"site.json analytics.ga4_id is geen GA4-meet-ID (G-…): {GA4_ID!r}")
ANALYTICS_ON = bool(GA4_ID) and IS_LIVE_DOMAIN
IMAGE_SIZES_FILE = ROOT / "content" / "image-sizes.json"
IMAGE_SIZES = json.loads(IMAGE_SIZES_FILE.read_text(encoding="utf-8")) if IMAGE_SIZES_FILE.exists() else {}
TITLE_MAX = 60  # longer titles get cut off in search results
MONTHS = ["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus",
          "september", "oktober", "november", "december"]


def esc(value):
    return html.escape(str(value or ""), quote=True)


def read_entry(path):
    text = path.read_text(encoding="utf-8")
    match = re.match(r"<!--meta\s*(\{.*?\})\s*-->\s*", text, re.S)
    if not match:
        raise ValueError(f"{path} has no <!--meta {{...}} --> block")
    return json.loads(match.group(1)), text[match.end():]


def git_dates():
    """Last commit date per file, for <lastmod> in the sitemap and dateModified in the schema.
    Needs the history (the workflow checks out with fetch-depth 0, without file contents).
    In a shallow clone every file would get the same date, so then there are no dates at all."""
    try:
        if subprocess.run(["git", "rev-parse", "--is-shallow-repository"], cwd=ROOT,
                          capture_output=True, text=True, check=True).stdout.strip() != "false":
            return {}
        log = subprocess.run(["git", "log", "--format=@%cs", "--name-only", "--no-renames", "--", "pages", "content"],
                             cwd=ROOT, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return {}
    dates, current = {}, None
    for line in log.splitlines():
        if line.startswith("@"):
            current = line[1:]
        elif line and current:
            dates.setdefault(line, current)  # newest commit comes first
    return dates


GIT_DATES = git_dates()


def modified_of(meta):
    """When the content last changed: the dates in the meta block and the last commit of the file.
    Articles have no "source" on purpose: they show their date, and the schema must match it."""
    return max(filter(None, [meta.get("modified"), meta.get("published"), meta.get("date"),
                             GIT_DATES.get(meta.get("source", "")), meta.get("newest_listed")]), default=None)


def dutch_date(iso):
    day = date.fromisoformat(iso)
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def load_posts():
    posts = []
    for path in (ROOT / "content" / "artikels").glob("*.html"):
        meta, body = read_entry(path)
        meta.update(slug=path.stem, path=f"/artikels/{path.stem}/", body=body)
        posts.append(meta)
    return sorted(posts, key=lambda p: p["date"], reverse=True)


def img_tag(src, alt="", sizes="(max-width: 760px) 100vw, 720px", eager=False, css_class=""):
    """<img> with the real width/height and, when tools/make_image_variants.py made one,
    a smaller variant in srcset. Only the first image in view should be eager."""
    info = IMAGE_SIZES.get(src, {})
    attrs = [f'src="{esc(src)}"', f'alt="{esc(alt)}"']
    if css_class:
        attrs.insert(0, f'class="{css_class}"')
    if info.get("variant"):
        attrs.append(f'srcset="{esc(info["variant"])} 640w, {esc(src)} {info["width"]}w" sizes="{sizes}"')
    if info:
        attrs.append(f'width="{info["width"]}" height="{info["height"]}"')
    attrs.append('fetchpriority="high"' if eager else 'loading="lazy"')
    attrs.append('decoding="async"')
    return f'<img {" ".join(attrs)}>'


def post_cards(posts, eager_first=False, strip_label=""):
    """Article cards. With strip_label the list becomes a row that scrolls sideways on small screens."""
    cards = []
    for i, post in enumerate(posts):
        image = (img_tag(post["image"], sizes="(max-width: 700px) 100vw, 380px", eager=eager_first and i == 0)
                 if post.get("image") else "")
        cards.append(f'''<li class="post-card">
  <a href="{post["path"]}">{image}<span class="post-card-text">
    <time datetime="{post["date"]}">{dutch_date(post["date"])}</time>
    <strong>{esc(post["title"])}</strong>
    <span>{esc(post["description"])}</span>
  </span></a>
</li>''')
    if strip_label:
        return (f'<div class="post-strip" tabindex="0" role="region" aria-label="{esc(strip_label)}">'
                '<ul class="post-cards">' + "\n".join(cards) + "</ul></div>")
    return '<ul class="post-cards">' + "\n".join(cards) + "</ul>"


HOME_ARTICLES = 6  # newest articles in the carousel on the home page
RELATED_ARTICLES = 6  # articles in "Lees ook" under an article
STOPWORDS = set("""aan als bij dan dat de den der des die dit door een eens en er het hoe hun ik in is je jouw
kan maar met na naar niet nog of om op over per te tot uit van voor wat wie wil zijn zo zou ook meer
moet mijn welk welke waarom wanneer eigen thuisbatterij thuisbatterijen batterij smartpeak""".split())


def linked_slugs(body):
    """Slugs of the articles a body links to, in order of first appearance."""
    seen = []
    for slug in re.findall(r'href="/artikels/([\w-]+)/', body):
        if slug not in seen:
            seen.append(slug)
    return seen


def topic_words(post):
    text = html.unescape(f'{post["title"]} {post["description"]}').lower()
    return {w for w in re.findall(r"[a-zà-ÿ0-9]{4,}", text) if w not in STOPWORDS}


def related_posts(post, posts, limit=RELATED_ARTICLES):
    """Articles to read next, most relevant first: the ones named in "related" in the meta block,
    then the ones the text links to (in reading order), then articles that link here or share
    topic words, newest first on a tie."""
    by_slug = {p["slug"]: p for p in posts}
    picked = []
    for slug in post.get("related", []) + linked_slugs(post["body"]):
        if slug in by_slug and slug != post["slug"] and by_slug[slug] not in picked:
            picked.append(by_slug[slug])
    words = topic_words(post)
    rest = [p for p in posts if p is not post and p not in picked]
    score = {p["slug"]: len(words & topic_words(p)) + 2 * (post["slug"] in linked_slugs(p["body"]))
             for p in rest}
    rest.sort(key=lambda p: (score[p["slug"]], p["date"]), reverse=True)
    return (picked + rest)[:limit]


def related_block(post, posts):
    related = related_posts(post, posts)
    if not related:
        return ""
    return f'''<section class="related-posts" aria-labelledby="lees-ook">
  <div class="wrap">
    <h2 id="lees-ook">Lees ook</h2>
    {post_cards(related, strip_label="Gerelateerde artikels")}
    <p class="more-link"><a class="button button-ghost" href="/artikels/">Alle artikels</a></p>
  </div>
</section>'''


FAQ_FILE = ROOT / "content" / "faq.json"


def load_faq():
    return json.loads(FAQ_FILE.read_text(encoding="utf-8")) if FAQ_FILE.exists() else []


def faq_block(items):
    """Frequently asked questions as <details>, each with a short answer and a link to the full article.
    Pages that use {{faq}} also get FAQPage structured data (see structured_data)."""
    if not items:
        return ""
    rows = []
    for item in items:
        more = (f' <a href="{item["link"]}">{esc(item.get("link_label", "Lees meer"))}</a>'
                if item.get("link") else "")
        rows.append(f'''<details class="faq-item" id="faq-{esc(item["id"])}">
  <summary>{esc(item["vraag"])}</summary>
  <div class="faq-answer"><p>{item["antwoord"]}{more}</p></div>
</details>''')
    return '<div class="faq">' + "\n".join(rows) + "</div>"


def faq_schema(items):
    plain = lambda h: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", h))).strip()
    return {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": item["vraag"],
         "acceptedAnswer": {"@type": "Answer", "text": plain(item["antwoord"])}} for item in items]}


def realisatie_figure(item, eager=False, css="realisatie", sizes="(max-width: 700px) 100vw, 380px", skip_link=""):
    """One installation card. skip_link drops the card's link when it points to the page it is shown on."""
    place = [f'Geplaatst in {item["place"]}'] if item.get("place") else []
    facts = "".join(f"<li>{esc(fact)}</li>" for fact in place + item.get("facts", []))
    image = img_tag(item["image"], item["alt"], sizes=sizes, eager=eager)
    link = (f'<a class="realisatie-link" href="{item["link"]}">{esc(item.get("link_label", "Lees meer"))}</a>'
            if item.get("link") and item["link"] != skip_link else "")
    return f'''<figure class="{css}">
  {image}
  <figcaption>
    <strong>{esc(item["title"])}</strong>
    <span>{esc(item["text"])}</span>
    {f'<ul class="facts">{facts}</ul>' if facts else ""}
    {link}
  </figcaption>
</figure>'''


def realisatie_cards(items, eager_first=False):
    cards = [realisatie_figure(item, eager=eager_first and i == 0,
                               css="realisatie realisatie-wide" if item.get("wide") else "realisatie")
             for i, item in enumerate(items)]
    return '<div class="realisaties">' + "\n".join(cards) + "</div>"


BRAND_STRIP_MAX = 3


def brand_realisaties(items, brand):
    """Up to three installations of one brand for the bottom of its product page.

    Only items with "featured" not false; installations where this brand comes first go first,
    then the order of realisaties.json (newest on top). One card per "setup", so the strip shows
    different set-ups instead of the same one several times. No numbers in the text: it is a
    selection, linking on to the full list."""
    picked, seen = [], set()
    candidates = [(i, item) for i, item in enumerate(items)
                  if brand in item.get("brands", []) and item.get("featured", True)]
    for _, item in sorted(candidates, key=lambda c: (c[1]["brands"][0] != brand, c[0])):
        key = item.get("setup") or item["image"]
        if key in seen:
            continue
        seen.add(key)
        picked.append(item)
        if len(picked) == BRAND_STRIP_MAX:
            break
    if not picked:
        return ""
    info = next((b for b in SITE.get("brands", []) if b["slug"] == brand), {})
    name, page = info.get("name", brand.capitalize()), info.get("path", "")
    sizes = {1: "(max-width: 700px) 100vw, 560px", 2: "(max-width: 700px) 85vw, 580px"}.get(len(picked), "(max-width: 900px) 85vw, 380px")
    cards = "\n".join(f"<li>{realisatie_figure(item, sizes=sizes, skip_link=page)}</li>" for item in picked)
    heading_id = f"realisaties-{brand}"
    # More than one card becomes a horizontal slider on small screens: focusable so it scrolls with the keyboard.
    scroll = f' tabindex="0" role="region" aria-label="Realisaties met {esc(name)}"' if len(picked) > 1 else ""
    return f'''<section class="section section-paper brand-realisaties" aria-labelledby="{heading_id}">
  <div class="wrap">
    <div class="section-head">
      <h2 id="{heading_id}">Uit onze realisaties</h2>
      <p>Een greep uit de installaties met {esc(name)} die we plaatsten.</p>
    </div>
    <div class="realisatie-strip realisatie-strip-{len(picked)}"{scroll}>
      <ul>
{cards}
      </ul>
    </div>
    <p class="more-link"><a href="/realisaties/#installaties">Bekijk alle realisaties</a></p>
  </div>
</section>'''


REVIEWS_QUERY = {"structuredQuery": {
    "from": [{"collectionId": "reviews"}],
    "where": {"compositeFilter": {"op": "AND", "filters": [
        {"fieldFilter": {"field": {"fieldPath": "status"}, "op": "EQUAL", "value": {"stringValue": "published"}}},
        {"fieldFilter": {"field": {"fieldPath": "consentWebsite"}, "op": "EQUAL", "value": {"booleanValue": True}}},
    ]}},
    "limit": 24,
}}


def firestore_value(field):
    kind, value = next(iter(field.items()), (None, None))
    if kind == "mapValue":
        return {k: firestore_value(v) for k, v in (value.get("fields") or {}).items()}
    if kind == "arrayValue":
        return [firestore_value(v) for v in value.get("values", [])]
    if kind in ("integerValue", "doubleValue"):
        return float(value)
    return value


def load_reviews():
    """Published reviews, the same query as the reviews widget. They go into the HTML so search
    engines read them; in the browser the widget swaps in the live list, so a review approved after
    this build shows up at once. Offline or on an error the page simply gets no static reviews.
    REVIEWS_FILE=<runQuery JSON> builds from a saved answer instead (for testing)."""
    try:
        if os.environ.get("REVIEWS_FILE"):
            rows = json.loads(Path(os.environ["REVIEWS_FILE"]).read_text(encoding="utf-8"))
        else:
            request = urllib.request.Request(
                "https://firestore.googleapis.com/v1/projects/smartpeak-projects/databases/(default)/documents:runQuery",
                data=json.dumps(REVIEWS_QUERY).encode(), headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=10) as response:
                rows = json.load(response)
    except Exception as error:  # the site must still build without the reviews
        print(f"Reviews not loaded ({error}); the widget will show them in the browser")
        return []
    reviews = []
    for row in rows:
        fields = (row.get("document") or {}).get("fields")
        if not fields:
            continue
        review = {key: firestore_value(value) for key, value in fields.items()}
        if review.get("shortReview"):
            reviews.append(review)
    return sorted(reviews, key=lambda r: str(r.get("publishedAt") or r.get("createdAt") or ""), reverse=True)


def review_stars(value):
    n = max(1, min(5, round(float(value or 5))))
    return "★" * n + "☆" * (5 - n)


def review_card(review):
    summary = review.get("solutionSummary") if isinstance(review.get("solutionSummary"), dict) else {}
    solution = summary.get("publicLabel") or " · ".join(
        part for part in (
            f'geplaatst omvormvermogen {round(summary["inverterPowerW"])} W' if summary.get("inverterPowerW") else "",
            f'geplaatste opslag {round(summary["storageKwh"], 2):g} kWh' if summary.get("storageKwh") else "",
        ) if part)
    rating = round(float(review.get("rating") or 5))
    return f'''<article class="review-card">
  <p class="review-stars" role="img" aria-label="{rating} op 5 sterren">{review_stars(rating)}</p>
  <blockquote><p>{esc(review["shortReview"])}</p></blockquote>
  {f'<p class="review-solution">{esc(solution)}</p>' if solution else ""}
  <p class="review-name">{esc(review.get("displayName") or "SmartPeak klant")}</p>
  {f'<p class="review-meta">{esc(review["publishedLabel"])}</p>' if review.get("publishedLabel") else ""}
</article>'''


def reviews_block(reviews, limit):
    """Static reviews from the build, with the live widget in a hidden mount next to them.
    assets/js/site.js shows the widget instead as soon as it has loaded the current list."""
    widget = f'<script defer src="{esc(SITE["reviews_widget_url"])}" data-limit="{limit}"></script>'
    if not reviews:
        return f'<div id="smartpeak-reviews" class="reviews-mount"></div>\n{widget}'
    cards = "\n".join(review_card(r) for r in reviews[:limit])
    return (f'<div class="reviews-live">\n<div class="reviews-static">{cards}</div>\n'
            f'<div id="smartpeak-reviews" class="reviews-mount" hidden></div>\n</div>\n{widget}')


def analysis_widget():
    """The verbruiksanalyse wizard from battery-roi-tool, embedded in the page (no keys)."""
    return (f'<div id="smartpeak-analyse" class="analysis-mount"'
            f' data-help-url="/hulp/p1-poort-activeren/#verbruik-downloaden"'
            f' data-privacy-url="/privacyverklaring/" data-email="{esc(SITE["email"])}"'
            f' data-phone="{esc(SITE["phone"])}" data-phone-href="tel:{esc(SITE["phone_href"])}">\n'
            f'<noscript><p>De analyse heeft JavaScript nodig. Je kan ook '
            f'<a href="{esc(SITE["analysis_url"])}" rel="noopener">de analyse op een aparte pagina openen</a> '
            f'of je CSV-bestand mailen naar <a href="mailto:{esc(SITE["email"])}">{esc(SITE["email"])}</a>.</p></noscript>\n'
            f'</div>\n'
            f'<script type="module" src="{esc(SITE["analysis_widget_url"])}"></script>')


def brand_logos():
    """Brands we work with, as logo tiles. Put the official logo of a brand in
    assets/img/merken/<slug>.svg (or .webp/.png); until then the tile shows the name."""
    tiles = []
    for brand in SITE["brands"]:
        logo = next((f"/assets/img/merken/{brand['slug']}{ext}" for ext in (".svg", ".webp", ".png")
                     if (ROOT / "assets" / "img" / "merken" / f"{brand['slug']}{ext}").exists()), None)
        inner = (f'<img src="{logo}" alt="{esc(brand["name"])}" loading="lazy" height="40">'
                 if logo else f'<span>{esc(brand["name"])}</span>')
        tiles.append(f'<li><a href="{brand["path"]}">{inner}</a></li>')
    return '<ul class="brand-logos">' + "".join(tiles) + "</ul>"


def section_cards(entries):
    cards = []
    for meta in sorted(entries, key=lambda m: (m.get("order", 99), m["title"])):
        cards.append(f'''<li class="link-card">
  <a href="{meta["path"]}"><strong>{esc(meta.get("card_title") or meta["title"])}</strong>
  <span>{esc(meta.get("summary") or meta.get("description"))}</span></a>
</li>''')
    return '<ul class="link-cards">' + "\n".join(cards) + "</ul>"


def load_begrippen():
    return {b["slug"]: b for b in json.loads((ROOT / "content" / "begrippen.json").read_text(encoding="utf-8"))}


BEGRIPPEN = load_begrippen()


def begrippen_lijst():
    """The /begrippen/ page: every term with its explanation, each with its own anchor."""
    items = sorted(BEGRIPPEN.values(), key=lambda b: b["term"].lower())
    out = []
    for b in items:
        more = f' <a href="{esc(b["link"])}">Lees meer</a>' if b.get("link") else ""
        out.append(f'<dt id="{esc(b["slug"])}">{esc(b["term"])}</dt>\n<dd>{esc(b["uitleg"])}{more}</dd>')
    return '<dl class="begrippen">\n' + "\n".join(out) + "\n</dl>"


def mark_begrippen(body):
    """Turn <dfn data-begrip="slug">text</dfn> into a term with an explanation that opens on hover,
    focus or tap (see .begrip in site.css and site.js). The explanation comes from content/begrippen.json."""
    count = {}

    def replace(match):
        slug, label = match.group(1), match.group(2)
        if slug not in BEGRIPPEN:
            raise KeyError(f"Unknown begrip {slug!r}: add it to content/begrippen.json")
        count[slug] = count.get(slug, 0) + 1
        tip = f"begrip-{slug}-{count[slug]}"
        return (f'<span class="begrip"><button type="button" class="begrip-term" aria-describedby="{tip}">{label}</button>'
                f'<span class="begrip-uitleg" role="tooltip" id="{tip}">{esc(BEGRIPPEN[slug]["uitleg"])}</span></span>')
    return re.sub(r'<dfn data-begrip="([\w-]+)">(.*?)</dfn>', replace, body)


def tokens(posts, realisaties, sections, reviews):
    section_tokens = {f"list_{name}": section_cards(entries) for name, entries in sections.items()}
    return section_tokens | {
        "analysis_url": esc(SITE["analysis_url"]),
        "analysis_widget": analysis_widget(),
        "brand_logos": brand_logos(),
        "email": esc(SITE["email"]),
        "phone": esc(SITE["phone"]),
        "phone_href": esc(SITE["phone_href"]),
        "article_list": post_cards(posts, eager_first=True),
        "article_list_recent": post_cards(posts[:3]),
        "article_list_home": post_cards(posts[:HOME_ARTICLES], strip_label="Nieuwste artikels"),
        "realisaties": realisatie_cards(realisaties, eager_first=True),
        "faq": faq_block(load_faq()),
        **{f"realisaties_{brand}": brand_realisaties(realisaties, brand)
           for brand in sorted({b for item in realisaties for b in item.get("brands", [])})},
        "realisaties_streek": realisatie_cards([item for item in realisaties if item.get("place")]),
        "reviews": reviews_block(reviews, 9),
        "reviews_short": reviews_block(reviews, 6),
        "cta": (ROOT / "templates" / "post-cta.html").read_text(encoding="utf-8"),
        "begrippen_lijst": begrippen_lijst(),
    }


def fill(body, values):
    def replace(match):
        if match.group(1).startswith("list_") and match.group(1) not in values:
            return section_cards([])
        if match.group(1) not in values:
            raise KeyError(f"Unknown token {{{{{match.group(1)}}}}}")
        return values[match.group(1)]
    return re.sub(r"\{\{\s*(\w+)\s*\}\}", replace, body)


def nav_links(items, current):
    links = []
    for item in items:
        in_section = any(current.startswith(prefix) for prefix in item.get("match", []))
        active = ' aria-current="page"' if item["path"] == current else (' aria-current="true"' if in_section else "")
        links.append(f'<a href="{item["path"]}"{active}>{esc(item["label"])}</a>')
    return "\n".join(links)


def breadcrumbs(meta, titles):
    parts = [p for p in meta["path"].strip("/").split("/") if p]
    trail, path = [("Home", "/")], "/"
    if meta.get("date"):
        trail.append(("Artikels", "/artikels/"))
    for part in parts:
        path += part + "/"
        trail.append((titles.get(path, meta["title"]), path))
    return trail if len(trail) > 2 or meta.get("date") else None


def author_of(meta):
    """Articles and guides are signed by a person, which search engines weigh for expert content.
    The author is set in site.json; an entry can name another one with "author": "<key>"."""
    return SITE["authors"].get(meta.get("author") or SITE.get("default_author"))


def author_schema(meta):
    author = author_of(meta)
    if not author:
        return {"@type": "Organization", "name": SITE["name"]}
    return {"@type": "Person", "name": author["name"], "jobTitle": author["role"],
            "url": SITE_URL + author["url"], "worksFor": {"@id": ORG_ID}}


def author_box(meta):
    author = author_of(meta)
    if not author:
        return ""
    published, modified = meta.get("published"), meta.get("modified")
    updated = (f'<p>Gepubliceerd op <time datetime="{published}">{dutch_date(published)}</time>, '
               f'bijgewerkt op <time datetime="{modified}">{dutch_date(modified)}</time>.</p>'
               if published and modified and modified != published else "")
    return (f'<aside class="author-box wrap-narrow" aria-label="Over de auteur">'
            f'<p><strong>{esc(author["name"])}</strong>, {esc(author["role"][0].lower() + author["role"][1:])}</p>'
            f'<p>{esc(author["bio"])} <a href="{author["url"]}">Meer over SmartPeak</a></p>{updated}</aside>')


ORG_ID = SITE_URL + "/#organisatie"


def organization_schema():
    """SmartPeak as a local business without a shop: an area served, no address or opening hours."""
    return {
        "@context": "https://schema.org", "@type": "LocalBusiness", "@id": ORG_ID, "name": SITE["name"],
        "slogan": SITE["tagline"], "description": SITE["description"],
        "url": SITE_URL + "/", "email": SITE["email"], "telephone": SITE["phone_href"],
        "logo": {"@type": "ImageObject", "url": SITE_URL + "/assets/logo/smartpeak-logo.png"},
        "image": SITE_URL + "/assets/img/site/og-smartpeak.jpg",
        "areaServed": [*({"@type": "City", "name": city} for city in SITE["cities"]),
                       {"@type": "AdministrativeArea", "name": "Oost-Vlaanderen"},
                       {"@type": "AdministrativeArea", "name": "Vlaanderen"}],
        "knowsAbout": SITE["knows_about"],
        "sameAs": [s["url"] for s in SITE["social"]],
    }


def structured_data(meta, titles):
    data = [organization_schema()]
    image = SITE_URL + (meta.get("image") or share_image(meta)[0])
    if meta["path"] == "/":
        # The site name Google shows above the result comes from this WebSite entry.
        data.append({"@context": "https://schema.org", "@type": "WebSite", "@id": SITE_URL + "/#website",
                     "name": SITE["name"], "alternateName": SITE["domain"].split("://")[1],
                     "url": SITE_URL + "/", "inLanguage": "nl-BE", "publisher": {"@id": ORG_ID}})
    if meta.get("date") or meta.get("schema_type") == "Article":
        data.append({
            "@context": "https://schema.org", "@type": "BlogPosting" if meta.get("date") else "Article",
            "headline": meta["title"], "description": meta.get("description"), "image": image,
            "datePublished": meta.get("date") or meta.get("published"), "dateModified": modified_of(meta),
            "inLanguage": "nl-BE", "author": author_schema(meta), "publisher": {"@id": ORG_ID},
            "mainEntityOfPage": SITE_URL + meta["path"],
        })
    if meta.get("faq"):
        data.append(faq_schema(load_faq()))
    trail = breadcrumbs(meta, titles)
    if trail:
        data.append({
            "@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": name,
                                 "item": SITE_URL + path} for i, (name, path) in enumerate(trail)],
        })
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def page_title(meta):
    """Add the brand to the title when it still fits in a search result."""
    with_brand = f'{meta["title"]} | {SITE["name"]}'
    if meta["path"] == "/" or len(with_brand) > TITLE_MAX:
        return meta["title"]
    return with_brand


def share_image(meta):
    """Link-preview image: a JPEG made for it when there is one (not every platform shows WebP)."""
    if meta.get("slug") and (ROOT / "assets" / "img" / "og" / f'{meta["slug"]}.jpg').exists():
        return f'/assets/img/og/{meta["slug"]}.jpg', meta.get("image_alt") or meta["title"]
    return "/assets/img/site/og-smartpeak.jpg", "SmartPeak, slim omgaan met jouw energie"


def preconnects(body):
    """Open connections early to the services a widget on this page will call."""
    origins = []
    if "smartpeak-reviews" in body or "smartpeak-analyse" in body:
        origins += ["https://smartpeak-be.github.io", "https://firestore.googleapis.com"]
    return "\n".join(f'<link rel="preconnect" href="{o}" crossorigin>' for o in origins)


def scrollable_tables(body):
    """Wide tables scroll inside a focusable region, so keyboard users can scroll them too.
    The region is named after the table caption or the heading above it, and kept unique."""
    used = {}

    def wrap(match):
        caption = re.search(r"<caption[^>]*>(.*?)</caption>", match.group(0), re.S)
        headings = re.findall(r"<h[2-4][^>]*>(.*?)</h[2-4]>", body[:match.start()], re.S)
        source = caption.group(1) if caption else (headings[-1] if headings else "")
        label = "Tabel: " + html.unescape(re.sub(r"<[^>]+>", "", source)).strip() if source else "Tabel"
        used[label] = used.get(label, 0) + 1
        if used[label] > 1:
            label += f" ({used[label]})"
        return f'<div class="table-scroll" role="region" tabindex="0" aria-label="{esc(label)}">{match.group(0)}</div>'
    return re.sub(r"<table\b.*?</table>", wrap, body, flags=re.S)


def enhance_images(body):
    """Hand-written <img> tags get the real size and the small variant too."""
    def fix(match):
        tag = match.group(0)
        src = re.search(r'src="([^"]+)"', tag)
        info = IMAGE_SIZES.get(src.group(1) if src else "", {})
        if not info:
            return tag
        extra = []
        if info.get("variant") and "srcset=" not in tag:
            in_shot = body[max(0, match.start() - 40):match.start()].endswith('<figure class="product-shot">')
            sizes = "(max-width: 640px) 320px, 300px" if in_shot else "(max-width: 760px) 100vw, 720px"
            extra.append(f'srcset="{esc(info["variant"])} 640w, {esc(src.group(1))} {info["width"]}w" sizes="{sizes}"')
        if "width=" not in tag:
            extra.append(f'width="{info["width"]}" height="{info["height"]}"')
        return tag[:-1].rstrip("/ ") + (" " + " ".join(extra) if extra else "") + ">"
    return re.sub(r"<img\b[^>]*>", fix, body)


def analytics_head():
    if not ANALYTICS_ON:
        return ""
    return f'<script defer src="/assets/js/consent.js" data-ga="{esc(GA4_ID)}" data-policy="/cookies/"></script>'


def cookie_settings_button():
    if not ANALYTICS_ON:
        return ""
    return '<button type="button" class="link-button" data-cookie-settings hidden>Cookie-instellingen</button>'


def render(meta, body, titles):
    layout = (ROOT / "templates" / "layout.html").read_text(encoding="utf-8")
    title = page_title(meta)
    image, image_alt = share_image(meta)
    body = enhance_images(scrollable_tables(mark_begrippen(body)))
    noindex = not IS_LIVE_DOMAIN or meta["path"] == "/404/"
    page = fill(layout, {
        "title": esc(title),
        "description": esc(meta.get("description")),
        "canonical": esc(SITE_URL + meta["path"]),
        "og_image": esc(SITE_URL + image),
        "og_image_alt": esc(image_alt),
        "site_name": esc(SITE["name"]),
        "head_extra": preconnects(body) + analytics_head(),
        "cookie_settings": cookie_settings_button(),
        "og_type": "article" if meta.get("date") else "website",
        "robots": "noindex, nofollow" if noindex else "index, follow, max-image-preview:large, max-snippet:-1",
        "structured_data": structured_data(meta, titles),
        "nav": nav_links(SITE["nav"], meta["path"]),
        "footer_nav": nav_links(SITE["nav"] + SITE["footer_nav"], meta["path"]),
        "social": nav_links([{"label": s["label"], "path": s["url"]} for s in SITE["social"]], ""),
        "entities": " en ".join(f'{esc(e["name"])} ({esc(e["number"])})' for e in SITE["entities"]),
        "email": esc(SITE["email"]),
        "phone": esc(SITE["phone"]),
        "phone_href": esc(SITE["phone_href"]),
        "year": str(date.today().year),
        "body_class": esc(meta.get("body_class", "")),
        "content": body,
    })
    return with_base_path(page)


def with_base_path(page):
    """Prefix root-relative links so the site also works under /<repo>/ on github.io."""
    if not BASE_PATH:
        return page
    page = re.sub(r'((?:href|src|action|data-[\w-]+-url)=")/(?!/)', rf"\1{BASE_PATH}/", page)
    return re.sub(r'srcset="([^"]*)"',
                  lambda m: 'srcset="' + re.sub(r'(^|, )/(?!/)', rf"\1{BASE_PATH}/", m.group(1)) + '"', page)


def article(meta, body, kicker=""):
    image = (img_tag(meta["image"], meta.get("image_alt", ""), eager=True, css_class="article-image")
             if meta.get("image") else "")
    return f'''<article class="article">
  <header class="article-head wrap-narrow">
    {kicker}
    <h1>{esc(meta["title"])}</h1>
  </header>
  {f'<div class="wrap-narrow">{image}</div>' if image else ""}
  <div class="prose wrap-narrow">
{body}
  </div>
</article>'''


READ_WPM = 200  # words per minute for an informative Dutch text, on the slow side on purpose
CLOCK = ('<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor" '
         'stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>')


def read_time(body):
    """Reading time of a page body: running text without the sources list, scripts and drawings,
    at READ_WPM, rounded up to whole minutes."""
    text = re.split(r'<h[23][^>]*>\s*Bronnen\s*</h[23]>', body)[0]
    text = re.sub(r'<(script|style|svg)\b.*?</\1>', " ", text, flags=re.S)
    words = len(re.findall(r"\w+", html.unescape(re.sub(r"<[^>]+>", " ", text))))
    minutes = max(1, math.ceil(words / READ_WPM))
    return f'<span class="read-time">{CLOCK}{minutes} min leestijd</span>'


def post_page(post, cta, posts):
    modified = post.get("modified")
    updated = (f', bijgewerkt op <time datetime="{modified}">{dutch_date(modified)}</time>'
               if modified and modified != post["date"] else "")
    kicker = (f'<p class="article-meta"><a href="/artikels/">Artikels</a> <span aria-hidden="true">/</span> '
              f'<time datetime="{post["date"]}">{dutch_date(post["date"])}</time>{updated}'
              + (f' <span aria-hidden="true">/</span> door {esc(author_of(post)["name"])}' if author_of(post) else "")
              + f' <span aria-hidden="true">/</span> {read_time(post["body"])}</p>')
    return article(post, post["body"], kicker) + author_box(post) + related_block(post, posts) + cta


def redirect_page(target):
    url = esc(BASE_PATH + target)
    return (f'<!doctype html><html lang="nl"><head><meta charset="utf-8">'
            f'<title>Doorverwijzing | {SITE["name"]}</title>'
            f'<link rel="canonical" href="{esc(SITE_URL + target)}">'
            f'<meta http-equiv="refresh" content="0; url={url}"></head>'
            f'<body><p>Deze pagina is verhuisd naar <a href="{url}">{url}</a>.</p></body></html>')


def minify_css(css):
    """Drop comments and whitespace. Spaces around ':' stay: they can be part of a selector."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"\s+", " ", css)
    css = re.sub(r"\s*([{};,>])\s*", r"\1", css)
    return css.replace(";}", "}").strip() + "\n"


def write_page(path, document):
    target = OUT / path.strip("/") / "index.html" if path != "/" else OUT / "index.html"
    if target.exists():
        raise ValueError(f"Two pages want {path}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(document, encoding="utf-8")


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    shutil.copytree(ROOT / "assets", OUT / "assets")
    css = OUT / "assets" / "css" / "site.css"
    css.write_text(minify_css(css.read_text(encoding="utf-8")), encoding="utf-8")

    posts = load_posts()
    realisaties = json.loads((ROOT / "content" / "realisaties.json").read_text(encoding="utf-8"))
    pages = []
    for source in sorted((ROOT / "pages").rglob("*.html")):
        meta, body = read_entry(source)
        meta["source"] = str(source.relative_to(ROOT))
        pages.append((meta, body))
    long_pages = []
    for source in sorted((ROOT / "content" / "pages").glob("*.html")):
        meta, body = read_entry(source)
        meta.update(path=f"/{source.stem}/", source=str(source.relative_to(ROOT)))
        long_pages.append((meta, body))

    sections = {}
    for meta, _ in pages + long_pages:
        if meta.get("section"):
            sections.setdefault(meta["section"], []).append(meta)
    titles = {meta["path"]: meta.get("card_title") or meta["title"] for meta, _ in pages + long_pages}
    values = tokens(posts, realisaties, sections, load_reviews())
    cta = fill((ROOT / "templates" / "post-cta.html").read_text(encoding="utf-8"), values)
    paths = []

    newest_post = max((p.get("modified") or p["date"] for p in posts), default=None)
    for meta, body in pages:
        if "{{article_list" in body:  # overview pages change whenever an article does
            meta["newest_listed"] = newest_post
        if "{{faq}}" in body:
            meta["faq"] = True
        body = fill(body, values)
        if meta.get("schema_type") == "Article" or meta.get("section") == "hulp":  # guides, customer cases
            minutes = read_time(body.replace(cta, ""))
            body = re.sub(r'(<p class="article-meta">.*?)</p>',
                          lambda m: f'{m.group(1)} <span aria-hidden="true">/</span> {minutes}</p>', body, count=1, flags=re.S)
        if meta.get("schema_type") == "Article":  # guides: show the author named in the schema
            body = body.replace(cta, author_box(meta) + cta, 1) if cta in body else body + author_box(meta)
        document = render(meta, body, titles)
        if meta["path"] == "/404/":
            (OUT / "404.html").write_text(document, encoding="utf-8")
            continue
        write_page(meta["path"], document)
        paths.append(meta["path"])

    for meta, body in long_pages:
        with_cta = meta.get("cta", True)
        write_page(meta["path"], render(meta, article(meta, fill(body, values)) + (cta if with_cta else ""), titles))
        paths.append(meta["path"])

    for post in posts:
        write_page(post["path"], render(post, post_page(post, cta, posts), titles))
        paths.append(post["path"])

    redirects = dict(SITE["redirects"])
    redirects.update({p["legacy_path"]: p["path"] for p in posts if p.get("legacy_path")})
    for old, new in redirects.items():
        write_page(old, redirect_page(new))

    (OUT / ".nojekyll").touch()
    # AI crawlers that only collect training data are refused; search and user-triggered AI bots
    # (OAI-SearchBot, ChatGPT-User, Claude-SearchBot, PerplexityBot ...) stay allowed so the site
    # can still be cited in AI answers. Google-Extended does not affect Google Search.
    training_bots = ["GPTBot", "ClaudeBot", "Google-Extended", "Applebot-Extended",
                     "meta-externalagent", "CCBot", "Bytespider"]
    robots = ("".join(f"User-agent: {bot}\n" for bot in training_bots) + "Disallow: /\n\n"
              f"User-agent: *\nAllow: /\n\nSitemap: {SITE_URL}/sitemap.xml\n") if IS_LIVE_DOMAIN \
        else "User-agent: *\nDisallow: /\n"
    (OUT / "robots.txt").write_text(robots, encoding="utf-8")
    lastmod = {meta["path"]: modified_of(meta) for meta, _ in pages + long_pages}
    lastmod.update({p["path"]: p.get("modified") or p["date"] for p in posts})
    lastmod = {path: day for path, day in lastmod.items() if day}
    if IS_LIVE_DOMAIN and SITE.get("indexnow_key"):
        # IndexNow (Bing, Yandex, Seznam ...): the key file proves the site is ours. Not a secret.
        (OUT / f'{SITE["indexnow_key"]}.txt').write_text(SITE["indexnow_key"], encoding="utf-8")
    urls = "".join(f"<url><loc>{esc(SITE_URL + p)}</loc>"
                   + (f"<lastmod>{lastmod[p]}</lastmod>" if p in lastmod else "") + "</url>" for p in paths)
    (OUT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n',
        encoding="utf-8")
    print(f"Built {len(paths)} pages and {len(redirects)} redirects for {SITE_URL}")


if __name__ == "__main__":
    main()
