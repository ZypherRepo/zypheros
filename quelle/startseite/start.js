// Nur eine Suchleiste. Gesucht wird mit der Suchmaschine, die in den Einstellungen gewählt ist.
const t = name => chrome.i18n.getMessage(name);
const text = document.getElementById("text");
document.documentElement.lang = chrome.i18n.getUILanguage();
document.title = t("titel");
text.placeholder = t("suchen");
text.ariaLabel = t("suchen");
document.querySelector("button").ariaLabel = t("los");
if (chrome.extension.inIncognitoContext) {
  const p = document.getElementById("privat");
  p.textContent = t("privat");
  p.hidden = false;
}

addEventListener("message", e => {
  if (e.source === parent && e.data === "tippen") text.focus();
});

// „heise.de/news" ist eine Adresse, „was kostet 1.5 l Milch" nicht.
function adresse(s) {
  if (/\s/.test(s)) return null;
  if (/^https?:\/\/./i.test(s)) return s;
  if (!/^(localhost|\d+(\.\d+){3}|([\p{L}\d-]+\.)+[\p{L}]{2,})(:\d+)?([/?#].*)?$/iu.test(s)) return null;
  return (/^(localhost|\d)/.test(s) ? "http://" : "https://") + s;
}

document.getElementById("suche").addEventListener("submit", e => {
  e.preventDefault();
  const s = text.value.trim();
  if (!s) return;
  const ziel = adresse(s);
  // Im privaten Fenster steckt diese Seite in einem Rahmen, darum über den Tab.
  if (ziel) chrome.tabs.update({ url: ziel });
  else chrome.search.query({ text: s, disposition: "CURRENT_TAB" });
});
