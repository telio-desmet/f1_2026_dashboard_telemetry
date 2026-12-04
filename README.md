# F1 2026 Dashboard Telemetry

Dashboard / télémétrie F1 2026. Écoute la télémétrie UDP du jeu (ou d'un
simulateur) au format **packetFormat = 2026** sur le port **20777**.

## Simulateur Monza (sans le jeu, PC peu puissant)

`simulate_monza.py` est un petit générateur **Python stdlib pur** (aucune
dépendance, CPU quasi nul) qui émet des paquets UDP F1 2026 sur
`127.0.0.1:20777`, pour tester le code **sans faire tourner le jeu**.

Circuit : **Monza**. Scénario déterministe :

- **Départ** : P1 **Verstappen**, P2 **Leclerc**, P3 **Gasly**.
- **Après 3 tours** : P1 **Gasly**, P2 **Leclerc**, P3 **Piastri**.

```bash
# Terminal 1 : le code à tester
python main.py                       # OU : python manage.py runserver

# Terminal 2 : le simulateur
python simulate_monza.py             # course de 3 tours, 1 s/tour
python simulate_monza.py --fast      # sans pause, instantané
python simulate_monza.py --laps 53   # course Monza complète (53 tours)
python simulate_monza.py --delay 0.2 # plus rapide
python simulate_monza.py --no-udp    # affichage seul, rien envoyé
python simulate_monza.py --check     # vérifier le scénario, rien émettre
python simulate_monza.py --host 127.0.0.1 --port 20777
```

Paquets émis (même en-tête que le jeu, `struct "<HBBBBBQfIIBB"`, 29 o.) :
Event `SSTA`, Session (Monza, id 11), Participants (id 4), LapData (id 2,
57 o./voiture, `m_carPosition` @32, `m_resultStatus` @45), Event `OVTK`
(dépassements) ; `SEND` optionnel (`--send-end`).
