"""Construit catalogue.json : les films et séries les plus connus (Wikidata + affiches Wikipédia).
Lancé chaque semaine par .github/workflows/catalogue.yml. Bibliothèque standard uniquement."""
import json, re, time, urllib.parse, urllib.request, datetime

UA = {"User-Agent": "bobine-catalogue/1.0 (GitHub Actions)", "Accept": "application/sparql-results+json"}
SPARQL = "https://query.wikidata.org/sparql"
KINDS = {  # clé: (classes Wikidata, nombre minimal de langues Wikipédia)
    "f": ("wd:Q11424 wd:Q202866", 25),            # films, films d'animation
    "s": ("wd:Q5398426 wd:Q1259759 wd:Q581714", 20),  # séries, mini-séries, séries animées
}
PREFIX = "https://upload.wikimedia.org/wikipedia/"


def get(url, params=None, headers=UA, tries=4, post=None):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = urllib.parse.urlencode(post).encode() if post else None
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=90) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001
            print("retry", k, e)
            time.sleep(65)
    raise RuntimeError("échec " + url[:120])


def sparql(q):
    time.sleep(62)  # le service limite parfois à 1 requête par minute
    return get(SPARQL, post={"query": q})["results"]["bindings"]


def build(classes, minlinks):
    ids = []
    for c in classes.split():  # une requête par classe : reste sous la limite de 60 s
        ids += sparql(f"SELECT ?f ?n WHERE {{ ?f wdt:P31 {c}; wikibase:sitelinks ?n. FILTER(?n >= {minlinks}) }}")
    pop = {}
    for b in ids:
        pop[b["f"]["value"].rsplit("/", 1)[1]] = int(b["n"]["value"])
    print(len(pop), "éléments")
    rows, keys = {}, list(pop)
    for i in range(0, len(keys), 700):
        vals = " ".join("wd:" + k for k in keys[i:i + 700])
        res = sparql(f"""SELECT ?f (MIN(YEAR(?d)) AS ?y) (SAMPLE(?enT) AS ?en) (SAMPLE(?frl) AS ?fr) (SAMPLE(?enl) AS ?el) (SAMPLE(?mul) AS ?ml) (SAMPLE(?sc) AS ?imdb) WHERE {{
 VALUES ?f {{{vals}}}
 OPTIONAL{{?f wdt:P577|wdt:P580 ?d}}
 OPTIONAL{{?a schema:about ?f; schema:isPartOf <https://en.wikipedia.org/>; schema:name ?enT}}
 OPTIONAL{{?f rdfs:label ?frl FILTER(LANG(?frl)="fr")}}
 OPTIONAL{{?f rdfs:label ?enl FILTER(LANG(?enl)="en")}}
 OPTIONAL{{?f rdfs:label ?mul FILTER(LANG(?mul)="mul")}}
 OPTIONAL{{?f p:P444 ?st. ?st ps:P444 ?sc; pq:P447 wd:Q37312}}
}} GROUP BY ?f""")
        for b in res:
            q = b["f"]["value"].rsplit("/", 1)[1]
            v = lambda k: b.get(k, {}).get("value", "")  # noqa: E731
            score = v("imdb").split("/")[0]
            try:
                score = float(score)
            except ValueError:
                score = 0
            title = v("fr") or v("el") or v("ml") or re.sub(r" \([^)]*\)$", "", v("en"))
            if not title:
                continue
            rows[q] = {"q": q, "t": title, "y": int(v("y") or 0), "p": pop[q], "r": score, "en": v("en"), "i": ""}
    # affiches : image principale de l'article Wikipédia anglais
    withen = [r for r in rows.values() if r["en"]]
    for i in range(0, len(withen), 50):
        part = withen[i:i + 50]
        d = get("https://en.wikipedia.org/w/api.php", {"action": "query", "format": "json", "prop": "pageimages", "piprop": "thumbnail",
                "pithumbsize": 300, "pilicense": "any", "redirects": 1, "titles": "|".join(r["en"] for r in part)},
                headers={"User-Agent": UA["User-Agent"]})
        back = {}
        for n in d.get("query", {}).get("normalized", []) + d.get("query", {}).get("redirects", []):
            back[n["to"]] = back.get(n["from"], n["from"])
        by = {r["en"]: r for r in part}
        for pg in d.get("query", {}).get("pages", {}).values():
            src = pg.get("thumbnail", {}).get("source", "")
            r = by.get(pg.get("title")) or by.get(back.get(pg.get("title"), ""))
            if r and src:
                r["i"] = src.replace("https://thumb.wikimedia.org/wikipedia/", PREFIX).replace(PREFIX, "").split("?")[0]
    out = sorted(rows.values(), key=lambda r: -r["p"])
    return [[r["q"], r["t"], r["y"], r["p"], r["r"], r["i"]] for r in out]


cat = {"v": datetime.date.today().isoformat(), "pre": PREFIX}
for key, (cls, n) in KINDS.items():
    cat[key] = build(cls, n)
with open("catalogue.json", "w", encoding="utf-8") as fh:
    json.dump(cat, fh, ensure_ascii=False, separators=(",", ":"))
print("films", len(cat["f"]), "séries", len(cat["s"]))
