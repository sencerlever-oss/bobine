# Audit de Bobine — performances, fiches et images

Date : 9 décembre 2026. Mesures faites dans un navigateur sur le serveur local, plus la lecture complète du code (`index.html`, ~900 lignes).

## Résumé

Le site ramait pour trois raisons principales, par ordre d'importance :

1. **Chaque fiche était construite en direct, à chaque ouverture.** Le site interrogeait Wikidata, Wikipédia, Commons et TVmaze : **26 à 41 requêtes réseau par fiche**, dont 4 à 5 *avant* que la fiche s'ouvre (1,3 à 1,6 s d'attente sur une bonne connexion, plusieurs secondes sur une connexion moyenne), puis le décor arrivait 2 à 6 s plus tard. Rien n'était gardé d'une ouverture à l'autre pour les titres du catalogue.
2. **Des effets graphiques coûteux tournaient en permanence**, surtout sur un PC sans grosse carte graphique : flous en arrière-plan recalculés à chaque défilement, centaines de calques réservés pour les affiches, détourage par IA dans le navigateur (version 4), particules en pleine résolution.
3. **Le code redessinait et réenregistrait tout pour un rien** : une affiche trouvée ou un changement de filtre relançait l'écriture complète des données et le redessin du catalogue entier, même caché.

Les images ne correspondaient pas parce que, sans clé TMDB, le site prenait les photos des articles Wikipédia : photos d'acteurs en avant-première, attraction de parc à thème pour *Avatar*, musée de cire pour *Forrest Gump*, logo à la place d'une scène pour *Le Parrain*.

## Ce qui a été corrigé

### 1. Fiches préparées à l'avance, directement sur le site

- Nouveau script `build_fiches.py` : il prépare une fiche par titre du catalogue (7 672 titres) dans `d/<identifiant>.json`.
  - Contenu : titre, année, durée, genres, résumé, réalisateurs, distribution avec photos déjà résolues, images de fond, logo détouré.
- Il tourne chaque semaine sur GitHub avec le catalogue.
- **Ouvrir une fiche = un seul petit fichier** (quelques Ko) au lieu de 30 à 40 requêtes.
- **Préchargement** : la fiche et son image de fond sont chargées dès que la souris passe sur une affiche. Les fiches de ta bibliothèque sont aussi chargées au repos, au démarrage. Au clic, tout est déjà là.
- La fiche s'ouvre tout de suite. Si un titre n'a pas de fiche préparée, elle s'ouvre avec ce qu'on a et se complète ensuite, au lieu de faire attendre sur un écran figé.

### 2. Images fiables seulement

- **Séries** : images de fond officielles de TVmaze.
- **Films** : seulement des images dont le nom dit que c'est une image du film (capture, scène, bande-annonce).
  - Ce sont surtout des films anciens libres de droits.
  - Les photos de lieux, d'acteurs et d'attractions sont exclues.
- **Logos** : seulement des fichiers transparents (SVG ou PNG).
- **Sans image fiable** : la fiche garde l'ambiance tirée de l'affiche plutôt qu'une image fausse.
- **Bandes-annonces** : celles de Wikidata sont presque toutes bloquées par les studios hors de YouTube (vérifié une par une). On ne garde que celles que YouTube laisse lire, et le script vérifie chaque vidéo avant de la garder.
- **Limite honnête** : pour de vraies scènes de films récents, il faut TMDB. Voir « Ce qu'il reste à faire ».

### 3. Effets graphiques allégés

| Problème | Coût | Correction |
|---|---|---|
| Flou sous l'en-tête (`backdrop-filter`) | recalculé à chaque image du défilement | supprimé, fond quasi opaque |
| Flou derrière les fenêtres (`dialog::backdrop`) | flou plein écran tant qu'une fiche est ouverte | voile sombre simple |
| Fond de page en `background-attachment: fixed` | redessin complet à chaque défilement | retiré (v5) |
| `will-change: transform` sur chaque affiche | un calque graphique par affiche, des centaines dans le catalogue | retiré (v5) |
| Flou sous les badges de note de chaque affiche | des centaines de flous | retiré (v5) |
| Voile de grain plein écran au-dessus de tout | une couche de plus sur toute la page | retiré (v5) |
| Détourage IA (MediaPipe) | télécharge un modèle et fait tourner le processeur ou la carte graphique à chaque fiche | retiré (v5) |
| Particules de la fiche | animation 60 fois par seconde, écran haute résolution | 30 fois par seconde, résolution normale, moitié moins de particules |
| Animations en boucle (rotation du logo, flottement, battement, grille qui défile, zoom lent du fond) | travail continu même sans rien faire | retirées ou seulement au survol |
| Affiches du catalogue hors écran | toutes dessinées | `content-visibility: auto` : seules les visibles sont dessinées |
| Décodage des images | bloque l'affichage | `decoding="async"` |

### 4. Code

- **Sauvegarde** : avant, l'état entier était transformé en texte et écrit dans le stockage du navigateur à chaque affiche trouvée, photo trouvée ou clic. C'était des dizaines de fois par seconde pendant le chargement du catalogue. La sauvegarde est maintenant groupée (une fois toutes les 0,4 s au plus), avec une écriture garantie en quittant la page.
- **Rendu** : chaque changement redessinait aussi le catalogue entier (des milliers de cartes), même quand il n'était pas affiché. Il n'est plus redessiné que s'il est à l'écran.
- **Défilement infini du catalogue** :
  - avant, chaque nouveau lot parcourait toutes les cartes déjà affichées (coût qui grossit à chaque lot) ; il ne regarde maintenant que les affiches manquantes ;
  - le test de défilement ne tourne plus qu'une fois par image affichée.
- **Souris** : le relief des affiches et le parallaxe de la fiche relisaient la mise en page à chaque mouvement. Le calcul est maintenant fait une seule fois par image affichée.
- **Couleur de la fiche** : avant, le décor attendait que l'affiche soit téléchargée une deuxième fois pour calculer sa couleur. La couleur arrive maintenant en parallèle, sans bloquer.
- **Vérification de nouvelle version** : elle retéléchargeait toute la page (95 Ko) à chaque visite. Elle demande maintenant seulement au serveur si la page a changé.
- **Genres en double** (« Drama » et « Drame », « Science-Fiction » et « Science-fiction ») : les genres sont maintenant traduits et unifiés.

## Mesures

| | Avant | Après |
|---|---|---|
| Attente avant l'ouverture d'une fiche du catalogue | 1,3 à 1,6 s (bonne connexion) | **27 à 38 ms** |
| Requêtes réseau par fiche | 26 à 41 | 1 fichier préparé (souvent déjà chargé au survol), plus 2 à 15 images |
| Décor visible | 2 à 6 s après l'ouverture, parfois jamais | dès l'ouverture quand l'image est déjà préchargée |

Fiches préparées : 7 672 (toutes avec un résumé, 7 630 avec la distribution), 1 292 avec une image de fond fiable et 1 738 avec un logo détouré. Sans clé TMDB, aucune bande-annonce intégrable n'a été trouvée : les studios bloquent la lecture hors de YouTube.

## Ce qu'il reste à faire

1. **Clé TMDB sur GitHub (recommandé, 5 minutes)**. C'est la seule source gratuite de vraies scènes et de logos pour tous les films récents, avec des bandes-annonces officielles souvent lisibles.
   - Crée un compte sur themoviedb.org.
   - Récupère la « clé API » dans Paramètres, puis API.
   - Ajoute-la sur GitHub : dépôt `bobine`, Settings, Secrets and variables, Actions, New repository secret, nom `TMDB_KEY`.
   - Le script préparera alors les fiches avec les images TMDB pour tout le monde, sans clé à saisir dans le site.
2. **Titres hors catalogue** (ajoutés à la main, très peu connus) : ils restent chargés en direct, plus lentement.
3. **Le site tient en un seul fichier de 95 Ko**, sans découpage. Ce n'est pas un problème de vitesse aujourd'hui, mais il devient difficile à maintenir.
