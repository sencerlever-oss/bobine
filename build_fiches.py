"""Prépare une fiche par titre du catalogue dans d/<QID>.json : infos, distribution avec photos,
résumé, images de fond qui viennent vraiment du film, logo détouré, bandes-annonces intégrables.
Le site lit ces fichiers au lieu d'interroger 30 services à chaque ouverture de fiche.
Lancé par .github/workflows/catalogue.yml. Bibliothèque standard uniquement.
Variables : TMDB_KEY (facultative, images et bandes-annonces TMDB), LIMIT (tests)."""
import concurrent.futures as cf, json, os, re, sys, threading, time, urllib.parse, urllib.request

UA = "bobine-fiches/1.0 (https://github.com/sencerlever-oss/bobine)"
TMDB = os.environ.get("TMDB_KEY", "").strip()
LIMIT = int(os.environ.get("LIMIT", "0") or 0)
WD = "https://www.wikidata.org/w/api.php"
CM = "https://commons.wikimedia.org/w/api.php"
OUT = "d"
lock = threading.Lock()


def get(url, params=None, tries=5, raw=False, headers=None):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    h = {"User-Agent": UA}
    h.update(headers or {})
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=60) as r:
                return r.read() if raw else json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(10 if e.code == 429 else 3 * (k + 1))
        except Exception:  # noqa: BLE001
            time.sleep(3 * (k + 1))
    return None


def chunks(a, n):
    return [a[i:i + n] for i in range(0, len(a), n)]


def pmap(f, items, n=6):
    with cf.ThreadPoolExecutor(n) as ex:
        return list(ex.map(f, items))


def entities(ids, props):
    out = {}
    def one(part):
        d = get(WD, {"action": "wbgetentities", "format": "json", "props": props, "languages": "fr|en|mul", "ids": "|".join(part)}) or {}
        return d.get("entities", {})
    for e in pmap(one, chunks(ids, 50)):
        out.update(e)
    return out


def claims(e, p):
    return [c["mainsnak"].get("datavalue", {}).get("value") for c in e.get("claims", {}).get(p, []) if c["mainsnak"].get("datavalue")]


def label(e):
    L = e.get("labels", {})
    return (L.get("fr") or L.get("en") or L.get("mul") or {}).get("value", "")


def files(names, width):
    """Fichiers Commons -> (url de la vignette, largeur, hauteur)."""
    out = {}
    def one(part):
        d = get(CM, {"action": "query", "format": "json", "prop": "imageinfo", "iiprop": "url|size", "iiurlwidth": width,
                     "titles": "|".join("File:" + n for n in part)}) or {}
        q = d.get("query", {})
        back = {x["to"]: x["from"] for x in q.get("normalized", [])}
        res = {}
        for pg in q.get("pages", {}).values():
            ii = (pg.get("imageinfo") or [{}])[0]
            if ii.get("thumburl"):
                name = back.get(pg["title"], pg["title"])[5:]
                res[name] = (ii["thumburl"].split("?")[0], ii.get("width", 0), ii.get("height", 0))
        return res
    for r in pmap(one, chunks(sorted(set(names)), 50)):
        out.update(r)
    return out


def extracts(titles, lang):
    out = {}
    def one(part):
        d = get(f"https://{lang}.wikipedia.org/w/api.php", {"action": "query", "format": "json", "prop": "extracts", "exintro": 1, "explaintext": 1,
                 "exlimit": 20, "redirects": 1, "titles": "|".join(part)}) or {}
        q = d.get("query", {})
        back = {}
        for x in q.get("normalized", []) + q.get("redirects", []):
            back[x["to"]] = back.get(x["from"], x["from"])
        res = {}
        for pg in q.get("pages", {}).values():
            t = (pg.get("extract") or "").strip()
            if t:
                t = re.sub(r"\s+", " ", t)
                res[back.get(pg["title"], pg["title"])] = t[:700].rsplit(". ", 1)[0] + "." if len(t) > 700 else t
        return res
    for r in pmap(one, chunks(sorted(set(titles)), 20), 4):
        out.update(r)
    return out


STILL = re.compile(r"screenshot|screencap|screen.?shot|still|trailer|scene|frame|capture", re.I)
NOT = re.compile(r"poster|affiche|logo|\.svg$|\.gif$|signature|premiere|festival|award|comic.?con", re.I)


def stills(titles):
    """Images des articles Wikipédia anglais dont le nom dit que c'est une image du film."""
    out = {}
    def one(part):
        res, cont = {}, {}
        for _ in range(6):
            d = get("https://en.wikipedia.org/w/api.php", {"action": "query", "format": "json", "prop": "images", "imlimit": "max", "redirects": 1,
                     "titles": "|".join(part), **cont}) or {}
            q = d.get("query", {})
            back = {}
            for x in q.get("normalized", []) + q.get("redirects", []):
                back[x["to"]] = back.get(x["from"], x["from"])
            for pg in q.get("pages", {}).values():
                for im in pg.get("images", []):
                    n = im["title"].split(":", 1)[1]
                    if STILL.search(n) and not NOT.search(n):
                        res.setdefault(back.get(pg["title"], pg["title"]), []).append(n)
            if "continue" not in d:
                break
            cont = d["continue"]
        return res
    for r in pmap(one, chunks(sorted(set(titles)), 50), 4):
        for k, v in r.items():
            out.setdefault(k, []).extend(v)
    return out


def embeddable(vid):
    """Vrai si YouTube accepte la lecture de la vidéo sur un autre site."""
    try:
        req = urllib.request.Request("https://www.youtube.com/watch?v=" + vid + "&hl=en", headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"})
        with urllib.request.urlopen(req, timeout=30) as r:
            buf = b""
            while len(buf) < 3_000_000:
                c = r.read(65536)
                if not c:
                    break
                buf += c
                m = re.search(rb'"playableInEmbed":(true|false)', buf)
                if m:
                    return m.group(1) == b"true"
                if b'"status":"UNPLAYABLE"' in buf or b'"status":"LOGIN_REQUIRED"' in buf or b'"status":"ERROR"' in buf:
                    return False
    except Exception:  # noqa: BLE001
        return None
    return None


def tmdb(path, **p):
    if not TMDB:
        return None
    h = {}
    if TMDB.startswith("eyJ"):
        h["Authorization"] = "Bearer " + TMDB
    else:
        p["api_key"] = TMDB
    return get("https://api.themoviedb.org/3" + path, p, headers=h)


def tvmaze(tid):
    time.sleep(0.6)  # limite : 20 appels par 10 secondes
    return get(f"https://api.tvmaze.com/shows/{tid}", {"embed[]": "cast"}) , get(f"https://api.tvmaze.com/shows/{tid}/images"), get(f"https://api.tvmaze.com/shows/{tid}/crew")


def minutes(v):
    try:
        a = abs(float(v["amount"]))
    except Exception:  # noqa: BLE001
        return None
    u = v.get("unit", "")
    if u.endswith("Q25235"):
        a *= 60
    elif u.endswith("Q11574"):
        a /= 60
    return round(a) or None


def strip(h):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", h or "")).strip()


def main():
    cat = json.load(open("catalogue.json", encoding="utf-8"))
    rows = [(r, "movie") for r in cat["f"]] + [(r, "tv") for r in cat["s"]]
    if LIMIT:
        rows = rows[:LIMIT // 2] + [x for x in rows if x[1] == "tv"][:LIMIT // 2]
    pre = cat["pre"]
    ids = [r[0] for r, _ in rows]
    print(len(ids), "titres", flush=True)
    E = entities(ids, "claims|sitelinks|labels")
    print("éléments", len(E), flush=True)
    people, genres = set(), set()
    for e in E.values():
        for p, n in (("P57", 3), ("P161", 14), ("P725", 14), ("P170", 3)):
            people.update(v["id"] for v in claims(e, p)[:n] if isinstance(v, dict))
        genres.update(v["id"] for v in claims(e, "P136")[:4] if isinstance(v, dict))
    P = entities(sorted(people | genres), "labels|claims")
    print("personnes et genres", len(P), flush=True)
    pfile = {q: (claims(e, "P18") or [""])[0] for q, e in P.items() if q in people}
    TH = files([f for f in pfile.values() if f], 240)
    print("photos", len(TH), flush=True)
    big = {}
    for e in E.values():
        for f in [x for x in claims(e, "P18")[:1] if STILL.search(x)] + claims(e, "P154")[:1]:
            big[f] = 1
    en = {q: e.get("sitelinks", {}).get("enwiki", {}).get("title") for q, e in E.items()}
    fr = {q: e.get("sitelinks", {}).get("frwiki", {}).get("title") for q, e in E.items()}
    ST = stills([t for t in en.values() if t])
    for v in ST.values():
        for f in v[:10]:
            big[f] = 1
    BIG = files(list(big), 1280)
    print("images", len(BIG), flush=True)
    OVF = extracts([t for t in fr.values() if t], "fr")
    OVE = extracts([en[q] for q in en if en[q] and not (fr.get(q) and fr[q] in OVF)], "en")
    print("résumés", len(OVF), len(OVE), flush=True)

    def glabel(q):
        g = label(P.get(q, {}))
        g = re.sub(r"^(film|série|cinéma)( ou téléfilm)?( d'| de | )?", "", g, flags=re.I)
        return g[:1].upper() + g[1:] if g else ""

    def person(q, role=""):
        e = P.get(q)
        if not e or not label(e):
            return None
        f = pfile.get(q)
        return [label(e), role, TH.get(f, ("",))[0] if f else ""]

    def build(item):
        r, kind = item
        q = r[0]
        e = E.get(q)
        if not e:
            return None
        poster = (r[5] if r[5].startswith("http") else pre + r[5]) if r[5] else ""
        o = {"t": r[1], "y": str(r[2] or ""), "k": kind, "p": poster, "a": r[4] or None}
        dur = claims(e, "P2047")
        if dur:
            o["rt"] = minutes(dur[0])
        o["g"] = [g for g in dict.fromkeys(glabel(v["id"]) for v in claims(e, "P136")[:4] if isinstance(v, dict)) if g]
        dirs = claims(e, "P57" if kind == "movie" else "P170") or claims(e, "P57")
        o["dr"] = [x for x in (person(v["id"]) for v in dirs[:3] if isinstance(v, dict)) if x]
        o["c"] = [x for x in (person(v["id"]) for v in (claims(e, "P161") or claims(e, "P725"))[:14] if isinstance(v, dict)) if x]
        o["ov"] = OVF.get(fr.get(q) or "", "") or OVE.get(en.get(q) or "", "")
        sc = {"bg": [], "lg": "", "art": "", "yt": []}
        pn = poster.rsplit("/", 1)[-1].split("px-", 1)[-1].lower()
        for f in [x for x in claims(e, "P18")[:1] if STILL.search(x)] + ST.get(en.get(q) or "", [])[:10]:
            t = BIG.get(f)
            if t and not NOT.search(f) and t[1] >= t[2] * 1.3 and t[1] >= 600 and f.lower().replace(" ", "_") != pn and t[0] not in sc["bg"]:
                sc["bg"].append(t[0])
        lg = claims(e, "P154")
        if lg and re.search(r"\.(svg|png)$", lg[0], re.I) and BIG.get(lg[0]):
            sc["lg"] = BIG[lg[0]][0]
        if kind == "tv":
            tid = (claims(e, "P8600") or [""])[0]
            if not tid and en.get(q):
                s = get("https://api.tvmaze.com/singlesearch/shows", {"q": re.sub(r" \(.*\)$", "", en[q])})
                tid = s and s.get("id")
            if tid:
                s, imgs, crew = tvmaze(tid)
                if s:
                    if not o["a"] and s.get("rating", {}).get("average"):
                        o["a"] = s["rating"]["average"]
                    o["rt"] = o.get("rt") or s.get("averageRuntime") or s.get("runtime")
                    if not o["g"]:
                        o["g"] = s.get("genres") or []
                    if not o["ov"]:
                        o["ov"] = strip(s.get("summary"))
                    cast = s.get("_embedded", {}).get("cast", [])
                    if cast:
                        o["c"] = [[c["person"]["name"], (c.get("character") or {}).get("name", ""), (c["person"].get("image") or {}).get("medium", "")] for c in cast[:14]]
                    if not o["p"] and s.get("image"):
                        o["p"] = s["image"].get("original") or s["image"].get("medium")
                if crew and not o["dr"]:
                    o["dr"] = [[c["person"]["name"], "", (c["person"].get("image") or {}).get("medium", "")] for c in crew if c.get("type") == "Creator"][:3]
                bgs = [x for x in imgs or [] if x.get("type") == "background"]
                bgs.sort(key=lambda x: -(x.get("main") or 0))
                sc["bg"] = [x["resolutions"]["original"]["url"] for x in bgs[:8] if x.get("resolutions", {}).get("original")] + sc["bg"]
        tid = (claims(e, "P4947" if kind == "movie" else "P4983") or [""])[0]
        if TMDB and tid:
            path = f"/{'movie' if kind == 'movie' else 'tv'}/{tid}"
            im = tmdb(path + "/images", include_image_language="fr,en,null") or {}
            bds = im.get("backdrops") or []
            clean = [b for b in bds if not b.get("iso_639_1")]
            bds = clean if len(clean) >= 2 else sorted(bds, key=lambda b: bool(b.get("iso_639_1")))
            sc["bg"] = ["https://image.tmdb.org/t/p/w1280" + b["file_path"] for b in bds[:8]]
            lgs = sorted(im.get("logos") or [], key=lambda x: (x.get("iso_639_1") != "fr", x.get("iso_639_1") != "en"))
            if lgs:
                sc["lg"] = "https://image.tmdb.org/t/p/w500" + lgs[0]["file_path"]
            cr = tmdb(path + ("/credits" if kind == "movie" else "/aggregate_credits"), language="fr-FR") or {}
            o["c3"] = [[c["id"], c["name"], c.get("character") or ((c.get("roles") or [{}])[0].get("character") or ""), c["profile_path"]]
                       for c in (cr.get("cast") or []) if c.get("profile_path")][:3]
            for lang in ("fr-FR", "en-US"):
                for v in (tmdb(path + "/videos", language=lang) or {}).get("results", []):
                    if v.get("site") == "YouTube" and v.get("type") in ("Trailer", "Teaser") and v["key"] not in sc["yt"]:
                        sc["yt"].append(v["key"])
        cand, sc["yt"] = sc["yt"], []  # Wikidata : bandes-annonces presque toujours bloquées hors YouTube
        for v in cand[:4]:
            ok = embeddable(v)
            if ok is not False:  # inconnu (YouTube bloque souvent les robots) : on garde la vidéo officielle TMDB
                sc["yt"].append(v)
            if len(sc["yt"]) >= 2:
                break
        sc["bg"] = list(dict.fromkeys(sc["bg"]))[:8]
        o["sc"] = {k: v for k, v in sc.items() if v}
        o = {k: v for k, v in o.items() if v not in (None, "", [], {})}
        with open(os.path.join(OUT, q + ".json"), "w", encoding="utf-8") as fh:
            json.dump(o, fh, ensure_ascii=False, separators=(",", ":"))
        return q

    os.makedirs(OUT, exist_ok=True)
    films = [x for x in rows if x[1] == "movie"]
    series = [x for x in rows if x[1] == "tv"]
    done = 0
    with cf.ThreadPoolExecutor(8) as ex:
        for q in ex.map(build, films):
            done += 1
            if done % 250 == 0:
                print("films", done, flush=True)
    with cf.ThreadPoolExecutor(3) as ex:  # TVmaze limite le débit
        for q in ex.map(build, series):
            done += 1
            if done % 100 == 0:
                print("séries", done, flush=True)
    keep = {r[0] + ".json" for r, _ in rows}
    if not LIMIT:
        for f in os.listdir(OUT):
            if f not in keep:
                os.remove(os.path.join(OUT, f))
    print("fini", done, flush=True)


if __name__ == "__main__":
    main()
