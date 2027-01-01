#!/usr/bin/python3 -I
"""Holt Googles Kopierschutz (Widevine) für Netflix, Disney+, Spotify und andere, direkt bei Google.

Wir dürfen die Datei nicht verteilen, darum steckt sie in keinem Paket. Es ist derselbe Weg, den Chrome geht:
Googles Aktualisierungsdienst nennt Fassung und Adresse, das Archiv (CRX3) trägt Googles Unterschrift. Die
Fingerabdrücke der beiden Schlüssel stehen unten; passt einer nicht, wird nichts eingerichtet.
Gesendet werden nur Prozessorart und Fassung von Chromium, keine Kennung des Geräts.
"""
import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
import zipfile

KENNUNG = "oimompecagnajdejgnnjijobebaeigek"
# Damit unterschreibt Google alles, was Chrome nachlädt (kPublisherKeyHash in Chromiums crx_verifier.cc).
HERAUSGEBER = "61f7f2a6bfcf74cd0bc1fe2497cc9b04254c658f79f2145392867ea8366367cf"
DIENST = "https://update.googleapis.com/service/update2/json"
ZIEL = os.environ.get("STATE_DIRECTORY", "/var/lib/zypher-browser")
EINSTELLUNGEN = "/usr/share/zypher-browser/einstellungen.conf"
ARTEN = {"x86_64": ("x64", "linux_x64"), "aarch64": ("arm64", "linux_arm64")}
HOECHSTENS = 80 << 20
ALLE_TAGE = 3


def lies(adresse, daten=None, hoechstens=1 << 20):
    if not adresse.startswith("https://"):
        raise ValueError("nur über https")
    kopf = {"User-Agent": "Mozilla/5.0 (X11; Linux) Chromium"}
    if daten is not None:
        kopf["Content-Type"] = "application/json"
    with urllib.request.urlopen(urllib.request.Request(adresse, daten, kopf), timeout=30) as f:
        d = f.read(hoechstens + 1)
    if len(d) > hoechstens:
        raise ValueError("Antwort zu groß")
    return d


def chromium():
    aus = subprocess.run(["dpkg-query", "-W", "-f", "${Version}", "chromium"], capture_output=True, text=True).stdout
    return aus.split(":")[-1].split("-")[0] or "156.0.0.0"


def frage(art):
    v = chromium()
    antwort = lies(DIENST, json.dumps({"request": {
        "@os": "linux", "@updater": "chromium", "acceptformat": "crx3", "arch": art, "nacl_arch": art, "dedup": "cr",
        "app": [{"appid": KENNUNG, "enabled": True, "updatecheck": {}, "version": "0.0.0.0"}],
        "os": {"arch": art, "platform": "Linux"}, "prodversion": v, "updaterversion": v, "protocol": "3.1",
        "requestid": f"{{{uuid.uuid4()}}}", "sessionid": f"{{{uuid.uuid4()}}}"}}).encode())
    app = json.loads(antwort[antwort.index(b"{"):])["response"]["app"][0]  # davor steht )]}'
    u = app["updatecheck"]
    if u["status"] != "ok":
        raise ValueError(f"Google bietet nichts an: {u['status']}")
    paket = u["manifest"]["packages"]["package"][0]
    if "/" in paket["name"] or not all(t.isdigit() for t in u["manifest"]["version"].split(".")):
        raise ValueError("unerwartete Antwort")
    adressen = [x["codebase"] + paket["name"] for x in u["urls"]["url"] if x["codebase"].startswith("https://")]
    return u["manifest"]["version"], adressen, paket["hash_sha256"]


# --- Unterschrift ---------------------------------------------------------------------------------

def felder(d):
    """Protobuf: (Nummer, Inhalt) für Felder mit Länge; andere kommen hier nicht vor."""
    o = 0

    def zahl():
        nonlocal o
        w = s = 0
        while True:
            b = d[o]
            o += 1
            w |= (b & 127) << s
            s += 7
            if b < 128:
                return w
    while o < len(d):
        kopf = zahl()
        if kopf & 7 != 2:
            raise ValueError("unerwarteter Kopf")
        n = zahl()
        if o + n > len(d):
            raise ValueError("Kopf abgeschnitten")
        yield kopf >> 3, d[o:o + n]
        o += n


def stimmt(schluessel, unterschrift, inhalt):
    """Prüft mit openssl; das ist immer da, ca-certificates braucht es."""
    with tempfile.TemporaryDirectory() as t:
        for n, w in (("s", schluessel), ("u", unterschrift), ("i", inhalt)):
            with open(f"{t}/{n}", "wb") as f:
                f.write(w)
        return subprocess.run(["openssl", "dgst", "-sha256", "-verify", f"{t}/s", "-keyform", "DER", "-signature",
                               f"{t}/u", f"{t}/i"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def archiv(crx):
    """Prüft beide Unterschriften, die auch Chromium verlangt, und gibt das Archiv zurück."""
    if crx[:4] != b"Cr24" or struct.unpack_from("<I", crx, 4)[0] != 3:
        raise ValueError("kein CRX3")
    lang = struct.unpack_from("<I", crx, 8)[0]
    kopf, zip_teil = crx[12:12 + lang], crx[12 + lang:]
    teile = list(felder(kopf))
    unterschrieben = b"".join(w for n, w in teile if n == 10000)
    inhalt = b"CRX3 SignedData\0" + struct.pack("<I", len(unterschrieben)) + unterschrieben + zip_teil
    fehlt = {"Kennung", "Herausgeber"}
    for n, w in teile:
        if n not in (2, 3):  # RSA, ECDSA
            continue
        beweis = dict(felder(w))
        if not stimmt(beweis[1], beweis[2], inhalt):
            raise ValueError("Googles Unterschrift stimmt nicht")
        finger = hashlib.sha256(beweis[1]).hexdigest()
        if finger == HERAUSGEBER:
            fehlt.discard("Herausgeber")
        if "".join(chr(97 + int(c, 16)) for c in finger[:32]) == KENNUNG:
            fehlt.discard("Kennung")
    if fehlt:
        raise ValueError("Googles Unterschrift fehlt: " + ", ".join(sorted(fehlt)))
    return zip_teil


# --- Einrichten -----------------------------------------------------------------------------------

def richte_ein(zip_teil, fassung, ordner):
    wohin = f"{ZIEL}/{fassung}"
    halb = f"{ZIEL}/halb"
    shutil.rmtree(halb, ignore_errors=True)
    os.makedirs(f"{halb}/_platform_specific/{ordner}")
    kern = f"_platform_specific/{ordner}/libwidevinecdm.so"
    with zipfile.ZipFile(io.BytesIO(zip_teil)) as z:
        da = set(z.namelist())
        for n in ("manifest.json", kern, "LICENSE", "LICENSE.txt", kern + ".sig"):
            if n in da:
                if z.getinfo(n).file_size > HOECHSTENS:
                    raise ValueError(f"{n} ist zu groß")
                with open(f"{halb}/{n}", "wb") as f:
                    f.write(z.read(n))
                    os.fsync(f.fileno())
            elif n in ("manifest.json", kern):
                raise ValueError(f"{n} fehlt")
    with open(f"{halb}/manifest.json", encoding="utf-8") as f:
        if json.load(f)["version"] != fassung:
            raise ValueError("Fassung passt nicht")
    shutil.rmtree(wohin, ignore_errors=True)
    os.rename(halb, wohin)
    # In einem Zug umschalten. Ein laufender Browser hat die alte Datei schon geladen.
    neu = f"{ZIEL}/WidevineCdm.neu"
    if os.path.lexists(neu):
        os.unlink(neu)
    os.symlink(fassung, neu)
    os.replace(neu, f"{ZIEL}/WidevineCdm")
    for n in os.listdir(ZIEL):
        if n[0].isdigit() and n != fassung:
            shutil.rmtree(f"{ZIEL}/{n}", ignore_errors=True)


def main():
    os.umask(0o022)
    with open(EINSTELLUNGEN, encoding="utf-8") as f:
        an = "KOPIERSCHUTZ=ja\n" in f.readlines()
    if not an or os.uname().machine not in ARTEN:
        return 0
    art, ordner = ARTEN[os.uname().machine]
    os.makedirs(ZIEL, exist_ok=True)
    try:
        jetzt = os.readlink(f"{ZIEL}/WidevineCdm")
        vollstaendig = os.path.exists(f"{ZIEL}/{jetzt}/_platform_specific/{ordner}/libwidevinecdm.so")
        alt = time.time() - os.path.getmtime(f"{ZIEL}/gefragt")
    except OSError:
        jetzt, vollstaendig, alt = "", False, 0
    if vollstaendig and 0 <= alt < ALLE_TAGE * 86400 and "--jetzt" not in sys.argv:
        return 0
    fassung, adressen, summe = frage(art)
    if not vollstaendig or jetzt != fassung:
        fehler = None
        for a in adressen:
            try:
                crx = lies(a, hoechstens=HOECHSTENS)
                if hashlib.sha256(crx).hexdigest() != summe:
                    raise ValueError("Prüfsumme stimmt nicht")
                break
            except (OSError, ValueError) as e:
                fehler = e
        else:
            raise fehler or ValueError("keine Adresse")
        richte_ein(archiv(crx), fassung, ordner)
        print(f"Kopierschutz {fassung} eingerichtet; er gilt ab dem nächsten Start des Browsers")
    with open(f"{ZIEL}/gefragt", "w"):
        pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, IndexError, struct.error, zipfile.BadZipFile) as e:
        print(f"Kopierschutz nicht geholt: {e}", file=sys.stderr)
        sys.exit(1)
