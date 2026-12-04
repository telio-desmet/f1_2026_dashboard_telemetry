# F1 2026 Dashboard Telemetry

Petit logiciel Django avec interface web.

## Commandes de lancement

Depuis la racine du projet :

```powershell
python -m pip install -r requirements.txt
python manage.py check
python manage.py runserver --noreload
```

Ouvrir :

```text
http://127.0.0.1:8000
```

Lancer en local uniquement :

```powershell
python manage.py runserver --noreload 127.0.0.1:8000
```

Lancer accessible sur le réseau local :

```powershell
python manage.py runserver --noreload 0.0.0.0:8000
```

Puis ouvrir `http://<IP_DE_TA_MACHINE>:8000`.

Le listener UDP F1 démarre automatiquement avec `python manage.py runserver`. `--noreload` évite de lancer le listener plusieurs fois.

## Ancien mode terminal

Optionnel, sans Django :

```powershell
python main.py
```

Ne pas lancer `python main.py` en même temps que `python manage.py runserver`, sinon les deux écoutent le même port UDP `20777`.

## Réglages F1

Dans le jeu :

- UDP Telemetry : **On**
- UDP Port : `20777`
- UDP IP Address : `127.0.0.1` si le jeu et Django sont sur la même machine
- UDP Format : `2026`
- UDP Send Player Names : **On** si l'option existe

## Stopper

`Ctrl+C` dans le terminal.
