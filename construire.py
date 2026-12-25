#!/usr/bin/env python3
"""Construit le site de documentation des trois plugins Jeedom.

Les textes restent dans les dépôts des plugins (dossier docs/). Ce script
se contente de les convertir en pages HTML statiques, à la racine de ce dépôt.

    python3 construire.py
    python3 construire.py --verifier
    python3 construire.py --depots /chemin/vers/les/clones
    python3 construire.py --branche solarcloudpv=ma-branche

Sans --depots, le script utilise les dépôts voisins s'ils existent, sinon il
les clone depuis GitHub dans un dossier temporaire. La source par défaut est
la branche main ; une autre branche ou une référence peut être indiquée avec
--branche <id>=<référence>.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import markdown

RACINE = Path(__file__).resolve().parent

PLUGINS = [
    {
        "id": "electrolysepiscine",
        "nom": "Électrolyseur piscine",
        "depot": "jeedom-electrolyseur-piscine",
        "dossier": "plugin/electrolysepiscine",
        "docs": "plugin/electrolysepiscine/docs",
        "icone": "plugin/electrolysepiscine/plugin_info/electrolysepiscine_icon.png",
    },
    {
        "id": "solarcloudpv",
        "nom": "Onduleur solaire SolarCloud",
        "depot": "jeedom-solarcloud-pv",
        "dossier": ".",
        "docs": "docs",
        "icone": "plugin_info/solarcloudpv_icon.png",
    },
    {
        "id": "mowconnect",
        "nom": "MowConnect",
        "depot": "jeedom-mowconnect",
        "dossier": ".",
        "docs": "docs",
        "icone": "plugin_info/mowconnect_icon.png",
    },
]

LANGUES = [
    {
        "code": "fr_FR",
        "html": "fr",
        "nom": "Français",
        "sommaire": "Sommaire",
        "retour": "Retour à la liste",
        "doc": "Documentation",
        "pied": "Plugins indépendants des fabricants et de Jeedom.",
        "forum": "Forum Jeedom",
        "icone": "Icône du plugin {nom}",
    },
    {
        "code": "en_US",
        "html": "en",
        "nom": "English",
        "sommaire": "Contents",
        "retour": "Back to list",
        "doc": "Documentation",
        "pied": "Plugins independent of the manufacturers and of Jeedom.",
        "forum": "Jeedom forum",
        "icone": "Icon of the {nom} plugin",
    },
]

# Textes d'habillage écrits en français par ce script : interdits sur une page anglaise.
HABILLAGE_FRANCAIS = (
    "Plugins indépendants",
    "Forum Jeedom",
    "Icône du plugin",
    "Retour à la liste",
    "Choisissez une langue",
    "Activez JavaScript",
    "Documentation des plugins Jeedom",
    "Version françaises",
    "Versions françaises",
    "Cette page n'existe pas",
)

# Éléments dont le contenu n'est ni du texte courant ni de l'habillage à espacer.
PROTEGES = frozenset({"code", "pre", "script", "style"})
MOTIF_BALISE = re.compile(r"(<!--.*?-->|<![^>]*>|</?[a-zA-Z][^>]*>)", re.S)

COURRIEL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


# Mesure d'audience (Matomo) et d'erreurs (Sentry) : fichiers servis par le site lui-même.
MESURE = ("sentry-11.29.0.min.js", "mesure.js")


def balises_mesure(rel: str) -> str:
    return "\n".join(f'<script src="{rel}mesure/{nom}" defer></script>' for nom in MESURE)


class ErreurConstruction(Exception):
    pass


class Depot:
    """Lecture d'un dépôt plugin à une référence donnée, sans copie de travail."""

    def __init__(self, chemin: Path):
        self.chemin = chemin
        if not (chemin / ".git").exists():
            raise ErreurConstruction(f"dépôt git introuvable : {chemin}")

    def git(self, *args: str) -> bytes:
        res = subprocess.run(
            ["git", "-C", str(self.chemin), *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if res.returncode != 0:
            raise ErreurConstruction(
                f"git {' '.join(args)} a échoué dans {self.chemin.name} : "
                + res.stderr.decode("utf-8", "replace").strip()
            )
        return res.stdout

    def resoudre(self, ref: str) -> str:
        for candidat in (ref, "origin/" + ref):
            res = subprocess.run(
                ["git", "-C", str(self.chemin), "rev-parse", "--verify", "--quiet", candidat + "^{commit}"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            if res.returncode == 0:
                return candidat
        raise ErreurConstruction(
            f"référence « {ref} » introuvable dans {self.chemin.name} ; "
            "passer --branche <id>=<référence> ou mettre le dépôt à jour"
        )

    def lire(self, ref: str, chemin: str) -> bytes:
        return self.git("show", f"{ref}:{chemin}")

    def existe(self, ref: str, chemin: str) -> bool:
        res = subprocess.run(
            ["git", "-C", str(self.chemin), "cat-file", "-e", f"{ref}:{chemin}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return res.returncode == 0

    def fichiers(self, ref: str, prefixe: str) -> list[str]:
        sortie = self.git("ls-tree", "-r", "--name-only", ref, "--", prefixe).decode("utf-8")
        return [ligne for ligne in sortie.splitlines() if ligne]


STYLE = """
:root {
  color-scheme: light dark;
  --fond: #ffffff;
  --texte: #1b1f24;
  --texte-doux: #46505e;
  --lien: #0a4f9e;
  --bordure: #c9d0da;
  --code-fond: #f1f4f8;
  --entete-fond: #f4f6fa;
  --carte-fond: #ffffff;
}
@media (prefers-color-scheme: dark) {
  :root {
    --fond: #13161b;
    --texte: #e6e9ee;
    --texte-doux: #b6bfcc;
    --lien: #9cc4ff;
    --bordure: #3d4655;
    --code-fond: #1e242d;
    --entete-fond: #1a1f27;
    --carte-fond: #191e25;
  }
}
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body {
  margin: 0;
  background: var(--fond);
  color: var(--texte);
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  font-size: 1.0625rem;
  line-height: 1.65;
  overflow-wrap: break-word;
}
a { color: var(--lien); text-underline-offset: 0.15em; }
a:hover { text-decoration-thickness: 2px; }
:focus-visible { outline: 2px solid var(--lien); outline-offset: 2px; }
img { max-width: 100%; height: auto; }
.entete {
  background: var(--entete-fond);
  border-bottom: 1px solid var(--bordure);
}
.entete-interieur {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.6rem 1.2rem;
  padding-top: 0.85rem;
  padding-bottom: 0.85rem;
}
.conteneur {
  max-width: 52rem;
  margin: 0 auto;
  padding-left: 1.1rem;
  padding-right: 1.1rem;
}
.retour { font-weight: 600; }
.identite {
  display: flex;
  align-items: center;
  gap: 0.7rem;
  flex: 1 1 14rem;
  min-width: 0;
}
.nom { font-weight: 700; font-size: 1.15rem; line-height: 1.3; }
.icone {
  display: block;
  width: 56px;
  height: auto;
  background: #ffffff;
  border: 1px solid var(--bordure);
  border-radius: 8px;
  padding: 3px;
}
.actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.4rem 1rem;
  font-size: 0.98rem;
}
.actions a { font-weight: 600; }
.langues { display: inline-flex; align-items: center; gap: 0.45rem; }
.langue-active { font-weight: 700; color: var(--texte); }
.sep { color: var(--texte-doux); }
.mise-en-page {
  display: grid;
  grid-template-columns: 15.5rem minmax(0, 1fr);
  gap: 2.2rem;
  align-items: start;
  padding-top: 1.6rem;
  padding-bottom: 2.4rem;
}
.page-simple { padding-top: 1.6rem; padding-bottom: 2.4rem; }
.sommaire {
  position: sticky;
  top: 1rem;
  background: var(--entete-fond);
  border: 1px solid var(--bordure);
  border-radius: 10px;
  padding: 0.9rem 1rem;
  font-size: 0.94rem;
  max-height: calc(100vh - 2rem);
  overflow-y: auto;
}
.sommaire-titre { margin: 0 0 0.5rem; font-weight: 700; }
.sommaire ul { list-style: none; margin: 0; padding-left: 0; }
.sommaire ul ul { padding-left: 0.9rem; margin-top: 0.2rem; }
.sommaire li { margin: 0.28rem 0; }
.sommaire a { text-decoration: none; }
.sommaire a:hover { text-decoration: underline; }
main {
  min-width: 0;
}
main h1 { font-size: 1.85rem; line-height: 1.25; margin-top: 0; }
main h2 { font-size: 1.35rem; line-height: 1.3; margin-top: 2.2rem; padding-top: 0.2rem; border-top: 1px solid var(--bordure); }
main h3 { font-size: 1.12rem; margin-top: 1.6rem; }
main p, main ul, main ol { margin: 0.85rem 0; }
main li { margin: 0.3rem 0; }
main code {
  background: var(--code-fond);
  border-radius: 4px;
  padding: 0.1em 0.32em;
  font-family: ui-monospace, SFMono-Regular, Consolas, "Liberation Mono", monospace;
  font-size: 0.92em;
}
main pre {
  background: var(--code-fond);
  border: 1px solid var(--bordure);
  border-radius: 8px;
  padding: 0.8rem 0.9rem;
  overflow-x: auto;
}
main pre code { background: none; padding: 0; }
main blockquote {
  margin: 1rem 0;
  padding: 0.4rem 0 0.4rem 0.9rem;
  border-left: 4px solid var(--bordure);
  color: var(--texte-doux);
}
main blockquote p { margin: 0.35rem 0; }
main .table-defile {
  max-width: 100%;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
  overscroll-behavior-x: contain;
  margin: 1.1rem 0;
}
main table {
  display: table;
  width: 100%;
  max-width: 100%;
  border-collapse: collapse;
  margin: 0;
  font-size: 0.9rem;
}
main th, main td {
  border: 1px solid var(--bordure);
  padding: 0.45rem;
  text-align: left;
  vertical-align: top;
  overflow-wrap: normal;
  word-break: normal;
}
main th code, main td code { overflow-wrap: anywhere; }
@media (max-width: 640px) {
  .conteneur { padding-left: 0.5rem; padding-right: 0.5rem; }
  main table { font-size: 0.75rem; }
  main th, main td { padding: 0.2rem; }
}
main th { background: var(--code-fond); }
main img {
  display: block;
  border: 1px solid var(--bordure);
  border-radius: 8px;
  margin: 1.1rem 0;
}
.pied {
  border-top: 1px solid var(--bordure);
  background: var(--entete-fond);
  padding: 1.1rem 0 1.6rem;
  font-size: 0.94rem;
  color: var(--texte-doux);
}
.pied p { margin: 0.3rem 0; }
.pied .independance { color: var(--texte); font-weight: 600; }
.liste-plugins { display: flex; flex-direction: column; gap: 1.1rem; margin-top: 1.4rem; }
.plugin {
  display: flex;
  flex-wrap: wrap;
  gap: 1rem 1.3rem;
  align-items: flex-start;
  background: var(--carte-fond);
  border: 1px solid var(--bordure);
  border-radius: 12px;
  padding: 1.1rem;
}
.plugin .icone { width: 84px; flex: 0 0 auto; }
.plugin-texte { flex: 1 1 15rem; min-width: 0; }
.plugin h2 { margin: 0 0 0.4rem; font-size: 1.3rem; border-top: 0; padding-top: 0; }
.plugin p { margin: 0.35rem 0; }
.plugin .description-en { color: var(--texte-doux); }
.plugin .liens { margin-top: 0.7rem; font-weight: 600; }
.accueil-titre { margin-bottom: 0.3rem; }
.accueil-intro { color: var(--texte-doux); margin-top: 0; }
.liens-langues { display: flex; gap: 1rem; flex-wrap: wrap; }
@media (max-width: 760px) {
  body { font-size: 1rem; }
  .mise-en-page { display: block; padding-top: 1rem; }
  .sommaire { position: static; max-height: none; margin-bottom: 1.4rem; }
  main h1 { font-size: 1.55rem; }
  main h2 { font-size: 1.22rem; }
  .plugin .icone { width: 64px; }
}
"""


def esc(texte: str) -> str:
    return html.escape(texte, quote=True)


def charger_depots(depots_dir: Path | None, branches: dict[str, str]):
    """Retourne {id_plugin: (Depot, ref_resolue)}."""
    sources = {}
    temporaire = None
    try:
        for plugin in PLUGINS:
            if depots_dir is not None:
                chemin = depots_dir / plugin["depot"]
            else:
                chemin = RACINE.parent / plugin["depot"]
                if not (chemin / ".git").exists():
                    if temporaire is None:
                        temporaire = tempfile.TemporaryDirectory(prefix="jeedom-docs-")
                    chemin = Path(temporaire.name) / plugin["depot"]
                    url = f"https://github.com/imbertjules/{plugin['depot']}.git"
                    res = subprocess.run(
                        ["git", "clone", "--quiet", url, str(chemin)],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                    )
                    if res.returncode != 0:
                        raise ErreurConstruction(
                            f"clone de {url} impossible : "
                            + res.stderr.decode("utf-8", "replace").strip()
                        )
            depot = Depot(chemin)
            souhaitee = branches.get(plugin["id"], "main")
            sources[plugin["id"]] = (depot, depot.resoudre(souhaitee), souhaitee)
        return sources, temporaire
    except Exception:
        if temporaire is not None:
            temporaire.cleanup()
        raise


def lien_local(href: str) -> str:
    """Ajoute une barre finale aux liens internes vers un dossier."""
    if not href or href.startswith(("#", "/", "http://", "https://", "mailto:", "tel:", "data:")):
        return href
    if href.endswith("/") or "?" in href or "#" in href:
        return href
    dernier = href.rsplit("/", 1)[-1]
    if "." in dernier:
        return href
    return href + "/"


def _nom_balise(balise: str) -> str:
    m = re.match(r"</?\s*([a-zA-Z0-9]+)", balise)
    return m.group(1).lower() if m else ""


def _parcourir(texte: str):
    """Rend (texte, est_texte_courant) pour chaque morceau, balises comprises."""
    profondeur = 0
    for morceau in MOTIF_BALISE.split(texte):
        if not morceau:
            continue
        if MOTIF_BALISE.fullmatch(morceau):
            nom = "" if morceau.startswith("<!") else _nom_balise(morceau)
            if morceau.startswith("</"):
                if nom in PROTEGES:
                    profondeur = max(0, profondeur - 1)
            elif nom in PROTEGES and not morceau.endswith("/>"):
                profondeur += 1
            yield morceau, False
        else:
            yield morceau, profondeur == 0


def espaces_insecables(texte: str) -> str:
    """Met une espace insécable devant ; : ? ! et dans les guillemets « », hors code, pre et attributs."""
    morceaux = []
    for morceau, courant in _parcourir(texte):
        if not courant:
            morceaux.append(morceau)
            continue
        morceau = re.sub(r" +([;:?!])", "\u00a0\\1", morceau)
        morceau = re.sub(r"«[ \u00a0\u202f]*", "«\u00a0", morceau)
        morceau = re.sub(r"[ \u00a0\u202f]*»", "\u00a0»", morceau)
        morceaux.append(morceau)
    return "".join(morceaux)


def texte_visible(texte: str) -> str:
    """Texte affiché, sans balises, attributs, code, pre, script ni style."""
    morceaux = []
    for morceau, courant in _parcourir(texte):
        if courant:
            morceaux.append(morceau)
    return html.unescape("".join(morceaux))


def rendre_markdown(source: str):
    md = markdown.Markdown(
        extensions=["tables", "fenced_code", "sane_lists", "toc"],
        extension_configs={"toc": {"toc_depth": "2-3", "permalink": False}},
    )
    corps = md.convert(source)
    corps = re.sub(r'href="([^"]+)"', lambda m: 'href="' + lien_local(m.group(1)) + '"', corps)
    # Un tableau plus large que la page défile dans son cadre, au doigt et au clavier.
    corps = corps.replace("<table>", '<div class="table-defile" tabindex="0"><table>')
    corps = corps.replace("</table>", "</table></div>")
    titres = md.toc_tokens
    texte_h1 = ""
    m = re.search(r"<h1[^>]*>(.*?)</h1>", corps, re.S)
    if m:
        texte_h1 = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
    return corps, titres, texte_h1


def html_sommaire(titres, libelle: str) -> str:
    if not titres:
        return ""

    def liste(entrees):
        morceaux = ["<ul>"]
        for e in entrees:
            morceaux.append(
                f'<li><a href="#{esc(e["id"])}">{esc(e["name"])}</a>'
            )
            if e.get("children"):
                morceaux.append(liste(e["children"]))
            morceaux.append("</li>")
        morceaux.append("</ul>")
        return "".join(morceaux)

    return (
        '<nav class="sommaire" aria-label="' + esc(libelle) + '">'
        '<p class="sommaire-titre">' + esc(libelle) + "</p>"
        + liste(titres)
        + "</nav>"
    )


def page_plugin(plugin, info, langue, autre, doc_html, titres, titre_h1, genre, forum):
    rel = "../../" if genre == "index" else "../../../"
    if genre == "index":
        href_changelog = "changelog/"
        href_doc = "./"
        autre_href = f"../{autre['code']}/"
    else:
        href_changelog = "./"
        href_doc = "../"
        autre_href = f"../../{autre['code']}/changelog/"
    nom = nom_plugin(info, langue["html"])
    entete = f"""<header class="entete">
<div class="conteneur entete-interieur">
<a class="retour" href="{rel}">← {esc(langue['retour'])}</a>
<div class="identite">
<img class="icone" src="{rel}assets/icones/{plugin['id']}.png" alt="{esc(langue['icone'].format(nom=nom))}" width="56" height="63">
<span class="nom">{esc(nom)}</span>
</div>
<nav class="actions" aria-label="{esc(langue['doc'])}">
<a href="{href_doc}">{esc(langue['doc'])}</a>
<a href="{href_changelog}">Changelog</a>
<span class="langues"><span class="langue-active" aria-current="true">{esc(langue['nom'])}</span><span class="sep">·</span><a href="{autre_href}" hreflang="{autre['html']}" lang="{autre['html']}">{esc(autre['nom'])}</a></span>
</nav>
</div>
</header>"""
    sommaire = html_sommaire(titres, langue["sommaire"])
    if genre == "index":
        titre = titre_h1 or nom
    else:
        titre = f"{titre_h1 or 'Changelog'} — {nom}"
    return f"""<!DOCTYPE html>
<html lang="{langue['html']}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(titre)}</title>
<link rel="stylesheet" href="{rel}assets/style.css">
{balises_mesure(rel)}
</head>
<body>
{entete}
<div class="conteneur mise-en-page">
{sommaire}
<main>
{doc_html}
</main>
</div>
<footer class="pied">
<div class="conteneur">
<p class="independance">{esc(langue['pied'])}</p>
<p><a href="{esc(forum)}" rel="noopener">{esc(langue['forum'])}</a></p>
</div>
</footer>
</body>
</html>
"""


def nom_plugin(info: dict, code_html: str) -> str:
    nom = info.get("name", "")
    if isinstance(nom, dict):
        cle = "fr_FR" if code_html == "fr" else "en_US"
        return nom.get(cle) or next(iter(nom.values()), "")
    return nom


def description_plugin(info: dict, langue: str) -> str:
    desc = info.get("description", "")
    if isinstance(desc, dict):
        return desc.get(langue, "")
    return desc


def page_accueil(donnees) -> str:
    cartes = []
    for plugin in PLUGINS:
        info = donnees[plugin["id"]]["info"]
        nom_fr = nom_plugin(info, "fr")
        desc_fr = description_plugin(info, "fr_FR")
        desc_en = description_plugin(info, "en_US")
        cartes.append(
            f"""<article class="plugin" id="{plugin['id']}">
<img class="icone" src="assets/icones/{plugin['id']}.png" alt="Icône du plugin {esc(nom_fr)}" width="84" height="95">
<div class="plugin-texte">
<h2>{esc(nom_fr)}</h2>
<p lang="fr">{esc(desc_fr)}</p>
<p lang="en" class="description-en">{esc(desc_en)}</p>
<p class="liens liens-langues"><a href="{plugin['id']}/fr_FR/">Français</a> <a href="{plugin['id']}/en_US/" hreflang="en" lang="en">English</a></p>
</div>
</article>"""
        )
    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Documentation des plugins Jeedom</title>
<link rel="stylesheet" href="assets/style.css">
{balises_mesure("")}
</head>
<body>
<header class="entete">
<div class="conteneur entete-interieur">
<span class="nom">Documentation des plugins Jeedom</span>
</div>
</header>
<div class="conteneur page-simple">
<main>
<h1 class="accueil-titre">Documentation des plugins Jeedom</h1>
<p class="accueil-intro">Trois plugins, en français et en anglais.</p>
<div class="liste-plugins">
{''.join(cartes)}
</div>
</main>
</div>
<footer class="pied">
<div class="conteneur">
<p class="independance">Plugins indépendants des fabricants et de Jeedom.</p>
</div>
</footer>
</body>
</html>
"""


def page_aiguillage(plugin, info) -> str:
    nom = nom_plugin(info, "fr")
    ids_js = json.dumps([p["id"] for p in PLUGINS])
    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(nom)}</title>
<link rel="stylesheet" href="../assets/style.css">
<script>
(function () {{
  var h = (location.hash || "").replace(/^#\\/?/, "");
  var m = h.match(/^(fr_FR|en_US)(\\/changelog)?/);
  var langue = m ? m[1] : "fr_FR";
  var fin = (m && m[2]) ? "changelog/" : "";
  location.replace(langue + "/" + fin);
}})();
</script>
</head>
<body>
<header class="entete">
<div class="conteneur entete-interieur">
<a class="retour" href="../">← Retour à la liste</a>
<span class="nom">{esc(nom)}</span>
</div>
</header>
<main class="conteneur page-simple">
<p>Choisissez une langue : <a href="fr_FR/">Français</a> · <a href="en_US/" hreflang="en" lang="en">English</a></p>
</main>
<noscript><p>Activez JavaScript ou choisissez une langue ci-dessus.</p></noscript>
</body>
</html>
"""


def page_404(donnees) -> str:
    ids_js = json.dumps([p["id"] for p in PLUGINS])
    noms_js = json.dumps(
        [nom_plugin(donnees[p["id"]]["info"], "fr") for p in PLUGINS], ensure_ascii=False
    )
    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Page introuvable — Documentation des plugins Jeedom</title>
<link id="feuille" rel="stylesheet">
<script>
(function () {{
  var ids = {ids_js};
  var parts = location.pathname.split("/").filter(Boolean);
  var racine = null;
  for (var i = 0; i < parts.length; i++) {{
    if (ids.indexOf(parts[i]) !== -1) {{
      var suite = parts.slice(i + 1);
      var fin = suite.indexOf("changelog") !== -1 ? "changelog/" : "";
      racine = "/" + parts.slice(0, i).join("/") + (i ? "/" : "");
      location.replace("/" + parts.slice(0, i + 1).join("/") + "/fr_FR/" + fin);
      return;
    }}
  }}
  if (parts.length > 1) racine = "/" + parts.slice(0, parts.length - 1).join("/") + "/";
  if (!racine) racine = "/";
  document.getElementById("feuille").href = racine + "assets/style.css";
  window.__racine = racine;
}})();
</script>
</head>
<body>
<header class="entete">
<div class="conteneur entete-interieur">
<span class="nom">Documentation des plugins Jeedom</span>
</div>
</header>
<main class="conteneur page-simple">
<div>
<h1>Page introuvable</h1>
<p>Cette page n'existe pas. Versions françaises des plugins :</p>
<ul id="plugins"></ul>
<p lang="en">This page does not exist. <a id="accueil" href="#">Documentation list</a></p>
</div>
</main>
<footer class="pied">
<div class="conteneur">
<p class="independance">Plugins indépendants des fabricants et de Jeedom.</p>
</div>
</footer>
<script>
(function () {{
  var ids = {ids_js};
  var noms = {noms_js};
  var racine = window.__racine || "/";
  var accueil = document.getElementById("accueil");
  if (accueil) accueil.href = racine;
  var liste = document.getElementById("plugins");
  if (liste) {{
    for (var j = 0; j < ids.length; j++) {{
      var li = document.createElement("li");
      var a = document.createElement("a");
      a.href = racine + ids[j] + "/fr_FR/";
      a.textContent = noms[j] || ids[j];
      li.appendChild(a);
      liste.appendChild(li);
    }}
  }}
}})();
</script>
</body>
</html>
"""


def construire(sources: dict, cible: Path) -> dict:
    donnees = {}
    for plugin in PLUGINS:
        pid = plugin["id"]
        depot, ref, demanadee = sources[pid]
        doc = plugin["docs"]
        for genre, chemin in (
            ("index", "fr_FR/index.md"),
            ("changelog", "fr_FR/changelog.md"),
            ("index", "en_US/index.md"),
            ("changelog", "en_US/changelog.md"),
        ):
            if not depot.existe(ref, f"{doc}/{chemin}"):
                raise ErreurConstruction(
                    f"{pid} : {doc}/{chemin} introuvable sur « {demanadee} » ({ref})"
                )
        chemin_info = (plugin["dossier"].rstrip("/") + "/plugin_info/info.json") if plugin["dossier"] != "." else "plugin_info/info.json"
        if not depot.existe(ref, chemin_info):
            raise ErreurConstruction(f"{pid} : {chemin_info} introuvable sur « {demanadee} »")
        info = json.loads(depot.lire(ref, chemin_info).decode("utf-8"))
        if not depot.existe(ref, plugin["icone"]):
            raise ErreurConstruction(f"{pid} : icône {plugin['icone']} introuvable sur « {demanadee} »")
        donnees[pid] = {"info": info, "depot": depot, "ref": ref, "demandee": demanadee, "plugin": plugin}

    # Nettoyage des fichiers produits précédemment.
    for nom in ("index.html", "404.html", ".nojekyll"):
        p = cible / nom
        if p.exists():
            p.unlink()
    for dossier in ("assets",) + tuple(p["id"] for p in PLUGINS):
        p = cible / dossier
        if p.exists():
            shutil.rmtree(p)

    (cible / "assets" / "icones").mkdir(parents=True)
    (cible / "assets" / "style.css").write_text(STYLE.strip() + "\n", encoding="utf-8")
    (cible / ".nojekyll").write_text("", encoding="utf-8")
    if cible.resolve() != RACINE:
        (cible / "mesure").mkdir(parents=True, exist_ok=True)
        for nom in MESURE:
            shutil.copyfile(RACINE / "mesure" / nom, cible / "mesure" / nom)

    for plugin in PLUGINS:
        pid = plugin["id"]
        d = donnees[pid]
        depot, ref, info = d["depot"], d["ref"], d["info"]
        (cible / "assets" / "icones" / f"{pid}.png").write_bytes(depot.lire(ref, plugin["icone"]))
        (cible / pid).mkdir(parents=True, exist_ok=True)
        (cible / pid / "index.html").write_text(
            espaces_insecables(page_aiguillage(plugin, info)), encoding="utf-8"
        )
        doc = plugin["docs"]
        images = depot.fichiers(ref, f"{doc}/images")
        for chemin in images:
            relatif = chemin[len(doc) + 1:]
            destination = cible / pid / relatif
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(depot.lire(ref, chemin))
        forum = (info.get("link") or {}).get("forum") or "https://community.jeedom.com/"
        for i, langue in enumerate(LANGUES):
            autre = LANGUES[(i + 1) % 2]
            for genre in ("index", "changelog"):
                source_md = depot.lire(ref, f"{doc}/{langue['code']}/{genre}.md").decode("utf-8")
                corps, titres, titre_h1 = rendre_markdown(source_md)
                page = page_plugin(plugin, info, langue, autre, corps, titres, titre_h1, genre, forum)
                if langue["html"] == "fr":
                    page = espaces_insecables(page)
                if genre == "index":
                    destination = cible / pid / langue["code"] / "index.html"
                else:
                    destination = cible / pid / langue["code"] / "changelog" / "index.html"
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text(page, encoding="utf-8")

    (cible / "index.html").write_text(espaces_insecables(page_accueil(donnees)), encoding="utf-8")
    (cible / "404.html").write_text(espaces_insecables(page_404(donnees)), encoding="utf-8")
    return donnees


def verifier(cible: Path) -> list[str]:
    erreurs: list[str] = []
    for plugin in PLUGINS:
        pid = plugin["id"]
        for chemin in (
            f"{pid}/index.html",
            f"{pid}/fr_FR/index.html",
            f"{pid}/en_US/index.html",
            f"{pid}/fr_FR/changelog/index.html",
            f"{pid}/en_US/changelog/index.html",
            f"assets/icones/{pid}.png",
        ):
            if not (cible / chemin).is_file():
                erreurs.append(f"manquant : {chemin}")
    for nom in ("index.html", "404.html", ".nojekyll", "assets/style.css"):
        if not (cible / nom).is_file():
            erreurs.append(f"manquant : {nom}")

    pages = sorted(cible.rglob("*.html"))
    for page in pages:
        if ".git" in page.parts:
            continue
        texte = page.read_text(encoding="utf-8", errors="replace")
        rel_page = page.relative_to(cible).as_posix()
        dossier_page = page.parent
        m_lang = re.search(r'<html[^>]*\blang="([^"]+)"', texte)
        langue_page = m_lang.group(1) if m_lang else ""
        if langue_page == "en" or "/en_US/" in "/" + rel_page:
            visible = texte_visible(texte)
            alts = " ".join(html.unescape(v) for v in re.findall(r'\balt="([^"]*)"', texte))
            for fragment in HABILLAGE_FRANCAIS:
                if fragment in visible or fragment in alts:
                    erreurs.append(
                        f"texte d'habillage français sur une page anglaise : {rel_page} (« {fragment} »)"
                    )
        if langue_page == "fr" or "/fr_FR/" in "/" + rel_page:
            visible = texte_visible(texte)
            for m in re.finditer(r"(?<![\u00a0\u202f]) [;:?!]", visible):
                extrait = visible[max(0, m.start() - 25):m.end() + 10].replace("\n", " ")
                erreurs.append(
                    f"espace simple avant « {m.group(0).strip()} » sur une page française : "
                    f"{rel_page} (« {extrait} »)"
                )
        for attr in re.findall(r'(?:href|src)="([^"]+)"', texte):
            valeur = html.unescape(attr).strip()
            if not valeur or valeur.startswith(("#", "//", "data:")):
                continue
            if re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:", valeur):
                continue
            chemin = valeur.split("#", 1)[0].split("?", 1)[0]
            if not chemin:
                continue
            cible_chemin = (dossier_page / chemin).resolve()
            try:
                cible_chemin.relative_to(cible.resolve())
            except ValueError:
                erreurs.append(f"lien sortant du site : {rel_page} → {valeur}")
                continue
            if chemin.endswith("/") or cible_chemin.is_dir():
                if not (cible_chemin / "index.html").is_file():
                    erreurs.append(f"lien sans page : {rel_page} → {valeur}")
            elif not cible_chemin.is_file():
                erreurs.append(f"lien ou image manquant : {rel_page} → {valeur}")
        for balise in re.findall(r"<img\b[^>]*>", texte, re.I):
            if not re.search(r'\balt="[^"]+"', balise):
                erreurs.append(f"image sans texte de remplacement : {rel_page}")
        if re.search(r'<(?:script|img|iframe)[^>]+src="https?://', texte, re.I) or re.search(
            r'<link[^>]+href="https?://', texte, re.I
        ):
            erreurs.append(f"ressource chargée depuis un autre site : {rel_page}")
        if re.search(r"url\(\s*['\"]?https?://", texte, re.I):
            erreurs.append(f"ressource chargée depuis un autre site : {rel_page}")
        for email in COURRIEL.findall(texte):
            erreurs.append(f"adresse électronique dans {rel_page} : {email}")

    for fichier in sorted(cible.rglob("*")):
        if not fichier.is_file():
            continue
        if ".git" in fichier.parts or fichier.suffix in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".woff", ".woff2"):
            continue
        if fichier.name == "construire.py":
            continue
        try:
            texte = fichier.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for email in COURRIEL.findall(texte):
            rel = fichier.relative_to(cible).as_posix()
            message = f"adresse électronique dans {rel} : {email}"
            if message not in erreurs:
                erreurs.append(message)
    return erreurs


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Construit le site de documentation des plugins Jeedom.")
    parser.add_argument("--verifier", action="store_true", help="vérifie les liens, les images, les langues, les changelogs et les adresses électroniques ; code 1 au moindre défaut")
    parser.add_argument("--depots", type=Path, default=None, help="dossier qui contient les clones des trois dépôts de plugins")
    parser.add_argument("--branche", action="append", default=[], metavar="ID=RÉFÉRENCE", help="branche ou référence à lire pour un plugin (défaut : main)")
    parser.add_argument("--cible", type=Path, default=RACINE, help="dossier où écrire le site (défaut : dossier du script)")
    args = parser.parse_args(argv)

    branches = {}
    for morceau in args.branche:
        if "=" not in morceau:
            parser.error("--branche attend ID=RÉFÉRENCE")
        ident, ref = morceau.split("=", 1)
        branches[ident.strip()] = ref.strip()
    inconnus = set(branches) - {p["id"] for p in PLUGINS}
    if inconnus:
        parser.error("identifiant de plugin inconnu : " + ", ".join(sorted(inconnus)))

    temporaire = None
    try:
        sources, temporaire = charger_depots(args.depots, branches)
        construire(sources, args.cible)
    except ErreurConstruction as exc:
        print("ERREUR : " + str(exc), file=sys.stderr)
        return 1
    finally:
        if temporaire is not None:
            temporaire.cleanup()

    if args.verifier:
        erreurs = verifier(args.cible)
        if erreurs:
            for e in erreurs:
                print("ERREUR : " + e, file=sys.stderr)
            print(f"Vérification : {len(erreurs)} problème(s).", file=sys.stderr)
            return 1
        print("Vérification : liens, images, langues, changelogs et adresses électroniques conformes.")
    print("Site construit dans " + str(args.cible))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
