#!/usr/bin/python3 -I
"""Prüft kopierschutz.py: beide Architekturen echt von Google, dazu veränderte Archive. Braucht Netz."""
import importlib.util
import os
import struct
import sys
import tempfile

HIER = os.path.dirname(os.path.realpath(__file__))
s = importlib.util.spec_from_file_location("k", f"{HIER}/../quelle/kopierschutz.py")
k = importlib.util.module_from_spec(s)
sys.dont_write_bytecode = True
s.loader.exec_module(k)
schlecht = 0


def pruefe(was, gut):
    global schlecht
    schlecht += not gut
    print("gut     " if gut else "SCHLECHT", was)


def abgelehnt(crx):
    try:
        k.archiv(crx)
    except (ValueError, KeyError, IndexError, struct.error) as e:
        return str(e) or True
    return False


for art, ordner in k.ARTEN.values():
    fassung, adressen, summe = k.frage(art)
    crx = k.lies(adressen[-1], hoechstens=k.HOECHSTENS)
    z = k.archiv(crx)
    pruefe(f"{art}: Fassung {fassung}, Unterschriften stimmen", z[:2] == b"PK")
    with tempfile.TemporaryDirectory() as t:
        k.ZIEL = t
        k.richte_ein(z, fassung, ordner)
        so = f"{t}/WidevineCdm/_platform_specific/{ordner}/libwidevinecdm.so"
        maschine = open(so, "rb").read(20)[18]
        pruefe(f"{art}: richtige Prozessorart", maschine == {"x64": 0x3E, "arm64": 0xB7}[art])
        k.richte_ein(z, fassung, ordner)
        pruefe(f"{art}: noch einmal einrichten geht, nichts bleibt liegen", sorted(os.listdir(t)) == [fassung, "WidevineCdm"])
lang = struct.unpack_from("<I", crx, 8)[0]
for was, o in (("Inhalt", len(crx) // 2), ("Ende", len(crx) - 1), ("Unterschrift", 12 + 400)):
    d = bytearray(crx)
    d[o] ^= 1
    pruefe(f"verändert: {was} wird abgelehnt", abgelehnt(bytes(d)))
teile = list(k.felder(crx[12:12 + lang]))


def kopf(feldliste):
    aus = b""
    for n, w in feldliste:
        for zahl in (n << 3 | 2, len(w)):
            while zahl > 127:
                aus += bytes([zahl & 127 | 128])
                zahl >>= 7
            aus += bytes([zahl])
        aus += w
    return crx[:8] + struct.pack("<I", len(aus)) + aus + crx[12 + lang:]


pruefe("neu zusammengesetzt bleibt gültig", not abgelehnt(kopf(teile)))
pruefe("ohne Herausgeber abgelehnt", "Herausgeber" in str(abgelehnt(kopf([t for t in teile if t[0] != 3]))))
pruefe("ohne Kennung abgelehnt", "Kennung" in str(abgelehnt(kopf([t for t in teile if t[0] != 2]))))
pruefe("ohne alles abgelehnt", abgelehnt(crx[:8] + struct.pack("<I", 0) + crx[12 + lang:]))
pruefe("abgeschnitten abgelehnt", abgelehnt(crx[:300]))
print("alles gut" if not schlecht else f"{schlecht} schlecht")
sys.exit(bool(schlecht))
