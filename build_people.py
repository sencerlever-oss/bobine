"""Pages personne précalculées : p/<slug>.json (bio, photo, filmographie complète avec affiches).

Sources : catalogue.json -> Wikidata (id TMDB des titres) -> TMDB (générique, puis chaque personne).
Incrémental : une personne déjà écrite depuis moins de MAXAGE jours est sautée.
"""
import concurrent.futures as cf
import json
import os
import re
import time
import unicodedata
from pathlib import Path

import requests

TMDB = os.environ.get("TMDB_KEY", "").strip()
BUDGET = float(os.environ.get("BUDGET", "200")) * 60
MAXAGE = 40 * 86400
CAST = 10
CAP = 160
T0 = time.time()
OUT = Path("p")
OUT.mkdir(exist_ok=True)
S = requests.Session()
S.headers["User-Agent"] = "bobine-build/1.0 (static film journal)"
SKIP_TV = {10767, 10763, 10764}  # talk-show, info, téléréalité
SELF = re.compile(r"^(self|himself|herself|themselves|lui-même|elle-même|narrat|host|présentat)", re.I)


def slug(n):
    n = unicodedata.normalize("NFD", n or "")
    n = "".join(c for c in n if unicodedata.category(c) != "Mn").lower()
    return re.sub(r"[^a-z0-9]+", "-", n).strip("-")


def get(url, params=None, headers=None):
    for k in range(4):
        try:
            r = S.get(url, params=params, headers=headers, timeout=30)
            if r.status_code == 429:
                time.sleep(2 + 2 * k)
                continue
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.json()
        except Exception:  # noqa: BLE001
            time.sleep(2 * (k + 1))
    return None


def tmdb(path, **p):
    h = {}
    if TMDB.startswith("eyJ"):
        h["Authorization"] = "Bearer " + TMDB
    else:
        p["api_key"] = TMDB
    return get("https://api.themoviedb.org/3" + path, p, h)


def pmap(f, items, n=16):
    with cf.ThreadPoolExecutor(n) as ex:
        return list(ex.map(f, items))


def main():
    if not TMDB:
        print("TMDB_KEY absent")
        return
    cat = json.load(open("catalogue.json", encoding="utf-8"))
    titles = [(r[0], "movie") for r in cat["f"]] + [(r[0], "tv") for r in cat["s"]]
    order = {q: i for i, (q, _) in enumerate(titles)}

    # 1. id TMDB de chaque titre via Wikidata
    tid = {}
    def ent(part):
        d = get("https://www.wikidata.org/w/api.php", {"action": "wbgetentities", "format": "json", "props": "claims", "ids": "|".join(part)}) or {}
        return d.get("entities", {})
    ids = [q for q, _ in titles]
    for es in pmap(ent, [ids[i:i + 50] for i in range(0, len(ids), 50)], 6):
        for q, e in es.items():
            for p in ("P4947", "P4983"):
                c = (e.get("claims") or {}).get(p)
                if c:
                    v = c[0].get("mainsnak", {}).get("datavalue", {}).get("value")
                    if v:
                        tid[q] = (p == "P4947" and "movie" or "tv", str(v))
                        break
    print("titres avec id TMDB :", len(tid))
    t2q = {f"{k}:{v}": q for q, (k, v) in tid.items()}

    # 2. générique de chaque titre -> personnes (dans l'ordre du catalogue)
    def credits(q):
        k, v = tid[q]
        if k == "movie":
            d = tmdb(f"/movie/{v}/credits", language="fr-FR") or {}
            crew = [c for c in d.get("crew") or [] if c.get("job") == "Director"]
        else:
            d = tmdb(f"/tv/{v}", language="fr-FR", append_to_response="aggregate_credits") or {}
            crew = d.get("created_by") or []
            d = d.get("aggregate_credits") or {}
        return [(c["id"], c.get("name") or "") for c in crew] + [(c["id"], c.get("name") or "") for c in (d.get("cast") or [])[:CAST]]
    qs = sorted(tid, key=lambda q: order.get(q, 1e9))
    people, seen = [], set()
    for res in pmap(credits, qs):
        for pid, name in res or []:
            if pid not in seen and slug(name):
                seen.add(pid)
                people.append((pid, name))
    print("personnes :", len(people))

    # 3. fiches personne
    now = time.time()
    def fresh(pid, name):
        f = OUT / (slug(name) + ".json")
        if not f.exists():
            return False
        try:
            o = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return False
        return o.get("i") != pid or now - o.get("u", 0) < MAXAGE  # autre homonyme déjà écrit, ou encore frais

    todo = [x for x in people if not fresh(*x)]
    print("à écrire :", len(todo))

    def person(x):
        if time.time() - T0 > BUDGET:
            return 0
        pid, _ = x
        d = tmdb(f"/person/{pid}", language="fr-FR", append_to_response="combined_credits")
        if not d:
            return 0
        bio = (d.get("biography") or "").strip()
        if len(bio) < 40:
            e = tmdb(f"/person/{pid}", language="en-US") or {}
            bio = (e.get("biography") or "").strip() or bio
        if len(bio) > 1500:
            bio = re.sub(r"[^.!?]*$", "", bio[:1500]) or bio[:1500]
        items = {}
        cc = d.get("combined_credits") or {}
        for c, rk in [(c, "a") for c in cc.get("cast") or []] + [(c, "d") for c in cc.get("crew") or [] if c.get("job") in ("Director", "Creator")]:
            mt = c.get("media_type")
            if mt not in ("movie", "tv") or set(c.get("genre_ids") or []) & SKIP_TV:
                continue
            ch = c.get("character") or ""
            if rk == "a" and SELF.match(ch):
                continue
            if rk == "a" and re.search(r"\((voice|voix)\)|^voix", ch, re.I):
                rk = "v"
            y = (c.get("release_date") or c.get("first_air_date") or "")[:4]
            t = c.get("title") or c.get("name") or ""
            if not t or (not y and not c.get("poster_path")):
                continue
            key = f"{mt}:{c['id']}"
            o = items.get(key)
            if not o:
                o = items[key] = [c["id"], "f" if mt == "movie" else "s", t, y, c.get("poster_path") or "", "", int(c.get("vote_count") or 0), t2q.get(key, "")]
            if rk not in o[5]:
                o[5] += rk
        L = sorted(items.values(), key=lambda o: -o[6])[:CAP]
        L.sort(key=lambda o: o[3] or "0", reverse=True)
        out = {"i": pid, "n": d.get("name") or x[1], "b": bio, "p": d.get("profile_path") or "", "bd": d.get("birthday") or "",
               "dd": d.get("deathday") or "", "pl": d.get("place_of_birth") or "", "g": d.get("gender") or 0,
               "kd": d.get("known_for_department") or "", "f": L, "u": int(now)}
        s = slug(out["n"])
        names = {s, slug(x[1])} - {""}
        for nm in names:
            (OUT / (nm + ".json")).write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        return 1
    done = sum(pmap(person, todo, 12))
    print("écrites :", done, "en", int(time.time() - T0), "s")


if __name__ == "__main__":
    main()
