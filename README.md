# F1 2026 Dashboard Telemetry

Dashboard / télémétrie **F1 2026**. Écoute la télémétrie **UDP** du jeu (ou d'un
simulateur) au format **`packetFormat = 2026`** sur le port **`20777`**.

Deux façons de l'utiliser :

- **`main.py`** — listener UDP *standalone*, **aucune dépendance**, affichage console.
- **`manage.py runserver`** — app Django **`dashboard`** : page web + API JSON.
- **`simulate_monza.py`** — petit **simulateur F1 2026 Monza** (stdlib pur) pour
  tester **sans le jeu**, sur un PC peu puissant.

---

## 0. Prérequis

```bash
# se placer à la racine du projet
cd f1_2026_dashboard_telemetry

# Python 3 (vérifier)
python --version            # ou : python3 --version ; Windows : py --version
```

> Sur la plupart des systèmes, `python3` marche partout. Sur Windows, le
> lanceur `py` marche aussi (`py main.py`, `py manage.py runserver`).
> Remplace `python` par `python3` (ou `py`) dans toutes les commandes ci-dessous.

### Installer les dépendances (nécessaire uniquement pour Django)

Le listener `main.py` **et** le simulateur `simulate_monza.py` sont **stdlib
pur** : rien à installer. Seule l'app Django a besoin de Django.

```bash
# (recommandé) environnement virtuel
python -m venv .venv

# activer l'environnement virtuel
#   Windows PowerShell :   .\.venv\Scripts\Activate.ps1
#   Windows cmd        :   .venv\Scripts\activate.bat
#   Linux / macOS      :   source .venv/bin/activate

# installer les dépendances (Django)
python -m pip install -r requirements.txt
# ou directement : python -m pip install "Django>=6.0,<7.0"
```

---

## 1. Lancer le code à tester (un terminal)

### Option A — listener console standalone (sans rien installer)

```bash
python main.py
# écoute UDP 0.0.0.0:20777, format 2026 ; Ctrl+C pour arrêter
```

### Option B — dashboard Django (page web + API)

```bash
python manage.py runserver
# -> http://127.0.0.1:8000           (page dashboard)
# -> http://127.0.0.1:8000/api/state (API JSON)
```

Variantes Django utiles :

```bash
python manage.py runserver 127.0.0.1:8000      # adresse/port explicites
python manage.py runserver 8000                # port seul
python manage.py runserver --noreload          # sans autoreload
python manage.py runserver 0.0.0.0:8000        # accessible sur le réseau local
```

> L'app écoute automatiquement l'UDP **20777** quand `runserver` démarre
> (`dashboard/apps.py`). Aucune migration nécessaire (pas de modèle en base).

---

## 2. Lancer le simulateur Monza (second terminal)

**Terminal 1** = le code à tester (voir §1). **Terminal 2** = le simulateur.
Le simulateur émet des paquets UDP F1 2026 vers `127.0.0.1:20777`.

```bash
python simulate_monza.py                 # course Monza de 3 tours, 1 s/tour
python simulate_monza.py --fast          # sans pause, instantané
python simulate_monza.py --delay 0.2     # 0,2 s entre deux tours
python simulate_monza.py --laps 53       # course Monza complète (53 tours)
python simulate_monza.py --laps 3        # exactement le scénario (défaut)
python simulate_monza.py --no-udp        # affichage seul, rien envoyé
python simulate_monza.py --check         # vérifier le scénario, rien émettre
python simulate_monza.py --quiet         # n'afficher rien
python simulate_monza.py --send-end      # émettre aussi l'événement SEND
python simulate_monza.py --host 127.0.0.1 --port 20777   # cible UDP
```

### Enchaînement complet (2 terminaux)

```bash
# Terminal 1
python manage.py runserver               # OU : python main.py

# Terminal 2
python simulate_monza.py --fast
```

Puis, app Django : ouvrir **http://127.0.0.1:8000**.

### Tout en une commande (sans 2e terminal interactif)

```bash
# démarrer le serveur en arrière-plan, lancer le simu, puis l'arrêter
python manage.py runserver --noreload &  sleep 2 ; python simulate_monza.py --fast ; kill %1
# Windows PowerShell :
#   Start-Process python -ArgumentList "manage.py","runserver","--noreload" ; Start-Sleep 2 ; python simulate_monza.py --fast
```

### Sans rien émettre (test du simulateur seul, PC peu puissant)

```bash
python simulate_monza.py --no-udp --fast
python simulate_monza.py --check
```

---

## 3. Scénario du simulateur

Circuit **Monza (Autodromo Nazionale Monza)**, format **F1 2026**, **22 voitures**.
Déterministe :

- **Départ** : P1 **Verstappen**, P2 **Leclerc**, P3 **Gasly** (P4 Piastri…).
- **Après 3 tours** : P1 **Gasly**, P2 **Leclerc**, P3 **Piastri** (P4 Verstappen).

Paquets émis (même en-tête que le jeu, `struct "<HBBBBBQfIIBB"`, 29 o.) :
Event **`SSTA`**, **Session** (Monza, id piste 11), **Participants** (id 4,
60 o./pilote, `m_raceNumber`@8, `m_name`@10), **LapData** (id 2, 57 o./voiture,
`m_carPosition`@32, `m_resultStatus`@45, `m_gridPosition`, `m_currentLapNum`…),
Event **`OVTK`** (dépassements), `SEND` optionnel (`--send-end`).

> Note : le parseur du projet remet son état à zéro sur **`SEND`**. `SEND`
> n'est donc **pas** émis par défaut ; `--send-end` l'active.

---

## 4. Résumé des commandes de lancement

```bash
# --- listener standalone (aucune dépendance) ---
python main.py

# --- dashboard Django ---
python -m pip install -r requirements.txt
python manage.py runserver                 # http://127.0.0.1:8000  |  /api/state

# --- simulateur F1 2026 Monza (aucune dépendance) ---
python simulate_monza.py                   # 3 tours
python simulate_monza.py --fast            # instantané
python simulate_monza.py --laps 53         # GP Monza complet
python simulate_monza.py --no-udp          # sans envoyer
python simulate_monza.py --check           # auto-test du scénario

# --- sans le jeu : 2 terminaux ---
# T1: python manage.py runserver     T2: python simulate_monza.py --fast
# T1: python main.py                 T2: python simulate_monza.py --fast
```

`Ctrl+C` pour arrêter le listener / le serveur / le simulateur.
