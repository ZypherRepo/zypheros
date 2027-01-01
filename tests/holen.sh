#!/bin/bash
# holen.sh amd64|arm64 - Debians chromium nach aus/ARCH auspacken und uBlock Origin Lite laden.
set -euo pipefail
HIER="$(cd "$(dirname "$0")/.." && pwd -P)"; A="${1:-amd64}"
UBOL=2026.1228.1533; SUMME=df2da56b58a3322df722771caad81fdf334a482f44254f9f010956d978a7daf0
mkdir -p "$HIER/laden/ubol" "$HIER/laden/chromium"
Z="$HIER/laden/ubol/ubol.zip"
echo "$SUMME  $Z" | sha256sum -c --status 2>/dev/null ||
    curl -sfL -o "$Z" "https://github.com/uBlockOrigin/uBOL-home/releases/download/$UBOL/uBOLite_$UBOL.chromium.zip"
echo "$SUMME  $Z" | sha256sum -c --quiet
# Inter für den Schriftzug mit dem Namen; dem Bauenden muss sie nicht gehören.
if [ ! -f "$HIER/laden/schrift/Inter-Medium.otf" ]; then
    mkdir -p "$HIER/laden/schrift"; d="$(mktemp -d)"
    curl -sf -o "$d/i.deb" http://deb.debian.org/debian/pool/main/f/fonts-inter/fonts-inter_4.1+ds-1_all.deb
    dpkg-deb -x "$d/i.deb" "$d" && cp "$d"/usr/share/fonts/opentype/inter/Inter-Medium.otf "$HIER/laden/schrift/" ; rm -rf "$d"
fi
# Deutsches Wörterbuch aus Chromiums Quellarchiv (LGPL). Sonst holt es der Browser beim ersten Start bei Google.
W="$HIER/laden/woerterbuch/de-DE.bdic"; WS=b9ef682c934e9ce0d4d476115e3ccd2bf17fbc5bb90572c9ebd6c933bf417b25
if ! echo "$WS  $W" | sha256sum -c --status 2>/dev/null; then
    mkdir -p "${W%/*}"
    curl -sf "https://chromium.googlesource.com/chromium/deps/hunspell_dictionaries/+/7829d0c2864eb4a17d3d28e09160621ed1f76728/de-DE-3-1.bdic?format=TEXT" | base64 -d > "$W"
    echo "$WS  $W" | sha256sum -c --quiet
fi
S=http://security.debian.org/debian-security
L="$(mktemp)"; trap 'rm -f "$L"' EXIT
curl -sf "$S/dists/trixie-security/main/binary-$A/Packages.xz" | xz -dc > "$L"
rm -rf "$HIER/aus/$A"; mkdir -p "$HIER/aus/$A"
feld() { awk -v RS= -v p="$1" 'index($0, "Package: " p "\n") == 1' "$L" | sed -n "s/^$2: //p" | tail -1; }
for p in chromium chromium-common chromium-l10n; do
    d="$HIER/laden/chromium/$(basename "$(feld $p Filename)")"
    echo "$(feld $p SHA256)  $d" | sha256sum -c --status 2>/dev/null || curl -sf -o "$d" "$S/$(feld $p Filename)"
    echo "$(feld $p SHA256)  $d" | sha256sum -c --quiet
    dpkg-deb -x "$d" "$HIER/aus/$A"
done
echo ">> $HIER/aus/$A"
