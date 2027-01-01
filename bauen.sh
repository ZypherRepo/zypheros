#!/bin/bash
# Baut zypher-browser_*_all.deb nach ota/pool. Ein Paket für amd64 und arm64: Es enthält keinen
# Maschinencode, der kommt aus Debians chromium.
#
#   ./bauen.sh                Fassung aus „fassung" plus Datum
#   PROBE=ordner ./bauen.sh   prüft den Umbau zusätzlich gegen ein ausgepacktes chromium (tests/holen.sh)
set -euo pipefail
HIER="$(cd "$(dirname "$0")" && pwd -P)"
wert() { sed -n "s/^$1=//p" "$HIER/einstellungen.conf"; }
VERSION="$(cat "$HIER/fassung")+$(date -u +%Y%m%d%H%M${SEKUNDE:+%S})"
umask 022
S="$(mktemp -d)"; trap 'rm -rf "$S"' EXIT; chmod 755 "$S"
P="$S/paket"; D="$P/usr/share/zypher-browser"
mkdir -p "$P/DEBIAN" "$P/usr/bin" "$P/usr/lib/systemd/system" "$D/zeichen" "$P/usr/share/applications" "$P/usr/share/doc/zypher-browser"
UBOL="$(sed -n 's/^UBOL=\([^;]*\);.*/\1/p' "$HIER/tests/holen.sh")"
fuelle() { sed "s/@NAME@/$(wert NAME)/g; s/@VERSION@/$VERSION/; s/@UBOL@/$UBOL/g" "$HIER/$1" > "$2"; }

install -m755 "$HIER/quelle/zypher-browser" "$P/usr/bin/zypher-browser"
install -m755 "$HIER/quelle/umbau.py" "$P/usr/bin/zypher-browser-umbau"
install -m644 "$HIER"/quelle/{texte.json,vorgaben.json,konten.json,suchmaschinen.json,schrift.conf,seiten.css,privat.html,uebernehmen.html,aus-chromium.py,ein-profil.py,symbol.svg,symbol-weiss.svg} "$HIER/einstellungen.conf" "$D/"
cp -r "$HIER/quelle/startseite" "$D/startseite"
install -m755 "$HIER/quelle/kopierschutz.py" "$D/"
for p in xdg-open xdg-email; do install -Dm755 "$HIER/quelle/oeffnen" "$D/hilfe/$p"; done

# Werbeblocker aus der offiziellen Veröffentlichung, Prüfsumme in tests/holen.sh. Einzige Änderung: ein
# Schlüssel im Manifest. Aus ihm folgt die Kennung, die sonst vom Ordner abhinge.
mkdir "$D/ublock"; (cd "$D/ublock"; python3 -I -m zipfile -e "$HIER/laden/ubol/ubol.zip" .)
for e in ublock startseite; do
    python3 -I - "$D/$e/manifest.json" "$HIER/quelle/$e.schluessel" <<'PY'
import json, sys
m = json.load(open(sys.argv[1], encoding="utf-8"))
m["key"] = open(sys.argv[2]).read().strip()
json.dump(m, open(sys.argv[1], "w", encoding="utf-8"), ensure_ascii=False, indent=1)
PY
done

# Unter diesem Namen sucht Chromium das Wörterbuch; die 3-0 gehört dazu.
install -Dm644 "$HIER/laden/woerterbuch/de-DE.bdic" "$D/woerterbuch/de-DE-3-0.bdic"

# Zeichen in den Größen, die in Chromiums Paketdateien vorkommen.
for g in 16 24 32 48 64 128 256; do
    rsvg-convert -w $g "$HIER/quelle/symbol.svg" -o "$D/zeichen/${g}x$g.png"
    [ $g = 24 ] || install -Dm644 "$D/zeichen/${g}x$g.png" "$P/usr/share/icons/hicolor/${g}x$g/apps/zypher-browser.png"
done
install -Dm644 "$HIER/quelle/symbol.svg" "$P/usr/share/icons/hicolor/scalable/apps/zypher-browser.svg"
cp "$D/zeichen/128x128.png" "$D/startseite/zeichen.png"
printf '<fontconfig><dir>%s</dir><cachedir>%s</cachedir></fontconfig>' "$HIER/laden/schrift" "$S/cache" > "$S/fonts.conf"
N="$(wert NAME)"
for f in schwarz:#1a1a1a weiss:#ffffff; do
    for m in 97x22 194x44 171x32 342x64; do
        b=${m%x*}; h=${m#*x}; g=$(((b - h * 5 / 4) * 100 / (${#N} * 57))); [ $g -le $((h / 2)) ] || g=$((h / 2))
        cat > "$S/zug.svg" <<SVG
<svg xmlns="http://www.w3.org/2000/svg" width="$b" height="$h">
  <svg width="$h" height="$h" viewBox="0 0 128 128">$(sed '1d;$d' "$HIER/quelle/symbol.svg")</svg>
  <text x="$((h * 5 / 4))" y="$((h / 2 + g * 36 / 100))" font-family="Inter" font-weight="500" font-size="$g" fill="${f#*:}">$N</text>
</svg>
SVG
        FONTCONFIG_FILE="$S/fonts.conf" rsvg-convert "$S/zug.svg" -o "$D/zeichen/$m-${f%:*}.png"
    done
done

# Aussehen: ein GTK-Thema nur für den Browser, eingeschaltet über ein eigenes dconf-Profil.
T="$P/usr/share/themes/ZypherBrowser"; mkdir -p "$T/gtk-3.0" "$P/usr/share/icons"
install -m644 "$HIER/quelle/thema/index.theme" "$T/"
sed -E 's/@([^@|]*)\|([^@]*)@/\1/g' "$HIER/quelle/thema/thema.css" > "$T/gtk-3.0/gtk.css"
sed -E 's/@([^@|]*)\|([^@]*)@/\2/g' "$HIER/quelle/thema/thema.css" > "$T/gtk-3.0/gtk-dark.css"
cp -r "$HIER/quelle/zeichenthema" "$P/usr/share/icons/ZypherBrowser"
dconf compile "$D/dconf.db" "$HIER/quelle/dconf/werte.d"
install -m644 "$HIER/quelle/dconf/profil" "$D/dconf-profil"

fuelle paket/zypher-browser.desktop "$P/usr/share/applications/zypher-browser.desktop"
fuelle paket/copyright "$P/usr/share/doc/zypher-browser/copyright"
install -m644 "$HIER"/paket/zypher-browser-{aufraeumen.service,kopierschutz.service,kopierschutz.timer} "$P/usr/lib/systemd/system/"
fuelle paket/control "$P/DEBIAN/control"
install -m644 "$HIER/paket/triggers" "$P/DEBIAN/triggers"
install -m755 "$HIER"/paket/{postinst,prerm,postrm} "$P/DEBIAN/"
chmod -R u=rwX,go=rX "$P/usr"
echo "Installed-Size: $(du -sk "$P/usr" | cut -f1)" > "$S/gross"
sed -i "/^Architecture:/r $S/gross" "$P/DEBIAN/control"

if [ -n "${PROBE:-}" ]; then
    rm -rf "$HIER/aus/probe"
    python3 -I "$P/usr/bin/zypher-browser-umbau" --streng --chromium "$PROBE/usr/lib/chromium" --symbol "$PROBE/usr/share/icons/hicolor" --daten "$D" --wurzel "$HIER/aus/probe"
fi
mkdir -p "$HIER/ota/pool"
A="$HIER/ota/pool/zypher-browser_${VERSION}_all.deb"
dpkg-deb --root-owner-group -Zxz --build "$P" "$A" >/dev/null
echo ">> $A ($(stat -c%s "$A") Byte)"
