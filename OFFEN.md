# Offen (1.1.2027)
Entschieden: Name „Zypher Browser", Tabs oben (seitlich per Rechtsklick auf die Tableiste), Google, Start mit den letzten Tabs, Kopierschutz von selbst.

Kopierschutz (Widevine für Netflix, Disney+, Spotify): `quelle/kopierschutz.py` lädt ihn auf dem Gerät direkt bei Google, geprüft an den beiden Unterschriften, die auch Chromium verlangt. Google bietet ihn für x64 und arm64 an. Die Datei gehört nie in Paket, Repo oder Depot. Prüfen: `tests/kopierschutz-test.py`. Er läuft nur auf Seiten mit https oder von 127.0.0.1, nicht aus lokalen Dateien. Wie bei Chrome auf Linux ohne Hardwareschutz, die Dienste begrenzen darum meist die Auflösung.

Passwörter und Cookies liegen wie bei Chrome im Schlüsselbund, in ZypherOS ab 2.5.14 also bei ZE.

Noch nicht gebaut:
- Eigener Google-API-Schlüssel. Ohne ihn sperrt Chromium das Übersetzen von Seiten und die Warnung vor gefährlichen Seiten (Safe Browsing). Debian hat Schlüssel in `/etc/chromium.d/apikeys`, die sind aber Debian zugeteilt. Schadseiten sperrt zum Teil der Werbeblocker (Listen ublock-badware, urlhaus).
- Übernehmen aus Chrome: Passwörter, die Chrome im Schlüsselbund verschlüsselt hat (v11), bleiben zurück; die Ergebnisseite sagt das.
- Kameras an einem Bildprozessor (Intel IPU) brauchen den Weg über PipeWire; am Gerät ansehen.

Regelmäßig nötig:
- Die Filterlisten des Werbeblockers kommen nur mit einem neuen Paket: Fassung und Prüfsumme in `tests/holen.sh` erhöhen und bauen, etwa jeden Monat.
- Listen gesperrter Zertifikate kommen nur mit Debians chromium, weil wir das Nachladen von Google abschalten.

Geht nicht ohne eigenen Bau von Chromium:
- Einrast-Auswahl am Maximieren-Knopf, Form der Tabs, das Chromium-Zeichen im Adressfeld auf internen Seiten.
- Leicht türkiser Stich auf Nebenknöpfen und dem Profil-Knopf; Chromium leitet sie aus der Grundfarbe ab und kennt kein reines Grau.
- Privates Fenster bei hellem System: Inhalt dunkel, Tableiste hell.
- „Hilfe" in „Über" führt zu Googles Hilfe.

Noch nie geprüft: Hardware-Video auf einem echten Gerät (`chrome://gpu`), Firefox-Passwörter übernehmen.
