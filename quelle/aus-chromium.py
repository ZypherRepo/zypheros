#!/usr/bin/python3 -I
"""Holt Lesezeichen, Verlauf und Passwörter aus Chromium oder Google Chrome (zypher-browser --aus-chromium).
Eigenes bleibt stehen, Fremdes kommt dazu. Gibt die Adresse der Seite aus, die das Ergebnis zeigt.
Aus Firefox holt der Browser selbst: Einstellungen, „Lesezeichen und Einstellungen importieren"."""
import json, os, shutil, sqlite3, sys, tempfile, uuid

HIER = os.path.dirname(os.path.realpath(__file__))
ZIEL = sys.argv[1]
ORDNER = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")


def fertig(**werte):
    print(f"file://{HIER}/uebernehmen.html?" + "&".join(f"{k}={v}" for k, v in werte.items()))
    sys.exit()


def laeuft(ordner):
    """Der Verweis SingletonLock zeigt auf „rechner-nummer"; nach einem Absturz bleibt er liegen."""
    try:
        return os.path.exists("/proc/" + os.readlink(f"{ordner}/SingletonLock").rpartition("-")[2])
    except OSError:
        return False


def quelle():
    for o in ("chromium", "google-chrome"):
        try:
            with open(f"{ORDNER}/{o}/Local State", encoding="utf-8") as f:
                p = json.load(f).get("profile", {}).get("last_used") or "Default"
        except (OSError, ValueError):
            continue
        if os.path.isdir(f"{ORDNER}/{o}/{p}"):
            return f"{ORDNER}/{o}", f"{ORDNER}/{o}/{p}"
    fertig(nichts=1)


def zaehle(knoten):
    return sum(zaehle(k) if k.get("type") == "folder" else 1 for k in knoten.get("children", []))


def adressen(knoten):
    return {knoten["url"]} if "url" in knoten else set().union(*map(adressen, knoten.get("children", [])))


def frisch(kinder, vorhanden):
    """Kopie ohne das, was es hier schon gibt. Eigene Kennung (guid), denn doppelte wären ein Fehler."""
    neu = []
    for x in kinder:
        k = {s: w for s, w in x.items() if s not in ("id", "guid", "meta_info", "children")}
        k["guid"] = str(uuid.uuid4())
        if "children" in x:
            k["children"] = frisch(x["children"], vorhanden)
        if k.get("children") or x.get("url", None) not in vorhanden | {None}:
            neu.append(k)
    return neu


def lesezeichen(von, nach):
    try:
        with open(von, encoding="utf-8") as f:
            fremd = json.load(f)["roots"]
    except (OSError, ValueError, KeyError):
        return 0
    n = sum(zaehle(w) for w in fremd.values() if isinstance(w, dict))
    if not n:
        return 0
    if not os.path.exists(nach):
        shutil.copyfile(von, nach)
        return n
    with open(nach, encoding="utf-8") as f:
        eigen = json.load(f)
    andere = eigen["roots"]["other"]["children"]
    andere[:] = [k for k in andere if k.get("name") != "Chromium" or k.get("type") != "folder"]
    da = set().union(*(adressen(w) for w in eigen["roots"].values() if isinstance(w, dict)))
    kinder = [k for w in fremd.values() if isinstance(w, dict) for k in frisch(w.get("children", []), da)]
    if kinder:
        andere.append({"type": "folder", "name": "Chromium", "guid": str(uuid.uuid4()), "date_added": "0", "children": kinder})
    # Nummern neu durchzählen. Die Prüfsumme gilt dann nicht mehr, Chromium rechnet sie selbst nach.
    nummer = 0
    stapel = [w for w in eigen["roots"].values() if isinstance(w, dict)]
    while stapel:
        k = stapel.pop(0)
        nummer += 1
        k["id"] = str(nummer)
        stapel += k.get("children", [])
    eigen.pop("checksum", None)
    with open(nach + ".neu", "w", encoding="utf-8") as f:
        json.dump(eigen, f, ensure_ascii=False)
    os.replace(nach + ".neu", nach)
    return n


def datenbank(von, nach, arbeit):
    """Mit einer Kopie der Quelle arbeiten; ohne eigene Datei ist die Kopie das Ergebnis."""
    if not os.path.exists(von):
        return None
    with tempfile.TemporaryDirectory() as t:
        shutil.copyfile(von, f"{t}/q")
        neu = not os.path.exists(nach)
        if neu:
            shutil.copyfile(von, nach)
            os.chmod(nach, 0o600)
        c = sqlite3.connect(nach)
        c.execute("attach ? as q", (f"{t}/q",))
        try:
            with c:
                return arbeit(c, neu)
        except sqlite3.Error as e:
            print(f"aus-chromium: {os.path.basename(nach)}: {e}", file=sys.stderr)
            return None
        finally:
            c.close()


def verlauf(c, _):
    c.execute("""insert into main.urls(url, title, visit_count, typed_count, last_visit_time, hidden)
        select url, title, visit_count, typed_count, last_visit_time, hidden from q.urls
        where url not in (select url from main.urls)""")
    c.execute("""insert into main.visits(url, visit_time, from_visit, transition)
        select m.id, v.visit_time, 0, v.transition from q.visits v join q.urls u on u.id = v.url join main.urls m on m.url = u.url
        where not exists (select 1 from main.visits x where x.url = m.id and x.visit_time = v.visit_time)""")
    return c.execute("select count(*) from q.urls where hidden = 0").fetchone()[0]


def passwoerter(c, neu):
    """v10 ist ohne Schlüsselbund gespeichert, das kann jedes Chromium lesen. Alles andere bleibt in der Quelle."""
    da = [z[1] for z in c.execute("pragma main.table_info(logins)")]
    dort = {z[1] for z in c.execute("pragma q.table_info(logins)")}
    spalten = ", ".join(f'"{s}"' for s in da if s in dort and s != "id")
    lesbar = "blacklisted_by_user = 0 and substr(password_value, 1, 3) = cast('v10' as blob)"
    if neu:
        c.execute(f"delete from main.logins where blacklisted_by_user = 0 and not ({lesbar})")
    c.execute(f"insert or ignore into main.logins({spalten}) select {spalten} from q.logins where {lesbar}")
    alle = c.execute("select count(*) from q.logins where blacklisted_by_user = 0").fetchone()[0]
    return c.execute(f"select count(*) from q.logins where {lesbar}").fetchone()[0], alle


wurzel, profil = quelle()
if laeuft(ZIEL):
    fertig(offen=1)
if laeuft(wurzel):
    fertig(quelle=1)
eigen = f"{ZIEL}/Default"
n = lesezeichen(f"{profil}/Bookmarks", f"{eigen}/Bookmarks")
v = datenbank(f"{profil}/History", f"{eigen}/History", verlauf)
p, alle = datenbank(f"{profil}/Login Data", f"{eigen}/Login Data", passwoerter) or (0, 0)
fertig(l=n, v=v or 0, p=p, rest=alle - p)
