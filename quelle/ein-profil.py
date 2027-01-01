#!/usr/bin/python3 -I
"""ein-profil.py PROFILORDNER VORGABEN: schaltet neue Profile und den Gastmodus ab und gibt zusätzlichen
Profilen die Vorgaben, die ihnen fehlen. Was jemand selbst eingestellt hat, bleibt; gelöscht wird nichts."""
import json
import os
import sys

ORDNER, VORGABEN = sys.argv[1:3]


def lies(pfad):
    try:
        with open(pfad, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def schreib(pfad, d):
    """Erst daneben, dann in einem Zug: Ein halbes Profil darf es nie geben."""
    neu = pfad + ".zypher"
    with open(os.open(neu, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
        f.flush()
        os.fsync(f.fileno())
    os.replace(neu, pfad)


def ergaenze(da, vorgabe):
    for k, v in vorgabe.items():
        if k not in da:
            da[k] = v
        elif isinstance(v, dict) and isinstance(da[k], dict) and k != "default_search_provider_data":
            ergaenze(da[k], v)


def laeuft():
    """Der Verweis SingletonLock zeigt auf „rechner-nummer"; nach einem Absturz bleibt er liegen."""
    try:
        return os.path.exists("/proc/" + os.readlink(f"{ORDNER}/SingletonLock").rpartition("-")[2])
    except OSError:
        return False


def main():
    allgemein = f"{ORDNER}/Local State"
    stand = lies(allgemein)
    # Vorhanden, aber nicht lesbar: Finger weg, das regelt Chromium selbst.
    if laeuft() or (stand is None and os.path.exists(allgemein)):
        return
    stand = stand or {}
    profil = stand.setdefault("profile", {})
    vorgaben = lies(VORGABEN)
    for name in profil.get("info_cache", {}) if vorgaben else ():
        pfad = f"{ORDNER}/{name}/Preferences"
        einstellungen = lies(pfad)
        if name != "Default" and "/" not in name and einstellungen is not None:
            ergaenze(einstellungen, vorgaben)
            schreib(pfad, einstellungen)
    profil["add_person_enabled"] = profil["browser_guest_enabled"] = False
    schreib(allgemein, stand)


main()
