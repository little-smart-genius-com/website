# Réserve d'images Artistly

Les images du blog viennent de ce dossier, jamais d'une API ni d'un site externe
(décision du PDG, 2026-11-27 : Artistly n'a pas d'API et ses CGU interdisent les scripts).

## Remplir la réserve (séance Artistly humaine)

1. Lire `missing_subjects.json` : les sujets du blog sans image (thème `blog_missing`, même format
   que `themes.json` de `LSG_v2/tools/artgen.py plan`).
2. Créer les images à la main dans Artistly, les contrôler une par une (sujet, anatomie, texte parasite).
3. Déposer les fichiers PNG ou WEBP ici et ajouter une ligne par image à `manifest.csv`.

## manifest.csv

| colonne | rôle |
|---|---|
| `file` | nom du fichier dans ce dossier |
| `name` | sujet en quelques mots (le plus fort poids dans le choix) |
| `theme` | thème ; `neutral` = image de repli, sans sujet précis |
| `tags` | mots-clés séparés par des espaces |
| `qa` | `ok` seulement après le contrôle visuel ; toute autre valeur est ignorée |

## Comment l'image est choisie

`scripts/image_reserve.py` (articles) et `workers/admin-api/index.js` (tableau de bord) comparent les mots du
sujet de l'article à `name`, `tags`, `theme`. Pas de correspondance : une image `neutral`. Pas d'image `neutral` :
l'article attend et le sujet est ajouté à `missing_subjects.json`. Aucun `placehold.co`, aucun repli externe.

L'image est posée sur le fond de la marque (255, 244, 224) avec 6 % de marge, sans rognage, en WEBP 1200x675
(vignette 600x338 pour la couverture).
