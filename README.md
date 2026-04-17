# LoL Winrate Analyzer

Application web locale pour analyser ton historique **League of Legends** et identifier **quand tu gagnes le plus** : heure de jeu, jour de la semaine, mois de l'année, champion, mode de jeu.

![Stack](https://img.shields.io/badge/Python-Flask-blue) ![DB](https://img.shields.io/badge/Cache-SQLite-green) ![Frontend](https://img.shields.io/badge/Frontend-HTML%2FJS%2FChart.js-gold)

---

## Fonctionnalités

- **7 onglets d'analyse** : Insights · Heures · Jours · Mois · Tendance · Mode · Champions
- **Cache SQLite local** — télécharge une seule fois, re-analyse instantanément
- **Mode sans clé API** — visualise les stats depuis le cache même si la clé a expiré
- **Delta intelligent** — ne fetch que les nouveaux matchs à chaque lancement
- **Insights auto-générés** — recommandations basées sur tes données (meilleure heure, champion optimal, etc.)
- **Interface dark LoL-themed** avec Chart.js

---

## Prérequis

- Python 3.9+
- Une clé API Riot (dev key gratuite sur [developer.riotgames.com](https://developer.riotgames.com), expire toutes les 24h)

---

## Installation

### Sur Termux (Android)

```bash
# 1. Installer les dépendances système
pkg update && pkg install python git

# 2. Cloner le projet
git clone https://github.com/Woupa/lol-winrate-analyzer.git
cd lol-winrate-analyzer

# 3. Installer les dépendances Python
pip install flask requests

# 4. Lancer
python app.py
```

Ouvre ensuite **`http://127.0.0.1:5000`** dans ton navigateur Android.

---

### Sur ordinateur (Linux / macOS)

```bash
# 1. Cloner le projet
git clone https://github.com/Woupa/lol-winrate-analyzer.git
cd lol-winrate-analyzer

# 2. Créer un environnement virtuel (recommandé)
python3 -m venv venv
source venv/bin/activate

# 3. Installer les dépendances
pip install flask requests

# 4. Lancer
python app.py
```

Ouvre **`http://127.0.0.1:5000`** dans ton navigateur.

---

### Sur Windows

```powershell
# 1. Cloner le projet
git clone https://github.com/Woupa/lol-winrate-analyzer.git
cd lol-winrate-analyzer

# 2. Créer un environnement virtuel
python -m venv venv
venv\Scripts\activate

# 3. Installer les dépendances
pip install flask requests

# 4. Lancer
python app.py
```

Ouvre **`http://127.0.0.1:5000`** dans ton navigateur.

---

## Utilisation

1. **Génère une clé API** sur [developer.riotgames.com](https://developer.riotgames.com) → section "Development API Key" → Regenerate
2. **Lance le serveur** : `python app.py`
3. **Ouvre** `http://127.0.0.1:5000`
4. **Entre** ta clé API + ton Riot ID (`Pseudo#TAG`) + ta région
5. Clique **"Analyser"** — l'app télécharge ton historique (~2 min pour 100 matchs)
6. Les prochaines fois, clique **"Voir stats sans clé"** si ta clé a expiré

### Clé API expirée ?

La clé dev Riot expire toutes les **24h**. Si tu as déjà analysé une fois :
- Un bouton **"Voir stats sans clé"** apparaît sur la page d'accueil
- Il utilise directement le cache SQLite local sans appeler l'API

---

## Architecture

```
lol-winrate-analyzer/
├── app.py                  # Backend Flask + logique Riot API + SQLite
├── templates/
│   └── index.html          # Frontend SPA (HTML + CSS + JS + Chart.js CDN)
├── data/                   # Créé automatiquement au premier lancement
│   └── matches.db          # Cache SQLite (gitignored)
└── README.md
```

### Flow technique

```
Browser → Flask (localhost:5000)
             ├── POST /api/analyze      → lance un thread background
             ├── GET  /api/status/{id}  → poll toutes les 2s (progression)
             └── GET  /api/cache-info   → stats du cache local

Thread background :
  1. Résolution PUUID via /riot/account/v1/accounts/by-riot-id/{name}/{tag}
  2. Fetch liste des IDs distants, comparaison avec cache SQLite
  3. Fetch uniquement les nouveaux matchs (sleep 1.3s entre chaque, rate limit Riot)
  4. Sauvegarde en SQLite
  5. Agrégation complète depuis le cache
  6. Calcul des insights
```

### Routing Riot API

| Région | Platform | Regional |
|--------|----------|----------|
| EUW, EUNE, TR, RU | euw1 / eun1 / tr1 / ru | europe |
| NA, BR, LAN, LAS | na1 / br1 / la1 / la2 | americas |
| KR, JP | kr / jp1 | asia |
| OCE | oc1 | sea |

### Rate limits (clé dev)

- 20 req / 1 seconde
- 100 req / 2 minutes → `sleep(1.3)` entre chaque match detail

---

## Queue IDs supportés

| ID | Mode |
|----|------|
| 420 | Solo/Duo |
| 440 | Flex |
| 450 | ARAM |
| 480 | Swiftplay |
| 490 | Quickplay |
| 400 | Normal Draft |
| 430 | Normal Blind |
| 700 | Clash |
| 900 | ARURF |
| 1700 | Arena |
| 1900 | URF |

---

## Prompt IA pour recréer ce projet

Si tu veux qu'une IA recrée ce projet from scratch, voici le prompt à lui donner :

---

> **Contexte :** Je veux analyser mon historique League of Legends pour identifier quand je gagne le plus (heure de jeu, jour de la semaine, mois de l'année, champion, mode de jeu).
>
> **Environnement :** Termux sur Android (Python disponible, pas de Node/npm).
>
> **Contraintes :**
> - L'API Riot a des restrictions CORS → impossible d'appeler depuis le navigateur → besoin d'un backend Python
> - La clé API dev expire toutes les 24h → le cache est indispensable
> - Rate limit : 100 req / 2 minutes → sleep(1.3s) entre chaque appel
>
> **Ce que je veux :**
> 1. Une interface web simple : je rentre mon Riot ID (`Pseudo#TAG`) + ma région + ma clé API → l'app récupère tout automatiquement
> 2. Un cache SQLite local pour ne pas re-télécharger les matchs déjà connus
> 3. Un mode "sans clé" quand la clé a expiré (utilise le cache directement)
> 4. Un dashboard avec : winrate par heure / jour / mois / tendance / mode de jeu / champion + insights automatiques
>
> **Stack à utiliser :**
> - Backend : Flask (Python) avec threading pour l'analyse en background
> - Frontend : HTML/CSS/JS vanilla + Chart.js via CDN (pas de React, pas de npm)
> - DB : SQLite via le module `sqlite3` natif Python
> - Polling : le frontend poll `/api/status/{job_id}` toutes les 2s pour la progression
>
> **Architecture :**
> ```
> app.py                  → Flask + Riot API proxy + SQLite cache + threading
> templates/index.html    → SPA complète (3 écrans : login / loading / dashboard)
> data/matches.db         → cache SQLite (gitignored)
> ```
>
> **Flow Riot API :**
> 1. `GET /riot/account/v1/accounts/by-riot-id/{name}/{tag}` (regional routing) → PUUID
> 2. `GET /lol/match/v5/matches/by-puuid/{puuid}/ids?count=100` (paginated, stop quand on tombe sur des IDs déjà en cache)
> 3. `GET /lol/match/v5/matches/{matchId}` pour chaque nouveau match → extraire `win`, `gameCreation`, `championName`, `queueId`
>
> **Schéma SQLite :**
> ```sql
> CREATE TABLE matches (
>     match_id TEXT PRIMARY KEY,
>     puuid    TEXT,
>     game_ts  INTEGER,
>     win      INTEGER,
>     champion TEXT,
>     queue_id INTEGER,
>     raw      TEXT
> )
> ```
>
> **Agrégations à calculer :** by_hour (0-23), by_day (0-6), by_month (1-12), by_month_year (YYYY-MM), by_queue, by_champion
>
> **Insights automatiques à générer :** meilleure/pire heure, meilleur/pire jour, meilleur mois, champion recommandé, mode de jeu optimal, tendance récente (delta entre les 2 derniers mois)
>
> **UI :** dark theme inspiré LoL (fond #060c18, gold #c89b3c), police Cinzel + Rajdhani (Google Fonts), Chart.js pour les graphiques (barres colorées selon WR : ≥60% vert, ≥50% or, <45% rouge)

---

## Dépendances Python

```
flask
requests
```

Modules stdlib utilisés : `sqlite3`, `threading`, `uuid`, `json`, `os`, `time`, `datetime`, `collections.defaultdict`
