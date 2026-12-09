"""Détoure les 3 acteurs principaux de chaque fiche (d/*.json, champ c3) : a/<id>.webp + a/<id>.json (bio).
Avance par lots : s'arrête après BUDGET minutes, le reste au prochain passage."""
import io, json, os, re, time
import requests
from PIL import Image
from rembg import new_session, remove

TMDB = os.environ.get("TMDB_KEY", "").strip()
BUDGET = float(os.environ.get("BUDGET", "200")) * 60
OUT = "a"
t0 = time.time()


def tmdb(path, **p):
    h = {}
    if TMDB.startswith("eyJ"):
        h["Authorization"] = "Bearer " + TMDB
    else:
        p["api_key"] = TMDB
    for _ in range(4):
        try:
            r = requests.get("https://api.themoviedb.org/3" + path, params=p, headers=h, timeout=30)
            if r.status_code == 429:
                time.sleep(2)
                continue
            return r.json() if r.ok else {}
        except Exception:
            time.sleep(2)
    return {}


def bio(pid):
    for lang in ("fr-FR", "en-US"):
        b = (tmdb(f"/person/{pid}", language=lang) or {}).get("biography", "").strip()
        if b:
            s, out = re.split(r"(?<=[.!?])\s+", b.replace("\n", " ")), ""
            for x in s:
                if len(out) + len(x) > 320 and out:
                    break
                out += (" " if out else "") + x
            return out
    return ""


def main():
    os.makedirs(OUT, exist_ok=True)
    cat = json.load(open("catalogue.json", encoding="utf-8"))
    order = [r[0] for r in cat["f"]] + [r[0] for r in cat["s"]]
    todo = {}
    for q in order:
        try:
            d = json.load(open(f"d/{q}.json", encoding="utf-8"))
        except Exception:
            continue
        for pid, _, _, prof in d.get("c3", []):
            if pid not in todo and not os.path.exists(f"{OUT}/{pid}.webp"):
                todo[pid] = prof
    print("à détourer", len(todo), flush=True)
    sess = new_session("isnet-general-use")
    n = 0
    for pid, prof in todo.items():
        if time.time() - t0 > BUDGET:
            break
        try:
            r = requests.get("https://image.tmdb.org/t/p/w500" + prof, timeout=30)
            im = remove(Image.open(io.BytesIO(r.content)).convert("RGB"), session=sess, post_process_mask=True)
            bb = im.getchannel("A").point(lambda v: 255 if v > 24 else 0).getbbox()
            if bb:
                im = im.crop(bb)
            if im.height > 520:
                im = im.resize((round(im.width * 520 / im.height), 520), Image.LANCZOS)
            im.save(f"{OUT}/{pid}.webp", "WEBP", quality=74, method=6)
            if TMDB:
                with open(f"{OUT}/{pid}.json", "w", encoding="utf-8") as fh:
                    json.dump({"b": bio(pid)}, fh, ensure_ascii=False)
            n += 1
            if n % 100 == 0:
                print("détourés", n, flush=True)
        except Exception as e:
            print("échec", pid, e, flush=True)
    print("fini", n, "reste", len(todo) - n, flush=True)


if __name__ == "__main__":
    main()
