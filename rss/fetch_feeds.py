#!/usr/bin/env python3
"""Récupère les flux RSS de /rss et écrit feeds.json (onglets → flux → titres).

Lancé par la GitHub Action .github/workflows/rss.yml toutes les 20 min ; le JSON est poussé sur
la branche `rss-data` (pas sur main) et lu par rss/index.html via
raw.githubusercontent.com. Les sites d'actu n'envoient pas d'en-tête CORS :
le navigateur ne peut pas lire leurs flux directement, d'où ce relais.

Pour ajouter un flux : une ligne dans TABS. Usage : fetch_feeds.py [sortie.json]
"""
import html
import json
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import xml.etree.ElementTree as ET

N = 20  # titres par flux

# (onglet, [(nom, site, url du flux, suffixe à retirer des titres)])
TABS = [
    ("Actu", [
        ("France Info", "https://www.francetvinfo.fr", "https://www.francetvinfo.fr/titres.rss", ""),
        ("Le Monde", "https://www.lemonde.fr", "https://www.lemonde.fr/rss/une.xml", ""),
        ("Mediapart", "https://www.mediapart.fr", "https://www.mediapart.fr/articles/feed", ""),
        ("Libération", "https://www.liberation.fr", "https://www.liberation.fr/arc/outboundfeeds/rss-all/?outputType=xml", ""),
        ("Le Figaro", "https://www.lefigaro.fr", "https://www.lefigaro.fr/rss/figaro_actualites.xml", ""),
        ("Courrier international", "https://www.courrierinternational.com", "https://www.courrierinternational.com/feed/all/rss.xml", ""),
        ("New York Times", "https://www.nytimes.com", "https://rss.nytimes.com/services/xml/rss/nyt/HomePage.xml", ""),
        ("BBC News", "https://www.bbc.com/news", "https://feeds.bbci.co.uk/news/world/rss.xml", ""),
        # le flux du Guardian refuse les requêtes automatiques : on passe par Google Actualités
        ("The Guardian", "https://www.theguardian.com/international",
         "https://news.google.com/rss/search?q=site:theguardian.com/world&hl=en-GB&gl=GB&ceid=GB:en",
         " - The Guardian"),
        ("Le Monde diplomatique", "https://www.monde-diplomatique.fr", "https://www.monde-diplomatique.fr/rss/", ""),
        ("Le Grand Continent", "https://legrandcontinent.eu/fr/", "https://legrandcontinent.eu/fr/feed/", ""),
    ]),
    ("Éducation", [
        ("Le Café pédagogique", "https://www.cafepedagogique.net", "https://www.cafepedagogique.net/feed/", ""),
        ("Le Monde Éducation", "https://www.lemonde.fr/education/", "https://www.lemonde.fr/education/rss_full.xml", ""),
        ("ToutEduc", "https://www.touteduc.fr",
         "https://news.google.com/rss/search?q=site:touteduc.fr&hl=fr&gl=FR&ceid=FR:fr", " - ToutEduc"),
        ("VousNousIls", "https://www.vousnousils.fr", "https://www.vousnousils.fr/feed", ""),
        ("OZP (éducation prioritaire)", "https://www.ozp.fr", "https://www.ozp.fr/spip.php?page=backend", ""),
        ("SNES-FSU", "https://www.snes.edu", "https://www.snes.edu/feed/", ""),
    ]),
    ("Culture", [
        ("Allociné", "https://www.allocine.fr", "https://www.allocine.fr/rss/news.xml", ""),
        ("Les Inrocks", "https://www.lesinrocks.com",
         "https://news.google.com/rss/search?q=site:lesinrocks.com&hl=fr&gl=FR&ceid=FR:fr",
         " - Les Inrockuptibles"),
        ("Télérama", "https://www.telerama.fr", "https://www.telerama.fr/rss/une.xml", ""),
        ("Shangols", "https://shangols.canalblog.com", "https://shangols.canalblog.com/rss.xml", ""),
        ("Le Monde Culture", "https://www.lemonde.fr/culture/", "https://www.lemonde.fr/culture/rss_full.xml", ""),
        ("Écran Large", "https://www.ecranlarge.com", "https://www.ecranlarge.com/rss", ""),
        ("Pitchfork", "https://pitchfork.com", "https://pitchfork.com/rss/news/", ""),
        ("The Quietus", "https://thequietus.com", "https://thequietus.com/feed/", ""),
        ("Gonzaï", "https://gonzai.com", "https://gonzai.com/feed/", ""),
    ]),
    ("Radio", [
        ("France Culture", "https://www.radiofrance.fr/franceculture", "https://www.radiofrance.fr/franceculture/rss", ""),
        ("France Inter", "https://www.radiofrance.fr/franceinter", "https://www.radiofrance.fr/franceinter/rss", ""),
        ("France Musique", "https://www.radiofrance.fr/francemusique", "https://www.radiofrance.fr/francemusique/rss", ""),
    ]),
    ("Numérique", [
        ("Korben", "https://korben.info", "https://korben.info/feed", ""),
        ("Next", "https://next.ink", "https://next.ink/feed/", ""),
        ("Numerama", "https://www.numerama.com", "https://www.numerama.com/feed/", ""),
        ("LinuxFr.org", "https://linuxfr.org", "https://linuxfr.org/news.atom", ""),
        ("Framablog", "https://framablog.org", "https://framablog.org/feed/", ""),
        ("Presse-citron", "https://www.presse-citron.net", "https://www.presse-citron.net/feed/", ""),
        ("Frandroid", "https://www.frandroid.com", "https://www.frandroid.com/feed", ""),
        ("Ars Technica", "https://arstechnica.com", "https://feeds.arstechnica.com/arstechnica/index", ""),
        ("The Verge", "https://www.theverge.com", "https://www.theverge.com/rss/index.xml", ""),
        ("Simon Willison", "https://simonwillison.net", "https://simonwillison.net/atom/entries/", ""),
    ]),
    ("Jeux vidéo", [
        ("Gamekult", "https://www.gamekult.com", "https://www.gamekult.com/feed.xml", ""),
        ("Canard PC", "https://www.canardpc.com", "https://www.canardpc.com/feed/", ""),
        ("Jeuxvideo.com", "https://www.jeuxvideo.com", "https://www.jeuxvideo.com/rss/rss.xml", ""),
        ("Gameblog", "https://www.gameblog.fr", "https://www.gameblog.fr/rss.php", ""),
        ("JeuxActu", "https://www.jeuxactu.com", "https://www.jeuxactu.com/rss/ja.rss", ""),
        ("NoFrag", "https://nofrag.com", "https://nofrag.com/feed/", ""),
        ("ActuGaming", "https://www.actugaming.net", "https://www.actugaming.net/feed/", ""),
        ("Rock Paper Shotgun", "https://www.rockpapershotgun.com", "https://www.rockpapershotgun.com/feed", ""),
    ]),
    ("Hacker News", [
        ("Front page", "https://news.ycombinator.com", "https://news.ycombinator.com/rss", ""),
        ("Lobsters", "https://lobste.rs", "https://lobste.rs/rss", ""),
        ("Best", "https://news.ycombinator.com/best", "https://hnrss.org/best", ""),
        ("Newest (100+ pts)", "https://news.ycombinator.com/newest", "https://hnrss.org/newest?points=100", ""),
        ("Ask HN", "https://news.ycombinator.com/ask", "https://hnrss.org/ask", ""),
        ("Show HN", "https://news.ycombinator.com/show", "https://hnrss.org/show", ""),
    ]),
]

# Onglets dont l'ordre du flux est un classement (pas de tri par date) et nb de titres.
RANKED = {"Hacker News"}
LIMIT = {"Hacker News": 30}

UA = "Mozilla/5.0 (X11; Linux x86_64) RSS-relay"


def local(tag):
    return tag.rsplit("}", 1)[-1]


def child(el, name):
    for c in el:
        if local(c.tag) == name:
            return c
    return None


def text(el, name):
    c = child(el, name)
    return (c.text or "").strip() if c is not None and c.text else ""


def parse_date(s):
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch(job):
    tab, (name, site, url, suffix) = job
    out = {"name": name, "site": site, "items": [], "error": None}
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read()
        # certains sites (Grand Continent) ajoutent des déchets après </rss>
        for end in (b"</rss>", b"</feed>", b"</rdf:RDF>"):
            if end in raw:
                raw = raw[: raw.rindex(end) + len(end)]
                break
        root = ET.fromstring(raw)
        nodes = [e for e in root.iter() if local(e.tag) in ("item", "entry")]
        for e in nodes:
            title = re.sub(r"\s+", " ", html.unescape(text(e, "title")))
            if suffix and title.endswith(suffix):
                title = title[: -len(suffix)]
            link = text(e, "link")
            if not link:
                l = child(e, "link")
                link = l.get("href", "") if l is not None else ""
            date = parse_date(text(e, "pubDate") or text(e, "published")
                              or text(e, "updated") or text(e, "date"))
            item = {"t": title, "u": link, "d": date}
            comments = text(e, "comments")
            if comments and comments != link:
                item["c"] = comments
            if title and all(i["t"] != title for i in out["items"]):  # doublons
                out["items"].append(item)
        if tab not in RANKED:  # certains flux (Le Monde) ne sont pas dans l'ordre chronologique
            out["items"].sort(key=lambda i: i["d"] or "", reverse=True)
        out["items"] = out["items"][:LIMIT.get(tab, N)]
    except Exception as exc:  # un flux en panne ne doit pas casser les autres
        out["error"] = f"{type(exc).__name__}: {exc}"[:200]
    print(f"{len(out['items']):3d}  {name}" + (f"  ({out['error']})" if out["error"] else ""),
          file=sys.stderr)
    return out


def main():
    dest = sys.argv[1] if len(sys.argv) > 1 else "feeds.json"
    flat = [(t, f) for t, feeds in TABS for f in feeds]
    with ThreadPoolExecutor(12) as ex:
        results = dict(zip([f[2] for _, f in flat], ex.map(fetch, flat)))
    data = {
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tabs": [{"name": t, "ranked": t in RANKED, "feeds": [results[f[2]] for f in feeds]} for t, feeds in TABS],
    }
    with open(dest, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    main()
