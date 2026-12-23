<div align="center">

# All Docs v2

**Bibliothèque documentaire auto-hébergée : ingestion multi-format · recherche plein texte au niveau de la page · lecture immersive · collections · multi-utilisateurs · partage public**

FastAPI · PostgreSQL (tsvector + pg_trgm) · HTML/CSS/JS pur (aucune étape de build, aucun bundler)

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![No Build Step](https://img.shields.io/badge/frontend-no%20build%20step-brightgreen)]()

**Langues :** [English](README.md) · [简体中文](README.zh-CN.md) · Français · [Español](README.es.md) · [Русский](README.ru.md) · [العربية](README.ar.md)

</div>

![Étagère](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/02-shelf.png)

---

## Présentation

Une bibliothèque documentaire auto-hébergée. PDF, Word, PPT, Excel, Markdown, HTML et images passent
par un même pipeline d'ingestion, sont rangés en collections, recherchables en chinois comme en
anglais avec des résultats qui pointent vers une page précise, et s'ouvrent directement dans le
lecteur à la page trouvée.

- **Ingestion** — analyse multi-format, déduplication SHA-256, regroupement automatique, extraction de métadonnées, CLI d'import en lot
- **Recherche** — segmentation jieba + index plein texte PostgreSQL + rappel flou pg_trgm ; résultats groupés par collection / lot / type / année
- **Lecture** — modes réarrangé / original / présentation plein écran ; Word, PPT et Excel ont chacun leur rendu
- **Organisation** — collections (entités de premier ordre), listes transverses, lots, étiquettes
- **Multi-utilisateurs** — trois rôles + six permissions de capacité avec dérogations par utilisateur ; inscription, connexion, gestion des utilisateurs
- **Partage** — liens publics pour un document ou une collection entière, avec mot de passe, expiration et quota de téléchargements optionnels ; lecture fichier par fichier plus téléchargement zip
- **Gouvernance** — corbeille (30 jours), historique des versions, journal d'audit, statistiques
- **Agents** — points d'accès REST + jetons d'accès personnels pour que les agents IA puissent chercher et déposer des documents

Base de code : environ 10 000 lignes de Python et 13 000 lignes de frontend (JS/CSS/HTML). Pas de npm, pas de bundler.

---

## Fonctionnalités

### 📚 Étagère et ingestion

| Capacité | Détails |
|---|---|
| **Formats** | PDF, Word (doc/docx/wps/rtf), PPT (ppt/pptx/dps), Excel (xls/xlsx/csv/et), TXT / Markdown / HTML, images (OCR) |
| **Validation** | Liste blanche d'extensions + vérification des octets magiques ; 200 Mo par fichier par défaut (`MAX_UPLOAD_MB`) |
| **Déduplication** | Empreinte SHA-256 ; les doublons sont ignorés |
| **Regroupement auto** | Les noms de séries (`第01讲/第02讲`), de normes (`GB/T 35273-2020`) et de brevets sont détectés dans les noms de fichiers et rattachés à une **collection existante** du même nom ; sinon le document reste non classé |
| **Métadonnées** | Numéro de norme, de brevet et année détectés automatiquement ; collection, lot, étiquettes, éditeur et notes modifiables |
| **Actions en lot** | Sélectionner plusieurs documents pour définir collection, lot, étiquettes, ajouter à une liste, créer un zip ou mettre à la corbeille |
| **Téléchargement zip** | Jusqu'à 200 documents par archive |
| **Listes** | Listes personnalisées transverses, conservées dans l'ordre d'ajout |
| **Lots** | Une étiquette libre partagée par des documents ingérés ensemble ; grouper, filtrer et modifier en lot |
| **CLI d'import** | `import.py` parcourt une arborescence ; chaque sous-répertoire devient une collection |

### 🗂 Collections

Une collection est une entité (table `families`). Les documents y appartiennent via `family_id` ; un document appartient à exactement une collection.

- **Types** — cours / séminaire / série / projet / autre
- **Attributs** — nom, description, intervenant, couverture, visibilité (interne / administrateurs seulement), partage aux membres, statut (actif / archivé)
- **Ordre** — manuel ou chronologique ; les collections de séries temporelles (revues quotidiennes) sont groupées par mois en page d'accueil
- **Pages** — l'étagère groupe les documents par collection (6 par collection par défaut, extensible) ; un index des collections les liste toutes ; chaque page de collection liste ses documents
- **Listes** — les documents non classés forment leur propre groupe ; les collections vides héritées peuvent être archivées ou supprimées (la suppression ne fait que retirer le lien, elle ne supprime jamais les documents)

### 🔍 Recherche plein texte

- **Segmentation chinoise + rappel bimodal par bigrammes** — les termes courts (`检索`) comme les phrases longues (`个人信息安全规范`) correspondent, sans Elasticsearch ni greffon de recherche
- **Deux modes** — `exact` (ET de termes, classé par `ts_rank_cd`) et `fuzzy` (similarité `pg_trgm`, tolérant aux fautes) ; un résultat exact vide bascule automatiquement en flou
- **Syntaxe** — `"数据 仓房"` entre guillemets = phrase ; `-废弃` exclut un terme
- **Classement pondéré** — correspondance de titre > phrase exacte > termes épars
- **Localisation** — nombre de correspondances, numéros de page, extraits surlignés
- **Résultats groupés** — par collection / lot / type / année
- **Ouverture sur la correspondance** — le lecteur saute à la page et la surligne

![Recherche](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/03-search.png)

### 📖 Lecture

Trois modes de rendu, choisis automatiquement selon le type de document.

**① Réarrangé (documents texte)** — le corps est recomposé

- Taille de police 13–24 px, interligne 1,4–2,3, trois largeurs de colonne (étroite / moyenne / large)
- Thèmes blanc papier / crème / nuit
- Sommaire généré à partir des niveaux de titre, section courante surlignée au défilement
- Texte sélectionnable ; ←/→ pour tourner les pages

![Lecture réarrangée](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/04-reader-reflow.png)

**② Mise en page d'origine (PDF / Office)** — la page est préservée, rendue page par page via pdf.js

- pdf.js 6.5, requêtes par plage à la demande, les gros fichiers ne chargent que la page courante
- Zoom, sélection de texte alignée sur les glyphes réels (`TextLayer`) ; les pages scannées offrent un bouton « afficher le texte » pour le résultat OCR
- Sommaire par page ; la page trouvée est marquée en rouge

![Mise en page d'origine](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/05-reader-original.png)

**③ Présentation plein écran** — seule la page reste

- Clavier (←/→/espace/Début/Fin), molette, balayage tactile
- Sortie par Échap ou le bouton en haut à gauche
- Les documents HTML s'affichent comme de vraies pages web (leurs styles et scripts continuent de fonctionner)

![Présentation](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/10-present.png)

Également : la progression de lecture est enregistrée par utilisateur (« continuer la lecture » reprend en un clic) ; précédent/suivant de la même collection en fin de document ; les originaux HTML sont rendus dans une iframe sandbox.

![Typographie](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/06-reader-typography.png)

### 📄 Fidélité par format

**Word / PPT** — convertis en PDF par LibreOffice, puis remis à pdf.js, partageant zoom, sélection de texte, pagination à la demande et présentation avec les PDF.
Le dépôt fournit `deploy/fonts/69-office-cn-fonts.conf`, qui mappe les noms de polices chinoises déclarés dans les documents (« SimSun », « Microsoft YaHei », …) vers Noto CJK afin que les glyphes, largeurs et hauteurs de ligne restent corrects.

![Word](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/07-word.png)

**Excel** — pas de conversion PDF ; x-spreadsheet rend la feuille elle-même : largeurs de colonnes, cellules fusionnées, couleurs de thème, formats numériques, formules, plusieurs feuilles.

![Excel](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/08-excel.png)

**PPT** — même chemin que Word (conversion PDF puis rendu page par page).

![PPT](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/09-ppt.png)

**HTML** — rendu dans une iframe `sandbox` sans `allow-same-origin`. La page garde ses styles et scripts, mais ne peut pas accéder aux cookies ni au localStorage du site.

### 📤 Partage

Les liens publics vivent à `/s/{token}` et ne demandent aucun compte.

| Aspect | Comportement |
|---|---|
| **Portée** | Un document unique, ou une collection entière |
| **Partage de collection** | Un manifeste de tous les membres : chacun peut être lu et téléchargé individuellement, ou la collection entière téléchargée en zip |
| **Mot de passe** | Optionnel ; une vérification réussie pose un cookie d'accès de 12 heures |
| **Expiration** | 1 jour / 7 jours / 30 jours / jamais |
| **Quota de téléchargements** | Optionnel. Les téléchargements fichier par fichier et de l'archive comptent ; épuisé, il ne reste que la lecture |
| **Lecture anonyme** | Les visiteurs lisent les documents autorisés dans le lecteur, en lecture seule |
| **Journal d'accès** | IP, agent utilisateur, heure et action (vue / téléchargement), agrégés par partage |
| **Page d'arrivée** | Une seule mise en page pour documents et collections : pseudonyme du partageur et date en haut, lien vers le site en bas |

Le partage de collection garde la sémantique d'archive : chaque membre listé est accessible, et tout ce
qui est hors périmètre renvoie 404 quel que soit le paramètre `doc`. Déplacer un document partagé à la
corbeille invalide immédiatement ses partages.

### 🗑 Corbeille et historique des versions

- **Corbeille** — la suppression est douce, conservée 30 jours (`TRASH_KEEP_DAYS`), restaurable ; la suppression définitive est aussi prise en charge
- **Versions** — remplacer le contenu archive le fichier précédent ; les 10 dernières sont conservées (`VERSION_KEEP`) et restaurables

### 🧾 Audit et statistiques

- **Journal d'audit** — enregistre connexion / déconnexion / inscription, dépôt, téléchargement, consultation, édition de métadonnées, réanalyse, suppression, création et révocation de partage, visites de partage, création / modification / suppression d'utilisateurs et de jetons, et actions en lot. Filtrable par action, utilisateur et date ; les entrées de plus de 180 jours peuvent être purgées
- **Statistiques** — nombre de documents, répartition par type, nombre de collections / lots, pages et caractères, documents populaires (vues / téléchargements), échecs d'analyse

### 🤖 Accès agent

Des points d'accès REST plus un prompt copiable (panneau « Connecter l'IA » dans l'application) :

| Point d'accès | Rôle |
|---|---|
| `POST /api/agent/search` | Recherche (réordonnée, renvoie pages et extraits) |
| `GET /api/agent/doc/{id}` | Texte intégral (paginé) |
| `GET /api/agent/doc/{id}/download` | Téléchargement de l'original |
| `POST /api/agent/upload` | Dépôt d'un document |

- Authentification : `Authorization: Bearer <token>`
- Les jetons sont émis par utilisateur, valables 90 jours par défaut, stockés uniquement sous forme de hachage ; désactivation, révocation et rotation possibles. Chaque utilisateur a un « jeton par défaut » copié avec le prompt
- Les clés globales héritées restent acceptées (`AGENT_API_KEY` ou `data/agent_key.txt`)
- Chaque appel est enregistré dans `agent_calls` et visible dans « Journal des appels »

### 👥 Utilisateurs et permissions

**Trois rôles**, chacun avec des permissions par défaut ; une liste propre peut être définie par utilisateur :

| Rôle | Voir | Télécharger | Déposer | Partager | Supprimer | Gérer les utilisateurs |
|---|:--:|:--:|:--:|:--:|:--:|:--:|
| **Admin** `admin` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **Utilisateur** `user` | ✅ | ✅ | ✅ | ✅ | — | — |
| **Lecteur** `viewer` | ✅ | ✅ | — | — | — | — |

Six permissions de capacité :

| Permission | Signification |
|---|---|
| `view` | Parcourir l'étagère, chercher, ouvrir le lecteur |
| `download` | Télécharger les fichiers originaux |
| `upload` | Déposer, modifier les métadonnées, réanalyser |
| `share` | Créer et révoquer des partages publics |
| `delete` | Supprimer des documents |
| `manage` | Gérer utilisateurs, collections et réglages système |

**Règle de dérogation** — le rôle ne fixe que les valeurs par défaut ; dès qu'un utilisateur a une liste explicite, c'est elle qui s'applique.

**Inscription et comptes**

- Inscription ouverte par défaut (`ALLOW_REGISTER=1`, `0` pour fermer) ; les nouveaux comptes sont des utilisateurs ordinaires
- Sans aucun utilisateur en base, le premier compte inscrit devient admin
- Les comptes sont des numéros mobiles à 11 chiffres ou des adresses e-mail ; les mots de passe font au moins 6 caractères
- Mots de passe PBKDF2-SHA256 / 210k tours, stockés uniquement en hachage
- Sessions : cookies sans état signés HMAC (`httponly`, `samesite=lax`, 30 jours)
- Chaque requête relit la ligne utilisateur : désactiver un compte ou changer ses permissions prend effet immédiatement
- Limites : 10 échecs de connexion par IP / 5 minutes ; 6 échecs d'inscription par IP / 5 minutes
- L'utilisateur peut changer son mot de passe (ancien exigé)

**Protections de bord**

- Le dernier admin ne peut être rétrogradé, désactivé ni supprimé
- Impossible de se supprimer ou de se désactiver soi-même
- Supprimer un utilisateur ne supprime pas ses documents ; la propriété est effacée (ils deviennent publics)
- Propriété : on gère ses propres documents ; ceux des autres exigent `manage` ou la capacité correspondante

**Où les contrôles ont lieu**

Tout est appliqué dans `_required_perm()` de `app/main.py`, qui mappe chemin + méthode HTTP sur une
capacité, évaluée dans un middleware unique ; les actions en lot sont revérifiées dans le gestionnaire.
Le frontend masque les entrées selon les permissions, mais le serveur est le point d'application réel.

### 📱 Mobile et PWA

- Quatre onglets en bas : étagère / recherche / dépôt / profil ; la barre latérale devient un tiroir
- Sur ordinateur, la barre latérale se replie en rail d'icônes ; l'état replié survit au rechargement
- Panneau de dépôt : sélection multi-fichiers, progression d'envoi, état d'analyse
- Les détails de document sont une page pleine sur mobile
- Lecteur : toucher pour basculer la barre d'outils, mode immersif ; le mode original gère le balayage et un bouton de sortie en présentation
- PWA : `manifest.webmanifest` + service worker (network-first pour les pages, stale-while-revalidate pour les ressources statiques, `/api/` jamais mis en cache) + page hors ligne

<table>
  <tr>
    <td><img src="https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/11-mobile-shelf.png" width="240" alt="Étagère mobile"></td>
    <td><img src="https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/12-mobile-reader.png" width="240" alt="Lecteur mobile réarrangé"></td>
    <td><img src="https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/13-mobile-original.png" width="240" alt="Lecteur mobile original"></td>
  </tr>
</table>

---

## Démarrage rapide

| Voie | Pour qui | Durée |
|---|---|---|
| **Docker Compose** (recommandé) | Déploiement mono-hôte | ~5 minutes (premier tirage d'image) |
| Bare metal + systemd | PostgreSQL / stockage S3-compatible existants | ~15 minutes |
| Application seule | Base de données et stockage objet gérés | ~10 minutes |

**Ressources :** les trois conteneurs tournent autour de 400 Mo de RAM. Prévoir au moins 2 Go de
mémoire disponible sur l'hôte (LibreOffice prend brièvement quelques centaines de Mo de plus lors de
la conversion Word / PPT). Le disque, c'est surtout l'image (~1 Go) plus vos documents.

---

## 🐳 Déploiement Docker Compose (recommandé)

Une commande lance PostgreSQL + MinIO + l'application. La base, les tables et le bucket sont créés au premier démarrage.

### 1. Configuration

```bash
git clone https://github.com/Jarrettluo/all-docs-v2.git
cd all-docs-v2

cp .env.example .env
vi .env
```

Obligatoire dans `.env` :

```bash
SESSION_SECRET=***                       # clé de signature de session, openssl rand -hex 32
POSTGRES_PASSWORD=***                    # mot de passe PostgreSQL
MINIO_ROOT_USER=alldocs
MINIO_ROOT_PASSWORD=***                  # mot de passe MinIO (8 caractères ou plus)
STORAGE_PUBLIC_ENDPOINT=http://votre-hote:9000
```

`STORAGE_PUBLIC_ENDPOINT` est l'adresse que les navigateurs utilisent pour les liens de
téléchargement : les téléchargements passent par des URL présignées, donc le navigateur parle
directement à MinIO. Mettez une adresse joignable (IP publique ou domaine), jamais le `minio:9000`
interne au conteneur. Si elle est fausse, la navigation fonctionne mais les téléchargements échouent
avec `SignatureDoesNotMatch`.

### 2. Démarrage

```bash
docker compose up -d
docker compose ps          # attendre que app soit healthy
docker compose logs -f app
```

Le premier démarrage prend 30 à 60 secondes (création du schéma). La ligne `[users] 尚无任何用户…` signifie que c'est prêt.

### 3. Créer l'admin

Ouvrir <http://localhost:7020> et cliquer sur « S'inscrire ». Le premier compte devient admin automatiquement.

Utilisez un numéro mobile à 11 chiffres ou une adresse e-mail (p. ex. `admin@example.com`), avec un mot
de passe d'au moins 6 caractères. Les simples noms d'utilisateur sont refusés.

### 4. Ports

| Port | Service | Remarque |
|---|---|---|
| `7020` | Application | Point d'entrée principal |
| `9000` | API S3 MinIO | Doit être joignable ; les liens de téléchargement l'utilisent |
| `9001` | Console MinIO | Optionnel |

### 5. Volumes

| Volume | Contenu | En cas de suppression |
|---|---|---|
| `db-data` | Données PostgreSQL (métadonnées, index plein texte, utilisateurs) | Ne pas supprimer |
| `minio-data` | Fichiers originaux, vignettes | Ne pas supprimer |
| `cache-data` | Conversions Office→PDF, cache d'analyse | Suppression sans risque ; reconstruit automatiquement |

```bash
# Exemple de sauvegarde
docker compose exec db pg_dump -U alldocs -Fc alldocs > backup-$(date +%F).dump
docker run --rm -v all-docs-v2_minio-data:/d -v $PWD:/b alpine \
  tar czf /b/minio-$(date +%F).tar.gz -C /d .
```

### 6. Mise à jour

```bash
git pull
docker compose build app
docker compose up -d app
```

Les changements de schéma sont appliqués automatiquement au démarrage (`CREATE TABLE IF NOT EXISTS`
et `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`).

---

## 🖥 Déploiement bare metal (systemd)

### Dépendances

```bash
sudo apt-get install -y postgresql-client libreoffice-writer libreoffice-impress \
                        libreoffice-draw tesseract-ocr tesseract-ocr-chi-sim \
                        tesseract-ocr-chi-tra catdoc fonts-noto-cjk

python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
```

- `libreoffice-writer` gère doc/docx, `libreoffice-impress` gère ppt/pptx, `libreoffice-draw` les objets graphiques ; `libreoffice-core` seul échoue avec `source file could not be loaded`
- Sans `fonts-noto-cjk`, les polices chinoises déclarées dans Word retombent sur DejaVu ; copier `deploy/fonts/69-office-cn-fonts.conf` dans `/etc/fonts/conf.d/` puis lancer `fc-cache -f`
- Les `.doc/.xls/.ppt` hérités passent par `catdoc` en secours

### Configuration

```bash
cat > .env <<'EOF'
DATABASE_URL=postgresql://alldocs:***@127.0.0.1:5432/alldocs

STORAGE_BACKEND=minio          # minio | obs (Huawei Cloud)
STORAGE_BUCKET=all-docs
S3_ENDPOINT=http://127.0.0.1:9000
S3_REGION=us-east-1
S3_ACCESS_KEY=***
S3_SECRET_KEY=***
S3_PATH_STYLE=true
STORAGE_PUBLIC_ENDPOINT=http://127.0.0.1:9000

SESSION_SECRET=***             # openssl rand -hex 32
ALLOW_REGISTER=1

VAULT_CACHE=/var/lib/all-docs/cache
EOF
chmod 600 .env
```

La base a besoin de deux extensions ; les tables sont créées au démarrage :

```sql
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
```

### Variables d'environnement

| Variable | Défaut | Rôle |
|---|---|---|
| `DATABASE_URL` | — | Chaîne de connexion PostgreSQL (obligatoire) |
| `SESSION_SECRET` | — | Clé de signature des sessions et jetons (obligatoire) |
| `STORAGE_BACKEND` | `minio` | `minio` (tout stockage S3-compatible) ou `obs` |
| `STORAGE_BUCKET` | `all-docs` | Nom du bucket |
| `S3_ENDPOINT` / `S3_REGION` / `S3_ACCESS_KEY` / `S3_SECRET_KEY` / `S3_PATH_STYLE` | — | Connexion au stockage objet |
| `STORAGE_PUBLIC_ENDPOINT` | — | Adresse des liens présignés pour le navigateur |
| `VAULT_CACHE` | `/home/ubuntu/all-docs-v2/cache` | Répertoire de cache d'analyse |
| `VAULT_PREFIX` | vide | Préfixe de sous-chemin (généralement via `X-Forwarded-Prefix`) |
| `MAX_UPLOAD_MB` | `200` | Limite par fichier |
| `TRASH_KEEP_DAYS` | `30` | Rétention de la corbeille |
| `VERSION_KEEP` | `10` | Versions conservées par document |
| `ALLOW_REGISTER` | `1` | Inscription libre |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD_HASH` | — | Amorçage du premier admin quand la base est vide |
| `PUBLIC_HOST` | `alldocs.tech` | Hôte externe des prompts derrière un proxy |
| `APP_TZ` | `Asia/Shanghai` | Fuseau d'affichage |
| `AGENT_API_KEY` / `AGENT_KEY_PATH` | — | Clé agent globale héritée |

### Lancer

```bash
./run.sh                      # 127.0.0.1:7020 par défaut
HOST=0.0.0.0 PORT=8080 ./run.sh
```

Ouvrir <http://127.0.0.1:7020/> et inscrire le premier compte (admin automatiquement).

### systemd

```bash
sudo cp deploy/alldocs-v2.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now alldocs-v2
```

### Import en lot

```bash
python3 import.py ~/cours/                             # les sous-répertoires deviennent des collections
python3 import.py ~/normes/ --family "Normes" --batch "2026"
python3 import.py ~/cours/ --dry-run                   # lister ce qui serait importé
```

### Tâches planifiées

```bash
sudo cp deploy/alldocs-{backup,health,cachegc}.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now alldocs-backup.timer alldocs-health.timer alldocs-cachegc.timer
```

| Unité | Fréquence | Rôle |
|---|---|---|
| `alldocs-backup` | tous les jours à 03:50 | `pg_dump -Fc` plus un inventaire d'objets, conservé 14 jours |
| `alldocs-health` | toutes les 5 minutes | accès aux dépendances, état des unités, disque, fraîcheur des sauvegardes, taille du cache |
| `alldocs-cachegc` | dimanches à 04:30 | purge des caches orphelins ; coupe `preview` par taille (2 Go) ou âge (30 jours) |

- Le script de sauvegarde valide avec `pg_restore --list` après `pg_dump` et vérifie que les sections de données de `docs/pages/chunks/users/collections/shares` existent
- Bases uniquement ; les fichiers originaux ne sont pas archivés, mais un inventaire `objects-*.txt` est exporté pour vérifier les enregistrements face au stockage objet
- Le contrôle de santé inclut « une sauvegarde a-t-elle été créée dans les 26 dernières heures », ce qui détecte un timer en échec silencieux
- La purge du cache couvre trois zones : `preview/` (reconstructible, coupée par taille/âge), `thumbs/` (orphelins seulement), `files/` (orphelins seulement)

---

## 🔧 Proxy inverse (nginx)

Monté sous `/docs/` (`deploy/nginx/alldocs-443.conf` est l'exemple complet) :

```nginx
location = /docs { return 301 /docs/$is_args$args; }
location /docs/ {
    proxy_pass http://127.0.0.1:7020/;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-Prefix /docs;
    client_max_body_size 320m;
    proxy_read_timeout 300s;
}
```

Le serveur et le client lisent `X-Forwarded-Prefix` ; les déploiements à la racine et en sous-chemin partagent une même base de code.

Les liens présignés du stockage objet ont besoin d'une adresse joignable par le client et du Host
d'origine ; ils sont donc servis par un port séparé (`deploy/nginx/alldocs-storage.conf`, GET/HEAD seulement).

---

## 📦 Image de conteneur

### Contenu

```dockerfile
FROM python:3.11-slim-bookworm
```

| Composant | Rôle |
|---|---|
| `libreoffice-writer` / `impress` / `draw` | Word / PPT → PDF |
| `tesseract-ocr` + `chi_sim` / `chi_tra` | OCR des pages scannées |
| `fonts-noto-cjk` + mappage de polices | Polices chinoises |
| `catdoc` | Secours .doc / .xls hérités |
| `tini` | PID 1, récolte les processus enfants de LibreOffice |

L'image fait environ 1,1–1,4 Go, surtout à cause de LibreOffice. Pour un déploiement PDF uniquement, les
trois paquets `libreoffice-*` peuvent être retirés : l'image tombe à ~400 Mo, la recherche texte reste
fonctionnelle et seul l'aperçu en mise en page d'origine des fichiers Office disparaît.

### Construction

```bash
docker compose build app
docker build -t registry.example.com/alldocs-v2:2.0 .
```

### Conventions d'exécution

| Élément | Valeur | Remarque |
|---|---|---|
| Écoute | `0.0.0.0:7020` | Fixé par `ENV HOST/PORT` de l'image |
| Utilisateur | `alldocs` (uid 10001) | Non root |
| Volume inscriptible | `/data/cache` | Cache d'analyse |
| Contrôle de santé | `GET /healthz` | Configuré dans l'image et le compose |

### Notes Kubernetes

- **replicas à 1** : l'ingestion est une file interne au processus ; plusieurs répliques analyseraient le même fichier deux fois
- `VAULT_CACHE` peut être un `emptyDir`
- Base de données et stockage objet en services externes
- `livenessProbe` / `readinessProbe` sur `GET /healthz` avec `initialDelaySeconds: 40`

---

## Architecture

```
all-docs-v2/
├── app/
│   ├── main.py      Routes FastAPI : pages / API / flux de fichiers / agents
│   ├── db.py        Schéma et accès (index tsvector + pg_trgm)
│   ├── parse.py     Analyseurs par format → texte paginé + blocs structurés + vignettes
│   ├── search.py    Recherche : découpage / double rappel / pondération / groupement / surlignage
│   ├── service.py   Pipeline d'ingestion : stockage → dédup → analyse → découpe → index → inférence
│   ├── store.py     Stockage objet (boto3 ; MinIO / OBS / S3)
│   ├── auth.py      Cookies de session, hachage des mots de passe, limites de connexion
│   ├── users.py     Utilisateurs, rôles, permissions
│   ├── families.py  Collections
│   ├── share.py     Liens de partage : jeton / mot de passe / expiration / quota
│   ├── tokens.py    Jetons agent (jeton par défaut / rotation)
│   ├── agent.py     Authentification agent et journal des appels
│   ├── audit.py     Journal d'audit
│   ├── ratelimit.py Limitation de débit des requêtes
│   ├── cachegc.py   Purge du cache (point d'entrée des tâches planifiées)
│   ├── timeutil.py  Fuseau horaire et formatage
│   └── __init__.py
├── static/
│   ├── index.html   Étagère / recherche / collections / profil
│   ├── reader.html  Lecteur
│   ├── share.html   Page d'arrivée du partage
│   ├── admin.html   Administration
│   ├── login.html · register.html · offline.html
│   ├── app.css · reader.css · admin.css
│   ├── js/          boot.js · app.js · reader.js · admin.js · share.js · login.js · register.js · pwa.js
│   ├── sw.js · manifest.webmanifest · favicon.ico · icon-192.png · icon-512.png
│   └── vendor/      pdf.js 6.5 · x-spreadsheet · yue.css (fichiers locaux, sans CDN)
├── deploy/          systemd · nginx · mappage de polices CJK · initdb
├── docs/            Notes produit · captures
├── scripts/         Scripts de sauvegarde et de supervision
├── tests/           Tests API et UI
├── import.py        CLI d'import en lot
├── migrate_sqlite.py / migrate_v1_mongo.py
└── run.sh
```

Quinze tables : `docs`, `pages`, `chunks`, `collections`, `collection_docs`, `progress`, `jobs`,
`users`, `doc_versions`, `shares`, `share_visits`, `families`, `agent_tokens`, `agent_calls`,
`audit_logs`.

### Implémentation de la recherche

```
ingestion : source ──► segmentation jieba (mode recherche) ──► tokens (séparés par espaces)
                                          └────► tsvector('simple', tokens)  index GIN
            └───► texte brut ──────► index GIN pg_trgm (rappel flou)

requête :  "个人信息安全规范"
             ├─ exact : tokens jieba → tsquery AND → tri ts_rank_cd
             └─ flou  : bigrammes → similarité trgm OR
        ↓
     pondération : titre + phrase exacte + termes épars
        ↓
     groupement : collection / lot / type / année
        ↓
     résultat : pages trouvées + extraits surlignés
```

La segmentation chinoise se fait à l'écriture ; les requêtes construisent `tsquery` avec les mêmes
règles, les deux côtés sont donc d'accord.

### Stratégie d'analyse

| Format | Approche |
|---|---|
| PDF | Extraction PyMuPDF ; les pages trop pauvres en texte passent par tesseract OCR |
| Word | python-docx parcourt les styles de paragraphe pour retrouver les niveaux de titre ; les tableaux deviennent du HTML |
| PPT | python-pptx extrait les zones de texte et les notes par diapositive |
| Excel | openpyxl lit styles de cellules / fusions / formats / formules ; x-spreadsheet rend dans le navigateur |
| Images | tesseract OCR (chi_sim + eng) |
| doc / xls / ppt hérités | secours `catdoc`, ou conversion vers le nouveau format |
| Markdown / HTML | analysés directement en blocs ; HTML garde son rendu d'origine |

- Si un paquet OOXML Office utilise des antislashs comme séparateurs de chemin (p. ex. `ppt\slideMasters/`), `repair_office_zip()` dans `parse.py` normalise les noms d'entrées avant conversion
- Les PDF scannés sont OCRisés sur les 30 premières pages par défaut (`parse_pdf(ocr_limit=30)`), pour qu'un gros fichier ne bloque pas la file de dépôt

---

## API

### Pages

| Chemin | Description |
|---|---|
| `GET /` | Étagère (héberge aussi recherche, collections, profil) |
| `GET /login` · `GET /register` | Connexion / inscription |
| `GET /r/{doc_id}` | Lecteur |
| `GET /me` · `GET /me/{sub}` | Profil et sous-pages (docs / shares / reading / collections / account) |
| `GET /admin` | Administration |
| `GET /s/{token}` · `GET /s/{token}/view` | Page de partage / lecture partagée |
| `GET /offline` · `GET /sw.js` · `GET /manifest.webmanifest` | PWA |

### Documents

| Méthode | Chemin | Description |
|---|---|---|
| GET | `/api/home` | Agrégat d'accueil (stats, récents, poursuivre la lecture, groupes de collections) |
| GET | `/api/docs` | Liste de documents (kind / family / batch / year / sort / limit / offset) |
| GET | `/api/doc-status` | Progression d'analyse pour un lot d'identifiants |
| GET | `/api/doc/{id}` | Détail du document (blocs, voisins, progression de lecture) |
| DELETE | `/api/doc/{id}` | Mettre à la corbeille |
| POST | `/api/doc/{id}/update` | Modifier les métadonnées |
| POST | `/api/doc/{id}/reparse` | Réanalyser |
| POST | `/api/doc/{id}/replace` | Remplacer le contenu (version précédente archivée) |
| GET | `/api/doc/{id}/versions` · POST `/api/doc/{id}/versions/{vid}/restore` | Versions / restauration |
| GET | `/api/doc/{id}/page/{n}` · `/api/doc/{id}/text` | Texte de la page n / texte intégral |
| GET | `/api/doc/{id}/raw` | Octets PDF bruts (plages prises en charge) |
| GET | `/api/doc/{id}/raw-html` | Original HTML (signature de courte durée) |
| GET | `/api/doc/{id}/file` · `/api/doc/{id}/download` | Liens présignés (en ligne / pièce jointe) |
| GET | `/api/doc/{id}/thumb` · `/api/doc/{id}/render/{page}` | Vignette / image de la page n |
| POST | `/api/doc/{id}/progress` · GET `/api/progress` | Enregistrer / lire la progression |
| POST | `/api/upload` | Dépôt en lot (multipart, champ `files`) |
| POST | `/api/bulk` | Lot collection / lot / étiquettes / liste / suppression |
| POST | `/api/download-zip` | Zip de plusieurs documents |

### Recherche et facettes

| Méthode | Chemin | Description |
|---|---|---|
| GET | `/api/search` | Recherche plein texte (q / kind / family / batch / tag / year / group / mode) |
| GET | `/api/facets` | Agrégats de la barre latérale (type / collection / lot / année / étiquette) |
| GET | `/api/stats` | Statistiques de la bibliothèque |

### Listes et collections

| Méthode | Chemin | Description |
|---|---|---|
| GET / POST | `/api/collections` | Lister / créer une liste |
| POST | `/api/collections/{cid}/docs` · DELETE `/api/collections/{cid}/docs/{doc_id}` | Ajouter / retirer un document |
| DELETE | `/api/collections/{cid}` | Supprimer une liste |
| GET / POST | `/api/families` | Lister / créer une collection |
| GET | `/api/families/{fid}` | Détail de collection avec documents paginés |
| POST | `/api/families/{fid}/update` · DELETE `/api/families/{fid}` | Modifier / supprimer (non-classe par défaut) |
| POST | `/api/families/{fid}/bind` · `/reorder` | Ajouter des documents / ordre manuel |

### Corbeille

| Méthode | Chemin | Description |
|---|---|---|
| GET | `/api/trash` | Liste de la corbeille |
| POST | `/api/trash/{doc_id}/restore` | Restaurer |
| DELETE | `/api/trash/{doc_id}` | Suppression définitive (documents en corbeille uniquement) |

### Partage

| Méthode | Chemin | Description |
|---|---|---|
| POST | `/api/doc/{id}/share` | Créer un partage (`scope=doc|family`) |
| GET | `/api/doc/{id}/shares` · `/api/shares` | Partages d'un document / partages que j'ai créés |
| GET | `/api/shares/{sid}/visits` | Journal d'accès |
| DELETE | `/api/shares/{sid}` | Révoquer |
| GET | `/api/s/{token}` | Infos de partage (document ou manifeste de membres) |
| POST | `/api/s/{token}/verify` | Vérifier le mot de passe, renvoyer le point de téléchargement et poser un cookie d'accès |
| GET | `/api/s/{token}/download?doc=` | Téléchargement d'un fichier (compté) |
| GET | `/api/s/{token}/zip` | Zip de la collection entière (compté) |

### Comptes, utilisateurs et permissions

| Méthode | Chemin | Permission | Description |
|---|---|---|---|
| POST | `/api/register` | public | Inscription (le premier compte devient admin) |
| GET | `/api/register_state` | public | Inscription ouverte / premier lancement |
| POST | `/api/login` · `/api/logout` | public | Connexion / déconnexion |
| GET | `/api/auth/state` | public | Session et permissions courantes |
| GET | `/api/me` · `/api/me/overview` | connecté | Profil / statistiques |
| GET | `/api/me/docs` · `/api/me/reading` · `/api/me/shares` | connecté | Mes dépôts / mes lectures / mes partages |
| POST | `/api/me/password` | connecté | Changer le mot de passe |
| POST | `/api/me/claim-orphans` | `manage` | Revendiquer les documents sans propriétaire |
| GET | `/api/users/meta` | `manage` | Permissions et préréglages de rôles |
| GET / POST | `/api/users` | `manage` | Lister / créer des utilisateurs |
| POST | `/api/users/{id}/update` · DELETE `/api/users/{id}` | `manage` | Modifier (rôle / permissions / actif / mot de passe) / supprimer |

### Administration

| Méthode | Chemin | Description |
|---|---|---|
| GET | `/api/admin/docs` | Tous les documents (propriétaire, statut, cause d'échec) |
| POST | `/api/admin/doc/{id}/patch` | Modifier attributs / transférer la propriété / réinitialiser le statut |
| GET | `/api/admin/doc/{id}/history` | Historique des opérations d'un document |
| GET | `/api/admin/audit` · `/api/admin/audit/stats` · POST `/api/admin/audit/purge` | Requête / stats / purge d'audit |
| GET | `/api/admin/tags` · POST `/rename` · DELETE | Gestion des étiquettes |
| GET | `/api/admin/popular` | Documents populaires (vues / téléchargements) |
| GET | `/api/admin/stats` | Statistiques système |

### Agent

| Méthode | Chemin | Description |
|---|---|---|
| GET | `/api/agent/ping` | Sonde de connectivité (sans auth) |
| GET | `/api/agent/info` · `/api/agent/key` · `/api/agent/prompt` | Notes d'API / clé héritée / prompt |
| POST | `/api/agent/search` | Recherche |
| GET | `/api/agent/doc/{id}` · `/download` | Texte intégral / fichier original |
| POST | `/api/agent/upload` | Dépôt |
| GET / DELETE | `/api/agent/calls` | Journal des appels / vider |
| GET / POST | `/api/agent/tokens` | Liste / émission de jetons |
| DELETE | `/api/agent/tokens/{tid}` · POST `/toggle` | Révoquer / activer ou désactiver |
| POST | `/api/agent/tokens/rotate` | Faire tourner le jeton par défaut |

Aussi : `GET /healthz`, `GET /api/_swagger` (bac à sable d'API).

---

## Sécurité

- **Sessions** — cookies sans état signés HMAC-SHA256 (`httponly`, `samesite=lax`) ; changer `SESSION_SECRET` déconnecte tout le monde
- **Révocation immédiate** — chaque requête relit la ligne utilisateur ; désactivation ou changement de permissions immédiat
- **Mots de passe** — PBKDF2-SHA256 / 210k tours, hachage seul
- **Permissions** — centralisées dans `_required_perm()`, mappant chemin et méthode ; actions en lot revérifiées par action
- **Protection admin** — le dernier admin ne peut être rétrogradé, désactivé ni supprimé ; personne ne peut se supprimer
- **Limites de débit** — connexion 10 / 5 min / IP ; inscription 6 / 5 min / IP ; lectures 600 / min ; écritures 120 / min ; mots de passe de partage 20 / min
- **CSP** — `script-src 'self'` par défaut, aucun script en ligne ; le HTML déposé tourne dans une iframe sandbox sans `allow-same-origin`
- **Validation des dépôts** — liste blanche d'extensions, octets magiques, limite de taille, dédup SHA-256
- **Stockage objet** — le proxy public n'autorise que GET / HEAD ; les écritures restent internes
- **Partages** — les identifiants de mot de passe sont des cookies signés HMAC liés à un jeton (12 h) ; les quotas sont tenus côté serveur ; les partages de collection valident l'appartenance via `family_id`
- **Jetons agent** — par utilisateur, hachage seul, désactivation / révocation / rotation
- **En-têtes** — `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`

---

## Tests

`tests/` contient deux suites. Toutes deux tournent sur une instance isolée (base, bucket et port
propres), jamais sur des données de production :

```bash
bash tests/lab.sh               # démarrer l'env isolé → tests API + tests UI → nettoyer
KEEP=1 bash tests/lab.sh        # garder l'environnement pour déboguer
SKIP_UI=1 bash tests/lab.sh     # tests API seuls
```

- **Tests API** `tests/run_all.py` : 401 contrôles — auth et permissions, documents et analyse, recherche, partage, collections, corbeille et versions, administration et agents
- **Tests UI** `tests/ui/run_ui.js` : 165 contrôles dans un vrai Chrome — connexion et inscription, étagère, dépôt, recherche, lecteur, administration, page de partage et mobile

---

## Comparaison avec v1

| | v1 | v2 (ce dépôt) |
|---|---|---|
| Backend | Spring Boot (Maven multi-module) | FastAPI (17 modules Python) |
| Intergiciels | MySQL + Redis + Elasticsearch + MinIO | PostgreSQL + stockage objet |
| Recherche chinoise | greffon d'analyse IK | jieba + pg_trgm |
| Frontend | Vue2 + webpack | HTML/CSS/JS pur, sans build |
| Mobile | mise en page bureau | adaptation dédiée (onglets, tiroir, colonne unique, balayage) |
| Aperçu | composant tiers | pdf.js 6.5 + x-spreadsheet + moteur de réarrangement |
| Déploiement | Docker Compose à quatre conteneurs | un processus + une base + un bucket |
| Utilisateurs | utilisateur unique | multi-utilisateurs, rôles et permissions, inscription et gestion |

---

## Limites connues

- **Processus unique** — l'ingestion est une file interne (2 threads) ; les répliques ne sont pas prises en charge ; la montée en charge exige une file de tâches externe
- **PostgreSQL est une dépendance dure** — le plein texte et le rappel flou reposent sur `tsvector` et `pg_trgm` ; `migrate_sqlite.py` migre les anciennes bases SQLite
- **.doc / .ppt / .xls hérités** — traités par `catdoc` ou LibreOffice ; les mises en page complexes peuvent être perdues
- **OCR** — la qualité dépend de la lisibilité du scan ; les PDF scannés sont limités aux 30 premières pages par défaut
- **Gros fichiers** — 200 Mo par fichier par défaut ; conversion et OCR sont asynchrones après dépôt
- **Navigateurs** — nécessite le support des modules ES (Chrome 90+ / Safari 15+)

---

## Licence

[MIT](LICENSE)

Composants tiers :

- [pdf.js](https://github.com/mozilla/pdf.js) — Apache-2.0
- [x-spreadsheet](https://github.com/myliang/x-spreadsheet) — MIT
- [yue.css](https://github.com/sofish/yue.css) — MIT
