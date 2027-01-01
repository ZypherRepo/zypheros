#!/usr/bin/python3 -I
"""Richtet den Zypher Browser aus Debians Chromium ein.

Debians Programm bleibt, wie es ist. Daneben entsteht ein eigener Ordner:
  - Die Bibliotheken sind harte Verknüpfungen auf Debians Dateien. Sie kosten keinen Platz, und ein
    laufender Browser behält seinen vollständigen alten Satz, auch wenn apt inzwischen eine neue
    Fassung einspielt.
  - Das Programm selbst ist auf btrfs eine platzlose Kopie, in der ein einziger Vergleich anders
    ist: Der Profil-Knopf neben der Adresszeile bleibt weg (siehe profilknopf). Sonst auch eine Verknüpfung.
  - Texte und Zeichen (locales/*.pak, resources.pak, chrome_*_percent.pak) sind umgebaute Kopien.
Läuft beim Einrichten und über den dpkg-Trigger nach jeder Aktualisierung von Chromium.
"""
import argparse
import base64
import ctypes
import fcntl
import gzip
import hashlib
import json
import mmap
import os
import re
import shutil
import struct
import sys
import zlib

HINWEISE = []


def hinweis(text):
    HINWEISE.append(text)
    print("zypher-browser-umbau: " + text, file=sys.stderr)


# --- Paketdateien (.pak, Fassung 5) --------------------------------------------------------------
# Kopf, dann je Eintrag Nummer und Anfang (sechs Byte), dann doppelte Nummern (vier Byte), dann Daten.

def pak_lies(pfad):
    with open(pfad, "rb") as f:
        d = f.read()
    fassung, kodierung = struct.unpack_from("<IB", d, 0)
    if fassung != 5:
        raise ValueError(f"{pfad}: unbekannte Fassung {fassung}")
    n, m = struct.unpack_from("<HH", d, 8)
    e = [struct.unpack_from("<HI", d, 12 + 6 * i) for i in range(n + 1)]
    teile = {e[i][0]: d[e[i][1]:e[i + 1][1]] for i in range(n)}
    o = 12 + 6 * (n + 1)
    gleich = [struct.unpack_from("<HH", d, o + 4 * i) for i in range(m)]
    return kodierung, teile, gleich


def pak_schreib(pfad, kodierung, teile, gleich):
    nummern = sorted(teile)
    o = 12 + 6 * (len(nummern) + 1) + 4 * len(gleich)
    kopf = [struct.pack("<IB3xHH", 5, kodierung, len(nummern), len(gleich))]
    for n in nummern:
        kopf.append(struct.pack("<HI", n, o))
        o += len(teile[n])
    kopf.append(struct.pack("<HI", 0, o))
    kopf += [struct.pack("<HH", *g) for g in gleich]
    with open(pfad, "wb") as f:
        f.write(b"".join(kopf))
        for n in nummern:
            f.write(teile[n])


_brotli = None


def entpackt(d):
    """Chromium erkennt am Anfang selbst, ob ein Teil gepackt ist; zurück darf er offen."""
    global _brotli
    if d[:2] == b"\x1f\x8b":
        return gzip.decompress(d)
    if d[:2] == b"\x1e\x9b":
        _brotli = _brotli or ctypes.CDLL("libbrotlidec.so.1")
        gross = ctypes.c_size_t(int.from_bytes(d[2:8], "little"))
        ziel = ctypes.create_string_buffer(gross.value)
        if _brotli.BrotliDecoderDecompress(ctypes.c_size_t(len(d) - 8), d[8:], ctypes.byref(gross), ziel) != 1:
            raise ValueError("brotli")
        return ziel.raw[:gross.value]
    return d


# --- Bilder --------------------------------------------------------------------------------------
# Die Nummern ändern sich mit jeder Fassung. Darum wird das Zeichen an seinem Aussehen erkannt: im
# Vergleich mit dem, das Debian als Programmsymbol mitliefert.

def png_groesse(d):
    return struct.unpack(">II", d[16:24])


def png_punkte(d):
    """Zeilen aus (Rot, Grün, Blau, Deckung). Nur 8 Bit je Kanal, ohne Zeilensprung."""
    b, h, tiefe, art, _, _, sprung = struct.unpack(">IIBBBBB", d[16:29])
    kanaele = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(art)
    if tiefe != 8 or sprung or not kanaele:
        return None
    o, daten, palette, klar = 8, b"", b"", b""
    while o < len(d):
        lang, name = struct.unpack(">I4s", d[o:o + 8])
        inhalt = d[o + 8:o + 8 + lang]
        if name == b"IDAT":
            daten += inhalt
        elif name == b"PLTE":
            palette = inhalt
        elif name == b"tRNS":
            klar = inhalt
        o += 12 + lang
    roh, breit, alt, zeilen = zlib.decompress(daten), b * kanaele, bytearray(b * kanaele), []
    for y in range(h):
        f, z = roh[y * (breit + 1)], bytearray(roh[y * (breit + 1) + 1:(y + 1) * (breit + 1)])
        for i in range(breit if f else 0):
            l = z[i - kanaele] if i >= kanaele else 0
            u, lu = alt[i], alt[i - kanaele] if i >= kanaele else 0
            if f == 1:
                v = l
            elif f == 2:
                v = u
            elif f == 3:
                v = (l + u) // 2
            else:
                p = l + u - lu
                a, c, e = abs(p - l), abs(p - u), abs(p - lu)
                v = l if a <= c and a <= e else u if c <= e else lu
            z[i] = (z[i] + v) & 255
        alt = z
        if art == 3:
            punkte = [(*palette[3 * q:3 * q + 3], klar[q] if q < len(klar) else 255) for q in z]
        elif art in (0, 4):
            punkte = [(z[i],) * 3 + (z[i + 1] if art == 4 else 255,) for i in range(0, breit, kanaele)]
        else:
            punkte = [(z[i], z[i + 1], z[i + 2], z[i + 3] if art == 6 else 255) for i in range(0, breit, kanaele)]
        zeilen.append(punkte)
    return zeilen


def png_zeilen(d):
    """Bildpunkte als (Rot, Grün, Blau) auf mittlerem Grau."""
    zeilen = png_punkte(d)
    return zeilen and [[tuple((c * a + 128 * (255 - a)) // 255 for c in (r, g, bl)) for r, g, bl, a in z] for z in zeilen]


def png_schreibe(zeilen):
    def stueck(name, inhalt):
        return struct.pack(">I", len(inhalt)) + name + inhalt + struct.pack(">I", zlib.crc32(name + inhalt))
    kopf = struct.pack(">IIBBBBB", len(zeilen[0]), len(zeilen), 8, 6, 0, 0, 0)
    roh = b"".join(b"\0" + bytes(c for p in z for c in p) for z in zeilen)
    return b"\x89PNG\r\n\x1a\n" + stueck(b"IHDR", kopf) + stueck(b"IDAT", zlib.compress(roh, 9)) + stueck(b"IEND", b"")


def blaues_grau(d):
    """Kleine Zeichen, die nur aus Googles Blau bestehen (Tab-Symbole der eigenen Seiten): in Grau, sonst None."""
    b, h = png_groesse(d)
    zeilen = png_punkte(d) if b == h <= 64 else None
    deckend = [p for z in zeilen or [] for p in z if p[3] > 60]
    if not deckend or any(not (bl > g > r and bl - r > 90) for r, g, bl, _ in deckend):
        return None
    # Mittleres Grau: Dasselbe Bild steht auf hellen und auf dunklen Tabs.
    return png_schreibe([[(118, 118, 118, a) for _, _, _, a in z] for z in zeilen])


def felder(zeilen, breit, n=8):
    """Mittlere Farben in n mal n Feldern der linken „breit" Spalten."""
    h, aus = len(zeilen), []
    for fy in range(n):
        for fx in range(n):
            p = [q for z in zeilen[fy * h // n:(fy + 1) * h // n] for q in z[fx * breit // n:(fx + 1) * breit // n]]
            aus += [sum(q[i] for q in p) / len(p) for i in range(3)]
    return aus


def aehnlich(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def zeichen_tauschen(teile, muster, eigenes, bericht):
    """Quadratische Zeichen und Schriftzüge mit dem Zeichen links gegen unsere tauschen."""
    for n, d in teile.items():
        if d[:4] != b"\x89PNG":
            continue
        grau = blaues_grau(d)
        if grau:
            teile[n], bericht["grau"] = grau, bericht.get("grau", 0) + 1
            continue
        b, h = png_groesse(d)
        zug = 4.2 * h < b < 6 * h
        if not (zug or b == h) or not 16 <= h <= 256:
            continue
        zeilen = png_zeilen(d)
        if not zeilen or min(aehnlich(felder(zeilen, h), m) for m in muster) > (30 if zug else 16):
            continue
        name = f"{b}x{h}"
        if zug:  # weiße Schrift für dunklen Grund oder dunkle für hellen?
            rest = [q[0] for z in zeilen for q in z[h * 5 // 4:] if q[0] != 128]
            name += "-weiss" if rest and sum(rest) / len(rest) > 128 else "-schwarz"
        neu = eigenes(name)
        if neu:
            teile[n], bericht["zeichen"] = neu, bericht.get("zeichen", 0) + 1
        else:
            hinweis(f"kein eigenes Zeichen {name}")


# --- Texte ---------------------------------------------------------------------------------------
# Was Google gehört und so heißt, behält seinen Namen; „Chromium" bleibt in „Über" als Herkunft.
BLEIBT = re.compile(
    r"Chrome[ -]?Web[ -]?Store|Chrome Root (?:Store|Program)|Chrome ?OS\w*|Chromebooks?|Chromecasts?|Chrome Enterprise(?: \w+)?"
    r"|Chrome Remote Desktop|Chrome DevTools|>Chromium</a>|(?:https?|chrome)://\S+")
NAME = re.compile(r"(?:Google[  ])?Chrom(?:e|ium)(?![a-zA-Z])(-?)")


def text_neu(s, name):
    """Ersetzt den Namen, aber nicht in Eigennamen anderer. Rückgabe: neuer Text."""
    if "Chrom" not in s or ("Chromium" in s and "{0,date,y}" in s):
        return s

    def namen(stueck):
        # „Zypher-Browser-Daten", nicht „Zypher Browser-Daten".
        return NAME.sub(lambda m: name.replace(" ", "-") + "-" if m.group(1) else name, stueck)

    aus, o = [], 0
    for m in BLEIBT.finditer(s):
        aus += [namen(s[o:m.start()]), m.group(0)]
        o = m.end()
    return "".join(aus) + namen(s[o:])


def nummern(ordner):
    """Name -> Nummer. Die Liste liegt nur den Übersetzungen bei, gilt aber für alle."""
    for sprache in ("de", "en-GB"):
        try:
            with open(f"{ordner}/{sprache}.pak.info", encoding="utf-8") as f:
                return {z.split(",", 1)[0]: int(z.split(",", 2)[1]) for z in f if z.count(",") >= 2}
        except OSError:
            continue
    return {}


def texte_umbauen(quelle, ziel, name, eigene, ids, bericht):
    kodierung, teile, gleich = pak_lies(quelle)
    sprache = os.path.basename(quelle)[:-4]
    satz = {**eigene.get("*", {}), **eigene.get(sprache.split("-")[0], {})}
    # Doppelte Texte teilen sich einen Eintrag. Bekommt einer davon einen eigenen Text, muss er heraus.
    reihe = sorted(teile)
    eigen = {}
    for schluessel, wert in satz.items():
        if schluessel in ids:
            eigen[ids[schluessel]] = wert.replace("@NAME@", name).encode()
        elif ids:
            hinweis(f"Text {schluessel} gibt es nicht mehr")
    doppelt = {a: reihe[i] for a, i in gleich}
    for n, d in teile.items():
        if b"Chrom" in d:
            neu = text_neu(d.decode("utf-8"), name).encode()
            if neu != d:
                teile[n], bericht["texte"] = neu, bericht.get("texte", 0) + 1
    for n, wert in eigen.items():
        if n in teile:
            for a in [a for a, z in doppelt.items() if z == n and a not in eigen]:
                teile[a] = teile[n]
                del doppelt[a]
                for b in [b for b, z in doppelt.items() if z == n and b not in eigen]:
                    doppelt[b] = a
                break
        doppelt.pop(n, None)
        teile[n] = wert
    stelle = {n: i for i, n in enumerate(sorted(teile))}
    pak_schreib(ziel, kodierung, teile, sorted((a, stelle[z]) for a, z in doppelt.items()))


# Die KI-Rubrik der Einstellungen führt zu nichts: Debian baut Chromium ohne KI-Funktionen.
# Danach Googles Dunkelgrau, das nicht über Variablen kommt, ohne Blaustich.
SEITEN = [(re.compile(suche, re.I), ersatz, erwartet) for suche, ersatz, erwartet in (
    (rb"loadTimeData\.getBoolean\(['\"]showAiPage['\"]\)", b"false", 3),
    (rb"#202124\b", b"#1f1f1f", 20),
    (rb"#292a2d\b", b"#2a2a2a", 3),
    (rb"#3c4043\b", b"#404040", 20),
    (rb"rgb\(32, ?33, ?36\)", b"rgb(31, 31, 31)", 5),
    (rb"rgb\(41, ?42, ?45\)", b"rgb(42, 42, 42)", 2),
    (rb"rgb\(60, ?64, ?67\)", b"rgb(64, 64, 64)", 4),
    (rb'(<div id="profile-row") class=', rb'\1 style="display:none" class=', 1),  # Einstellungen: Name und Bild
)]
# Das weiße Zeichen, das im Dunklen oben links in den Einstellungen steht: erkannt am Anfang seines Pfads.
WEISSES_ZEICHEN = b"M5.225 10.265A6.996 6.996 0 0 1 12 5h9.733"


def seiten_umbauen(teile, daten, bericht):
    """Die eigenen Seiten des Browsers: Schrift und Farben über eine gemeinsame CSS-Datei."""
    treffer = [0] * len(SEITEN)
    for k, d in teile.items():
        if d[:2] not in (b"\x1f\x8b", b"\x1e\x9b") and b"\0" in d[:64]:
            continue
        offen = neu = entpackt(d)
        if b"url(//resources/roboto/roboto-regular.woff2)" in offen and len(offen) < 4000:
            with open(f"{daten}/seiten.css", "rb") as f:
                neu, bericht["seitenschrift"] = f.read(), bericht.get("seitenschrift", 0) + 1
        elif WEISSES_ZEICHEN in offen and len(offen) < 1000:
            with open(f"{daten}/symbol-weiss.svg", "rb") as f:
                neu, bericht["svg"] = f.read(), bericht.get("svg", 0) + 1
        elif b"$i18n{incognitoTabHeading}" in offen:
            with open(f"{daten}/privat.html", encoding="utf-8") as f:
                neu = f.read().replace("@STARTSEITE@", kennung(f"{daten}/startseite"))
            with open(f"{daten}/symbol-weiss.svg", "rb") as f:
                neu = neu.replace("@ZEICHEN@", base64.b64encode(f.read()).decode()).encode()
            bericht["privat"] = 1
        for i, (suche, ersatz, _) in enumerate(SEITEN):
            neu, n = suche.subn(ersatz, neu)
            treffer[i] += n
        if neu is not offen and neu != offen:
            teile[k] = gzip.compress(neu, mtime=0) if d[:2] in (b"\x1f\x8b", b"\x1e\x9b") else neu
    if not bericht.get("seitenschrift"):
        hinweis("gemeinsame Schriftdatei der eigenen Seiten nicht gefunden")
    if not bericht.get("privat"):
        hinweis("Seite des privaten Fensters nicht gefunden")
    for n, (suche, _, erwartet) in zip(treffer, SEITEN):
        if n < erwartet:
            hinweis(f"{suche.pattern!r} kommt nur {n}-mal vor")


# --- Vorgaben für ein neues Profil ----------------------------------------------------------------

def kennung(ordner):
    """So bildet Chromium die Kennung einer Erweiterung aus dem Schlüssel in ihrem Manifest."""
    with open(f"{ordner}/manifest.json", encoding="utf-8") as f:
        schluessel = base64.b64decode(json.load(f)["key"])
    return "".join(chr(97 + int(c, 16)) for c in hashlib.sha256(schluessel).hexdigest()[:32])


def lies_einstellungen(pfad):
    werte = {}
    with open(pfad, encoding="utf-8") as f:
        for z in f:
            if "=" in z and not z.startswith("#"):
                k, v = z.rstrip("\n").split("=", 1)
                werte[k.strip()] = v.strip()
    return werte


def vorgaben(daten, werte):
    with open(f"{daten}/vorgaben.json", encoding="utf-8") as f:
        v = json.load(f)
    with open(f"{daten}/suchmaschinen.json", encoding="utf-8") as f:
        suche = json.load(f)

    def ja(schluessel):
        return werte.get(schluessel, "nein") == "ja"

    ub, st = kennung(f"{daten}/ublock"), kennung(f"{daten}/startseite")
    v["extensions"]["settings"] = {ub: {"incognito": True}, st: {"incognito": True}}
    v["extensions"]["pinned_extensions"] = [ub]
    v["newtab_page_location_override"] = f"chrome-extension://{st}/start.html"
    v["vertical_tabs"] = {"enabled": werte.get("TABS") == "seitlich"}
    v["session"] = {"restore_on_startup": 1 if werte.get("START") == "weiter" else 5}
    v["search"] = {"suggest_enabled": ja("SUCHVORSCHLAEGE")}
    v["bookmark_bar"] = {"show_on_all_tabs": ja("LESEZEICHENLEISTE")}
    wahl = suche.get(werte.get("SUCHE", ""))
    if wahl:
        v["default_search_provider_data"] = {"template_url_data": wahl}
    else:
        hinweis(f"Suchmaschine {werte.get('SUCHE')} steht nicht in suchmaschinen.json")
    return v


# --- Zusammenbau ----------------------------------------------------------------------------------

def stand(chromium, daten):
    """Ändert sich Debians Programm oder etwas von uns, ändert sich der Stand."""
    h = hashlib.sha256()
    for wurzel in (chromium, f"{chromium}/locales"):
        for n in sorted(os.listdir(wurzel)):
            p = os.path.join(wurzel, n)
            if os.path.isfile(p) and not n.endswith(".info"):
                s = os.stat(p)
                h.update(f"{n} {s.st_size} {int(s.st_mtime)}\n".encode())
    for n in sorted(os.listdir(daten)):
        p = os.path.join(daten, n)
        if os.path.isfile(p):
            with open(p, "rb") as f:
                h.update(f.read())
    with open(os.path.realpath(__file__), "rb") as f:
        h.update(f.read())
    return h.hexdigest()[:16]


def verknuepfe(quelle, ziel):
    try:
        os.link(quelle, ziel)
    except OSError:  # anderes Dateisystem
        shutil.copy2(quelle, ziel)


# AvatarToolbarButtonInterface::CanShowForProfile fragt vier Arten von Profil ab: privat (1), Gast (2),
# abgeschottet (6), gewöhnlich (0). Aus der 0 im letzten Vergleich wird 127, eine Art, die es nicht gibt.
# Damit fehlt der Knopf nur im gewöhnlichen Fenster; das private zeigt weiter, dass es privat ist.
# Eine Einstellung dafür hat Chromium nicht. Die Gruppe im Muster ist das eine Byte.
_X = rb"\x48\x8d\x35.{4}\x48\x89\xdf\xe8.{4}\x48\x85\xc0\x74."  # lea rsi; mov rdi,rbx; call; test rax; je
_A = rb".{3}[\x90\xb0\xd0\xf0].{3}\x91\xe0\x03\x13\xaa.{3}[\x94-\x97].{3}\xb4\x08\x08\x40\xb9"  # adrp; add; mov; bl; cbz; ldr
KNOPF = {
    62: (re.compile(rb"\x83\x78\x08\x01\x74." + _X + rb"\x83\x78\x08\x02\x74." + _X + rb"\x83\x78\x08\x06\x74."
                    + _X + rb"\x83\x78\x08(\x00)\x41\x0f\x94\xc6", re.S), b"\x7f"),
    # cmp w8,#0 ist 1f 01 00 71, cmp w8,#127 ist 1f fd 01 71: hier sind es zwei Byte desselben Befehls.
    183: (re.compile(rb"\x08\x08\x40\xb9\x1f\x05\x00\x71.{4}" + _A + rb"\x1f\x09\x00\x71.{4}" + _A
                     + rb"\x1f\x19\x00\x71.{4}.{20}" + _A + rb"\x1f(\x01\x00)\x71\xe0\x17\x9f\x1a", re.S), b"\xfd\x01"),
}
FICLONE = 0x40049409


def profilknopf(quelle, ziel, bericht):
    """Kopiert das Programm ohne Platzverbrauch und nimmt den Knopf heraus. False: Es gibt keine Kopie."""
    with open(quelle, "rb") as q:
        with mmap.mmap(q.fileno(), 0, access=mmap.ACCESS_READ) as m:
            muster, ersatz = KNOPF.get(struct.unpack_from("<H", m, 18)[0], (None, None))
            stellen = [t.start(1) for t in muster.finditer(m)] if muster else []
        # Lieber ein Knopf zu viel als ein Eingriff an der falschen Stelle.
        if len(stellen) != 1:
            hinweis(f"Stelle für den Profil-Knopf {len(stellen)}-mal gefunden, er bleibt")
            return False
        bericht["profilknopf"] = 1
        try:
            with open(ziel, "xb") as z:
                fcntl.ioctl(z.fileno(), FICLONE, q.fileno())
                z.seek(stellen[0])
                z.write(ersatz)
            os.chmod(ziel, 0o755)
        except OSError:  # kein btrfs: 330 MB für einen Knopf sind es nicht wert
            if os.path.exists(ziel):
                os.unlink(ziel)
            return False
    return True


def umbau(chromium, daten, ziel, symbol):
    werte = lies_einstellungen(f"{daten}/einstellungen.conf")
    name, bericht = werte["NAME"], {}
    os.makedirs(f"{ziel}/locales")
    eigene_paks = {"resources.pak", "chrome_100_percent.pak", "chrome_200_percent.pak"}
    for n in sorted(os.listdir(chromium)):
        p = f"{chromium}/{n}"
        if n in eigene_paks or n == "chrome-sandbox" or not os.path.isfile(p):
            continue
        if n != "chromium":
            verknuepfe(p, f"{ziel}/{n}")
        elif not profilknopf(p, f"{ziel}/zypher-browser", bericht):
            verknuepfe(p, f"{ziel}/zypher-browser")
    # Hier sucht Chromium den Kopierschutz. kopierschutz.py holt ihn; bis dahin führt der Verweis ins Leere.
    os.symlink("/var/lib/zypher-browser/WidevineCdm", f"{ziel}/WidevineCdm")

    muster = []
    for g in (16, 24, 32, 48, 64, 128, 256):
        try:
            with open(f"{symbol}/{g}x{g}/apps/chromium.png", "rb") as f:
                zeilen = png_zeilen(f.read())
                muster += [felder(zeilen, g)] if zeilen else []
        except OSError:
            pass

    def eigenes(bild):
        try:
            with open(f"{daten}/zeichen/{bild}.png", "rb") as f:
                return f.read()
        except OSError:
            return None

    if not muster:
        hinweis("Debians Programmsymbol fehlt, die Zeichen bleiben")
    with open(f"{daten}/symbol.svg", "rb") as f:
        eigenes_svg = f.read()
    for n in sorted(eigene_paks):
        kodierung, teile, gleich = pak_lies(f"{chromium}/{n}")
        if muster:
            zeichen_tauschen(teile, muster, eigenes, bericht)
        if n == "resources.pak":
            seiten_umbauen(teile, daten, bericht)
            for k, d in teile.items():
                if len(d) < 4000:
                    offen = entpackt(d)
                    # Das Zeichen als SVG: genau diese vier Blautöne, dazu Weiß.
                    farben = {f.lower() for f in re.findall(rb"#[0-9a-fA-F]{6}\b", offen)}
                    if offen.lstrip()[:4] == b"<svg" and farben == {b"#669df6", b"#aecbfa", b"#1a73e8", b"#1967d2"}:
                        teile[k], bericht["svg"] = eigenes_svg, bericht.get("svg", 0) + 1
        pak_schreib(f"{ziel}/{n}", kodierung, teile, gleich)

    with open(f"{daten}/texte.json", encoding="utf-8") as f:
        eigene = json.load(f)
    ids = nummern(f"{chromium}/locales")
    for n in sorted(os.listdir(f"{chromium}/locales")):
        p, z = f"{chromium}/locales/{n}", f"{ziel}/locales/{n}"
        if not n.endswith(".pak"):
            continue
        if os.path.getsize(p) < 1000:  # leere Fassungen je Anrede
            verknuepfe(p, z)
            continue
        try:
            texte_umbauen(p, z, name, eigene, ids, bericht)
        except (ValueError, IndexError, struct.error, UnicodeDecodeError) as f:
            hinweis(f"{n}: {f}; bleibt, wie sie ist")
            verknuepfe(p, z)

    with open(f"{ziel}/vorgaben.json", "w", encoding="utf-8") as f:
        json.dump(vorgaben(daten, werte), f, ensure_ascii=False)
    s = os.stat(f"{chromium}/chromium")
    with open(f"{ziel}/stand", "w", encoding="utf-8") as f:
        f.write(f"{s.st_size} {int(s.st_mtime)}\n")
    return bericht


def in_gebrauch(ordner):
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            if os.readlink(f"/proc/{pid}/exe").startswith(ordner + "/"):
                return True
        except OSError:
            pass
    return False


def aufraeumen(wurzel):
    """Alte Sätze löschen, aber keinen, aus dem noch ein Browser läuft."""
    jetzt = os.path.realpath(f"{wurzel}/app")
    for n in os.listdir(wurzel):
        p = f"{wurzel}/{n}"
        if n.startswith("satz-") and p != jetzt and not in_gebrauch(p):
            shutil.rmtree(p, ignore_errors=True)


def veraltetes_abschalten(wurzel, chromium):
    """Ist der Umbau gescheitert, darf kein altes Chromium weiterlaufen: Ohne „app" startet Debians aktuelles."""
    app = f"{wurzel}/app"
    try:
        s = os.stat(f"{chromium}/chromium")
        with open(f"{app}/stand", encoding="utf-8") as f:
            aktuell = f.read() == f"{s.st_size} {int(s.st_mtime)}\n"
    except OSError:
        aktuell = False
    if os.path.islink(app) and not aktuell:
        os.unlink(app)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--chromium", default="/usr/lib/chromium")
    a.add_argument("--symbol", default="/usr/share/icons/hicolor")
    a.add_argument("--daten", default="/usr/share/zypher-browser")
    a.add_argument("--wurzel", default="/usr/lib/zypher-browser")
    a.add_argument("--streng", action="store_true", help="jeder Hinweis ist ein Fehler (beim Bauen)")
    a.add_argument("--aufraeumen", action="store_true", help="nur alte Sätze löschen")
    o = a.parse_args()
    if o.aufraeumen:
        aufraeumen(o.wurzel)
        return 0
    try:
        satz = f"{o.wurzel}/satz-{stand(o.chromium, o.daten)}"
    except Exception:
        veraltetes_abschalten(o.wurzel, o.chromium)
        raise
    if os.path.realpath(f"{o.wurzel}/app") == satz and os.path.exists(f"{satz}/stand"):
        aufraeumen(o.wurzel)
        return 0
    os.makedirs(o.wurzel, exist_ok=True)
    shutil.rmtree(satz, ignore_errors=True)
    try:
        bericht = umbau(o.chromium, o.daten, satz, o.symbol)
    except Exception:
        shutil.rmtree(satz, ignore_errors=True)
        veraltetes_abschalten(o.wurzel, o.chromium)
        raise
    # In einem Zug umschalten: Wer gerade startet, sieht den alten oder den neuen Satz, nie einen halben.
    neu = f"{o.wurzel}/app.neu"
    if os.path.lexists(neu):
        os.unlink(neu)
    os.symlink(os.path.basename(satz), neu)
    if os.path.isdir(f"{o.wurzel}/app") and not os.path.islink(f"{o.wurzel}/app"):
        shutil.rmtree(f"{o.wurzel}/app")  # die frühere Fassung auf Firefox-Basis
    os.replace(neu, f"{o.wurzel}/app")
    aufraeumen(o.wurzel)
    # So viele Zeichen steckten in 156. Werden es weniger, erkennt der Vergleich eines nicht mehr.
    if bericht.get("zeichen", 0) < 18 or bericht.get("svg", 0) < 3 or bericht.get("grau", 0) < 12:
        hinweis(f"weniger Zeichen ersetzt als erwartet: {bericht}")
    print(f"zypher-browser-umbau: fertig, {bericht}")
    return 1 if o.streng and HINWEISE else 0


if __name__ == "__main__":
    sys.exit(main())
