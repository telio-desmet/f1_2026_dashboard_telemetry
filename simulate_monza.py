#!/usr/bin/env python3
"""Simulateur F1 2026 — circuit de Monza (Autodromo Nazionale Monza).

Petit générateur de télémétrie **UDP** au format F1 2026 (`packetFormat = 2026`),
pensé pour tester ce projet (`main.py`, app Django `dashboard`) **sans le jeu**
et sur un PC peu puissant :

- Python *stdlib* uniquement (aucune dépendance, aucun GPU, CPU quasi nul).
- Paquets UDP minuscules envoyés sur 127.0.0.1:20777 (port du projet).
- Scénario déterministe :

  * Circuit : Monza.
  * Départ (P1→P3) : **P1 Verstappen, P2 Leclerc, P3 Gasly**.
  * Après **3 tours** : **P1 Gasly, P2 Leclerc, P3 Piastri**.

Paquets émis (même en-tête que le vrai jeu, `struct "<HBBBBBQfIIBB"`, 29 octets) :

  * Event `SSTA` (début de session) au départ ;
  * Session (id 1, circuit Monza, id piste 11) ;
  * Participants (id 4, 60 octets/pilote, `m_raceNumber` @8, `m_name` @10, 32 o.) ;
  * LapData (id 4→2, 57 octets/voiture, `m_carPosition` @32, `m_resultStatus` @45) ;
  * Event `OVTK` (dépassement) aux changements de position ;
  * Event `SEND` (fin de session) seulement avec `--send-end`.

Utilisation :

    # Terminal 1 : le code à tester
    python main.py                       # OU : python manage.py runserver

    # Terminal 2 : le simulateur (PC peu puissant, aucun jeu nécessaire)
    python simulate_monza.py             # course de 3 tours, progression progressive (rythme lisible)
    python simulate_monza.py --delay 0.8 --step-delay 0.3  # rythme un peu plus rapide
    python simulate_monza.py --fast      # sans pause, instantané
    python simulate_monza.py --laps 53   # course Monza complète (53 tours)
    python simulate_monza.py --no-udp    # ne rien envoyer, juste afficher
    python simulate_monza.py --check     # vérifier le scénario, sans rien émettre
"""

from __future__ import annotations

import argparse
import math
import socket
import struct
import sys
import time
from dataclasses import dataclass

# --- Constantes du protocole (identiques à main.py / dashboard/telemetry.py) ---

PACKET_FORMAT = 2026  # UDP Format F1 2026 / F1 25 + 2026 Season Pack

HEADER = struct.Struct("<HBBBBBQfIIBB")  # 29 octets

PACKET_MOTION = 0
PACKET_SESSION = 1
PACKET_LAP_DATA = 2
PACKET_EVENT = 3
PACKET_PARTICIPANTS = 4

# CarMotionData, F1 2026 (24 voitures max, G-forces en int16 -> 54 octets/voiture)
CAR_MOTION = struct.Struct("<ffffffhhhhhhhhhfff")  # 54 octets
MAX_CARS_MOTION = 24

EVENT_SESSION_STARTED = b"SSTA"
EVENT_SESSION_ENDED = b"SEND"
EVENT_OVERTAKE = b"OVTK"

RESULT_ACTIVE = 2
RESULT_FINISHED = 3

PARTICIPANT_SIZE = 60
PARTICIPANT_RACE_NUMBER_OFFSET = 8
PARTICIPANT_NAME_OFFSET = 10
PARTICIPANT_NAME_LEN = 32

LAPDATA_SIZE = 57
LAPDATA_POSITION_OFFSET = 32  # m_carPosition
LAPDATA_CURRENT_LAP_OFFSET = 33  # m_currentLapNum
LAPDATA_GRID_POSITION_OFFSET = 43  # m_gridPosition
LAPDATA_DRIVER_STATUS_OFFSET = 44  # m_driverStatus
LAPDATA_RESULT_STATUS_OFFSET = 45  # m_resultStatus

# --- Circuit ---

TRACK = "Monza"
TRACK_LONG_NAME = "Autodromo Nazionale Monza"
TRACK_ID_MONZA = 11  # id piste Monza dans les jeux F1 (non utilisé par le parseur)
TRACK_LENGTH_M = 5793  # ~5,793 km
MONZA_RACE_LAPS = 53  # distance officielle d'un GP de Monza
MONZA_LAP_TIME_MS = 81_500  # ~1 min 21 s au Monza, pour remplir les champs de temps

SESSION_UID = 0xF1_2026_11  # constant pour cette session
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 20777
DEFAULT_LAPS = 3  # le scénario se joue sur 3 tours
DEFAULT_DELAY = 0.25  # secondes entre deux tours
DEFAULT_STEP_DELAY = 0.08  # secondes entre deux mises à jour pendant un tour
DEFAULT_STEPS_PER_LAP = 64  # sous-étapes par tour (tracé Monza fluide)


@dataclass(frozen=True)
class Driver:
    name: str  # nom envoyé dans m_name
    number: int  # m_raceNumber
    team: str


# Grille F1 2026 (22 voitures, 11 équipes). Les 4 pilotes du scénario sont
# placés en tête (carIndex 0-3). Le remplissage exact des autres sièges n'est
# pas critique pour tester le code. carIndex = indice dans cette liste.
DRIVERS: list[Driver] = [
    Driver("Verstappen", 1, "Red Bull Racing"),       # idx 0 — P1 départ
    Driver("Leclerc", 16, "Ferrari"),             # idx 1 — P2 départ / P2 final
    Driver("Gasly", 10, "Alpine"),                 # idx 2 — P3 départ / P1 final
    Driver("Piastri", 81, "McLaren"),               # idx 3 — P3 final
    Driver("Norris", 4, "McLaren"),
    Driver("Hamilton", 44, "Ferrari"),
    Driver("Russell", 63, "Mercedes"),
    Driver("Antonelli", 12, "Mercedes"),
    Driver("Alonso", 14, "Aston Martin"),
    Driver("Stroll", 18, "Aston Martin"),
    Driver("Albon", 23, "Williams"),
    Driver("Sainz", 55, "Williams"),
    Driver("Colapinto", 43, "Alpine"),
    Driver("Hadjar", 6, "Red Bull Racing"),
    Driver("Bearman", 87, "Haas F1 Team"),
    Driver("Ocon", 31, "Haas F1 Team"),
    Driver("Hulkenberg", 27, "Audi"),
    Driver("Bortoleto", 5, "Audi"),
    Driver("Lawson", 30, "Racing Bulls"),
    Driver("Lindblad", 41, "Racing Bulls"),
    Driver("Bottas", 77, "Cadillac"),
    Driver("Perez", 11, "Cadillac"),
]

N_CARS = len(DRIVERS)

# carIndex des 4 pilotes du scénario
CAR_VERSTAPPEN = 0
CAR_LECLERC = 1
CAR_GASLY = 2
CAR_PIASTRI = 3

TEAM_IDS = {team: i for i, team in enumerate(sorted({d.team for d in DRIVERS}))}

# --- Géométrie du circuit de Monza (Autodromo Nazionale Monza) ---
# Coordonnées normalisées (X = Est/Ouest, Z = Nord/Sud, ligne droite principale à gauche montant vers le nord)
_MONZA_RAW_WAYPOINTS: list[tuple[float, float]] = [
    # Ligne droite de départ/arrivée (sens inverse horaire -> sens réel horaire)
    (-350.0, 260.0),
    (-350.0, 40.0),
    (-350.0, -210.0),
    (-350.0, -450.0),
    # Variante del Rettifilo (chicane droite-gauche)
    (-335.0, -520.0),
    (-290.0, -515.0),
    (-275.0, -565.0),
    (-215.0, -580.0),
    # Curva Grande (grande courbe rapide à droite)
    (-90.0, -575.0),
    (55.0, -520.0),
    (175.0, -430.0),
    (265.0, -310.0),
    # Variante della Roggia
    (295.0, -235.0),
    (270.0, -185.0),
    (325.0, -140.0),
    # Curva di Lesmo 1 & 2
    (425.0, -110.0),
    (470.0, -40.0),
    (455.0, 55.0),
    (395.0, 120.0),
    # Curva del Serraglio (ligne droite vers Ascari)
    (260.0, 165.0),
    (120.0, 210.0),
    (15.0, 255.0),
    # Variante Ascari
    (-40.0, 225.0),
    (-80.0, 295.0),
    (-145.0, 335.0),
    # Ligne droite de retour vers la Parabolica
    (-150.0, 480.0),
    (-155.0, 630.0),
    # Curva Alboreto (Parabolica)
    (-175.0, 725.0),
    (-245.0, 765.0),
    (-320.0, 735.0),
    (-355.0, 650.0),
    (-355.0, 460.0),
]


def _build_monza_loop(samples: int = 240) -> list[tuple[float, float]]:
    """Lisse (Chaikin) et ré-échantillonne Monza à pas constant, mis à l'échelle TRACK_LENGTH_M."""
    pts = list(_MONZA_RAW_WAYPOINTS)
    # 2 passes de lissage de Chaikin (courbe fermée)
    for _ in range(2):
        nxt: list[tuple[float, float]] = []
        n = len(pts)
        for i in range(n):
            x0, z0 = pts[i]
            x1, z1 = pts[(i + 1) % n]
            nxt.append((0.75 * x0 + 0.25 * x1, 0.75 * z0 + 0.25 * z1))
            nxt.append((0.25 * x0 + 0.75 * x1, 0.25 * z0 + 0.75 * z1))
        pts = nxt

    cum = [0.0]
    n = len(pts)
    for i in range(n):
        x0, z0 = pts[i]
        x1, z1 = pts[(i + 1) % n]
        cum.append(cum[-1] + math.hypot(x1 - x0, z1 - z0))

    raw_len = cum[-1]
    scale = TRACK_LENGTH_M / raw_len
    sampled: list[tuple[float, float]] = []
    seg = 0
    for k in range(samples):
        target = (k / samples) * raw_len
        while seg + 1 < n and cum[seg + 1] < target:
            seg += 1
        d0, d1 = cum[seg], cum[seg + 1]
        t = (target - d0) / (d1 - d0) if d1 > d0 else 0.0
        x0, z0 = pts[seg]
        x1, z1 = pts[(seg + 1) % n]
        sampled.append(((x0 + (x1 - x0) * t) * scale, (z0 + (z1 - z0) * t) * scale))
    return sampled


MONZA_LOOP: list[tuple[float, float]] = _build_monza_loop()


def monza_pose(lap_distance: float) -> tuple[float, float, float, float, float]:
    """Retourne (x, z, yaw, dir_x, dir_z) à `lap_distance` mètres sur un tour de Monza."""
    n = len(MONZA_LOOP)
    frac = (lap_distance % TRACK_LENGTH_M) / TRACK_LENGTH_M
    pos = frac * n
    i0 = int(pos) % n
    i1 = (i0 + 1) % n
    t = pos - int(pos)
    x0, z0 = MONZA_LOOP[i0]
    x1, z1 = MONZA_LOOP[i1]
    x = x0 + (x1 - x0) * t
    z = z0 + (z1 - z0) * t
    dx = x1 - x0
    dz = z1 - z0
    norm = math.hypot(dx, dz) or 1.0
    dir_x = dx / norm
    dir_z = dz / norm
    yaw = math.atan2(dir_x, dir_z)
    return x, z, yaw, dir_x, dir_z


# --- Construction du scénario déterministe ---

_SCENARIO_CARS = {CAR_VERSTAPPEN, CAR_LECLERC, CAR_GASLY, CAR_PIASTRI}


def _rest() -> list[int]:
    """carIndex des voitures hors scénario, dans l'ordre."""
    return [i for i in range(N_CARS) if i not in _SCENARIO_CARS]


def _position(order: list[int], car_index: int) -> int:
    return order.index(car_index) + 1


# Ordre au départ (tour 1) : P1 VER, P2 LEC, P3 GAS, P4 PIA, puis le reste.
START_ORDER: list[int] = [CAR_VERSTAPPEN, CAR_LECLERC, CAR_GASLY, CAR_PIASTRI] + _rest()

# Ordre après 3 tours : P1 GAS, P2 LEC, P3 PIA, puis le reste (P4 VER…).
LAP3_ORDER: list[int] = [CAR_GASLY, CAR_LECLERC, CAR_PIASTRI, CAR_VERSTAPPEN] + _rest()

SCENARIO_LAPS = 3


def order_for_lap(lap_completed: int) -> list[int]:
    """Ordre (P1..PN, carIndex) après `lap_completed` tours terminés.

    - 0 tour           -> ordre de départ
    - tours 1 et 2     -> inchangé
    - tour 3 et au-delà-> ordre cible P1 GAS / P2 LEC / P3 PIA
    """
    if lap_completed < SCENARIO_LAPS:
        return list(START_ORDER)
    return list(LAP3_ORDER)


def grid_position(car_index: int) -> int:
    """Position de départ (m_gridPosition) d'une voiture."""
    return _position(START_ORDER, car_index)


def top3_text(order: list[int]) -> str:
    names = [DRIVERS[i].name.split()[-1] for i in order[:3]]
    return f"P1 {names[0]} | P2 {names[1]} | P3 {names[2]}"


def order_text(order: list[int]) -> str:
    return "  ".join(
        f"P{pos} {DRIVERS[car].name.split()[-1]}"
        for pos, car in enumerate(order, start=1)
    )


def overtakes(prev: list[int], curr: list[int]) -> list[tuple[int, int]]:
    """Dépassements entre deux ordres : liste (overtaking_idx, overtaken_idx).

    Un dépassement = une inversion de paire : X était derrière Y avant, X est
    devant Y maintenant. (`OVTK` du jeu F1.)
    """
    prev_pos = {car: p for p, car in enumerate(prev)}
    curr_pos = {car: p for p, car in enumerate(curr)}
    events: list[tuple[int, int]] = []
    cars = list(curr)
    for x in cars:
        for y in cars:
            if x == y:
                continue
            # x passe devant y
            if prev_pos[x] > prev_pos[y] and curr_pos[x] < curr_pos[y]:
                events.append((x, y))
    # tri stable : les dépassements du pilote qui gagne le plus de places d'abord
    events.sort(key=lambda e: (curr_pos[e[0]] - prev_pos[e[0]], e[0]))
    return events


def interpolated_order(prev: list[int], curr: list[int], progress: float) -> list[int]:
    """Ordre intermédiaire entre `prev` et `curr`.

    `progress` = 0.0 -> ordre de départ, 1.0 -> ordre d'arrivée.
    Les positions intermédiaires sont arrondies : les voitures se déplacent
    progressivement au lieu de "sauter" d'un coup à la fin du tour.
    """
    if progress <= 0:
        return list(prev)
    if progress >= 1:
        return list(curr)

    prev_pos = {car: p for p, car in enumerate(prev)}
    curr_pos = {car: p for p, car in enumerate(curr)}

    # Position cible pour chaque voiture, arrondie au plus proche.
    positions: dict[int, int] = {}
    for car in curr:
        target = round(prev_pos[car] + (curr_pos[car] - prev_pos[car]) * progress)
        # évite les collisions en cas d'arrondi identique
        while any(p == target for p in positions.values()):
            target += 1
        positions[car] = target

    return sorted(curr, key=lambda car: positions[car])


def check_scenario() -> None:
    """Vérifie les invariants du scénario (appelé toujours + mode --check)."""
    assert N_CARS >= 4, "il faut au moins 4 voitures"

    start = order_for_lap(0)
    assert _position(start, CAR_VERSTAPPEN) == 1, "départ : P1 Verstappen"
    assert _position(start, CAR_LECLERC) == 2, "départ : P2 Leclerc"
    assert _position(start, CAR_GASLY) == 3, "départ : P3 Gasly"

    # inchangé aux tours 1 et 2
    assert order_for_lap(1) == start, "tour 1 : ordre inchangé"
    assert order_for_lap(2) == start, "tour 2 : ordre inchangé"

    after3 = order_for_lap(SCENARIO_LAPS)
    assert _position(after3, CAR_GASLY) == 1, "après 3 tours : P1 Gasly"
    assert _position(after3, CAR_LECLERC) == 2, "après 3 tours : P2 Leclerc"
    assert _position(after3, CAR_PIASTRI) == 3, "après 3 tours : P3 Piastri"

    # longueurs / permutations valides
    assert sorted(start) == list(range(N_CARS))
    assert sorted(after3) == list(range(N_CARS))


# --- Construction des paquets UDP (format F1 2026) ---


def build_header(packet_id: int, session_time: float, frame: int) -> bytes:
    return HEADER.pack(
        PACKET_FORMAT,   # m_packetFormat
        26,              # m_gameYear (F1 2026)
        1,               # m_gameMajorVersion
        0,               # m_gameMinorVersion
        1,               # m_packetVersion
        packet_id,       # m_packetId
        SESSION_UID,     # m_sessionUID
        float(session_time),  # m_sessionTime
        frame,           # m_frameIdentifier
        frame,           # m_overallFrameIdentifier
        0,               # m_playerCarIndex
        255,             # m_secondaryPlayerCarIndex
    )


def build_event(code: bytes, details: bytes = b"", session_time: float = 0.0, frame: int = 0) -> bytes:
    return build_header(PACKET_EVENT, session_time, frame) + code + details


def build_participants(session_time: float, frame: int) -> bytes:
    body = bytearray()
    body.append(N_CARS)  # m_numActiveCars
    for idx, driver in enumerate(DRIVERS):
        rec = bytearray(PARTICIPANT_SIZE)
        rec[0] = 1                              # m_aiControlled
        rec[1] = idx                            # m_driverId
        rec[2] = 255                            # m_networkId
        rec[3] = TEAM_IDS[driver.team]          # m_teamId
        rec[4] = 0                              # m_myTeam
        rec[PARTICIPANT_RACE_NUMBER_OFFSET] = driver.number & 0xFF  # m_raceNumber
        rec[9] = 0                              # m_nationality
        name = driver.name.encode("utf-8")[: PARTICIPANT_NAME_LEN - 1]
        rec[PARTICIPANT_NAME_OFFSET:PARTICIPANT_NAME_OFFSET + len(name)] = name  # m_name[32]
        rec[42] = 0                             # m_yourTelemetry
        rec[43] = 0                             # m_showOnlineNames
        body += rec
    return build_header(PACKET_PARTICIPANTS, session_time, frame) + bytes(body)


def build_session(session_time: float, frame: int, total_laps: int = MONZA_RACE_LAPS) -> bytes:
    """Paquet Session minimal (id 1) aux offsets officiels F1 2026. Circuit Monza = id 11."""
    body = bytearray(64)
    struct.pack_into("<B", body, 0, 0)                      # m_weather (Clear)
    struct.pack_into("<b", body, 1, 34)                     # m_trackTemperature
    struct.pack_into("<b", body, 2, 24)                     # m_airTemperature
    struct.pack_into("<B", body, 3, total_laps & 0xFF)      # m_totalLaps
    struct.pack_into("<H", body, 4, TRACK_LENGTH_M)         # m_trackLength (abs 33-34)
    struct.pack_into("<B", body, 6, 15)                     # m_sessionType Race (abs 35)
    struct.pack_into("<b", body, 7, TRACK_ID_MONZA)         # m_trackId Monza (abs 36)
    return build_header(PACKET_SESSION, session_time, frame) + bytes(body)


def _car_lap_distance(order: list[int], car_index: int, leader_progress: float) -> float:
    """Distance sur le tour (m) d'une voiture selon sa position dans `order`."""
    pos_idx = order.index(car_index)
    # Peloton réaliste étalé sur ~28 % du tour (légèrement plus serré en tête)
    gap_m = pos_idx * 68.0
    return (leader_progress * TRACK_LENGTH_M - gap_m) % TRACK_LENGTH_M


def build_motion(
    order: list[int],
    leader_progress: float,
    session_time: float,
    frame: int,
) -> bytes:
    """Paquet Motion (id 0, 24 × 54 octets = 1 325 octets) sur le tracé de Monza."""
    body = bytearray()
    speed_mps = TRACK_LENGTH_M / (MONZA_LAP_TIME_MS / 1000.0)
    for idx in range(MAX_CARS_MOTION):
        if idx < N_CARS:
            lap_dist = _car_lap_distance(order, idx, leader_progress)
            x, z, yaw, dir_x, dir_z = monza_pose(lap_dist)
            # Léger décalage latéral pour les voitures proches afin d'éviter la superposition
            rank = order.index(idx)
            lateral = ((rank % 2) * 2 - 1) * 4.5
            x += -dir_z * lateral
            z += dir_x * lateral
            vx = dir_x * speed_mps
            vz = dir_z * speed_mps
            fwd_x = int(max(-32767, min(32767, round(dir_x * 32767))))
            fwd_z = int(max(-32767, min(32767, round(dir_z * 32767))))
            right_x = int(max(-32767, min(32767, round(-dir_z * 32767))))
            right_z = int(max(-32767, min(32767, round(dir_x * 32767))))
            body += CAR_MOTION.pack(
                x, 0.5, z,
                vx, 0.0, vz,
                fwd_x, 0, fwd_z,
                right_x, 0, right_z,
                0, 0, 0,
                yaw, 0.0, 0.0,
            )
        else:
            body += bytes(CAR_MOTION.size)
    return build_header(PACKET_MOTION, session_time, frame) + bytes(body)


def _lap_time_ms(car_index: int, lap: int) -> int:
    # temps déterministe, léger décalage par voiture (ne sert qu'à remplir les champs)
    return MONZA_LAP_TIME_MS + car_index * 7 + (lap % 3)


def build_lap_data(
    order: list[int],
    current_lap: int,
    session_time: float,
    frame: int,
    finished: bool,
    leader_progress: float = 0.0,
) -> bytes:
    pos_of = {car: p + 1 for p, car in enumerate(order)}
    body = bytearray()
    for idx in range(N_CARS):
        rec = bytearray(LAPDATA_SIZE)
        lap_ms = _lap_time_ms(idx, current_lap)
        lap_dist = _car_lap_distance(order, idx, leader_progress)
        total_dist = TRACK_LENGTH_M * max(current_lap - 1, 0) + lap_dist
        struct.pack_into("<I", rec, 0, lap_ms)                         # m_lastLapTimeInMS
        struct.pack_into("<I", rec, 4, int(lap_ms * (leader_progress % 1.0)))  # m_currentLapTimeInMS
        struct.pack_into("<f", rec, 20, lap_dist)                      # m_lapDistance
        struct.pack_into("<f", rec, 24, total_dist)                    # m_totalDistance
        rec[LAPDATA_POSITION_OFFSET] = pos_of[idx]                     # m_carPosition
        rec[LAPDATA_CURRENT_LAP_OFFSET] = current_lap & 0xFF           # m_currentLapNum
        rec[36] = 0                                                    # m_sector
        rec[LAPDATA_GRID_POSITION_OFFSET] = grid_position(idx)         # m_gridPosition
        rec[LAPDATA_DRIVER_STATUS_OFFSET] = 1                          # m_driverStatus
        rec[LAPDATA_RESULT_STATUS_OFFSET] = RESULT_FINISHED if finished else RESULT_ACTIVE  # m_resultStatus
        body += rec
    return build_header(PACKET_LAP_DATA, session_time, frame) + bytes(body)


# --- Émission UDP ---


def run(
    host: str,
    port: int,
    total_laps: int,
    delay: float,
    step_delay: float,
    steps_per_lap: int,
    send_udp: bool,
    send_end: bool,
    quiet: bool,
) -> None:
    check_scenario()

    if total_laps < SCENARIO_LAPS:
        raise SystemExit(f"--laps doit être >= {SCENARIO_LAPS} (le scénario se joue sur 3 tours)")

    sock: socket.socket | None = None
    if send_udp:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(packet: bytes) -> None:
        if sock is not None:
            try:
                sock.sendto(packet, (host, port))
            except OSError as exc:  # UDP : on n'interrompt pas la simulation
                if not quiet:
                    print(f"[avertissement UDP] {exc}", file=sys.stderr)

    def say(msg: str) -> None:
        if not quiet:
            print(msg, flush=True)

    target = f"{host}:{port}" if send_udp else "(mode --no-udp : rien n'est envoyé)"
    say(f"=== Course F1 2026 — {TRACK_LONG_NAME} ({TRACK}) ===")
    say(f"Voitures : {N_CARS} | Tours : {total_laps} | UDP -> {target}")
    say(f"Scénario : départ {top3_text(START_ORDER)}  ->  après 3 tours {top3_text(LAP3_ORDER)}")
    say("")

    session_time = 0.0
    frame = 0

    # 1) début de session (reset côté récepteur) — AVANT participants
    send(build_event(EVENT_SESSION_STARTED, session_time=session_time, frame=frame))
    frame += 1
    # 2) infos circuit
    send(build_session(session_time, frame, total_laps=total_laps))
    frame += 1
    # 3) participants
    send(build_participants(session_time, frame))
    frame += 1

    # 4) état initial : tour 1, ordre de départ
    start_order = order_for_lap(0)
    send(build_lap_data(start_order, current_lap=1, session_time=session_time, frame=frame, finished=False, leader_progress=0.0))
    frame += 1
    send(build_motion(start_order, leader_progress=0.0, session_time=session_time, frame=frame))
    frame += 1

    say(f"Départ   : {order_text(start_order)}")
    say(f"  -> {top3_text(start_order)}")

    if delay > 0:
        time.sleep(delay)

    prev = start_order
    for lap in range(1, total_laps + 1):
        order = order_for_lap(lap)
        finished = lap == total_laps

        # événements de dépassement AVANT la mise à jour d'ordre
        for overtaking, overtaken in overtakes(prev, order):
            send(build_event(
                EVENT_OVERTAKE,
                bytes([overtaking & 0xFF, overtaken & 0xFF]),
                session_time=session_time,
                frame=frame,
            ))
            frame += 1
            say(
                f"  DÉPASSEMENT tour {lap} : "
                f"{DRIVERS[overtaking].name} dépasse {DRIVERS[overtaken].name}"
            )

        lap_session_time = session_time
        current_lap = lap if finished else lap + 1

        # Mises à jour progressives pendant le tour : la position et les
        # coordonnées (X, Z) évoluent le long du tracé de Monza.
        steps = max(1, steps_per_lap)
        for step in range(1, steps + 1):
            progress = step / steps
            if step < steps:
                lap_session_time += (MONZA_LAP_TIME_MS / 1000.0) * (1.0 / steps)
            else:
                lap_session_time = session_time + MONZA_LAP_TIME_MS / 1000.0

            if step < steps:
                snapshot = interpolated_order(prev, order, progress)
                send(build_lap_data(
                    snapshot,
                    current_lap=current_lap,
                    session_time=lap_session_time,
                    frame=frame,
                    finished=False,
                    leader_progress=progress,
                ))
                frame += 1
                send(build_motion(
                    snapshot,
                    leader_progress=progress,
                    session_time=lap_session_time,
                    frame=frame,
                ))
                frame += 1
                if step_delay > 0:
                    time.sleep(step_delay)

        send(build_lap_data(
            order,
            current_lap=current_lap,
            session_time=session_time + MONZA_LAP_TIME_MS / 1000.0,
            frame=frame,
            finished=finished,
            leader_progress=0.0,
        ))
        frame += 1
        send(build_motion(
            order,
            leader_progress=0.0,
            session_time=session_time + MONZA_LAP_TIME_MS / 1000.0,
            frame=frame,
        ))
        frame += 1
        session_time += MONZA_LAP_TIME_MS / 1000.0

        say(f"Tour {lap}   : {order_text(order)}")
        say(f"  -> {top3_text(order)}")

        prev = order
        if delay > 0 and not finished:
            time.sleep(delay)

    # 5) fin de session (optionnel : NOTE le parseur du projet remet l'état à zéro sur SEND)
    if send_end:
        send(build_event(EVENT_SESSION_ENDED, session_time=session_time, frame=frame))
        frame += 1

    say("")
    say(f"Course terminée. Résultat final : {top3_text(order_for_lap(total_laps))}")
    say(f"Paquets UDP envoyés : {frame if send_udp else 0} (format {PACKET_FORMAT})")

    if sock is not None:
        sock.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Simulateur F1 2026 léger — circuit Monza, émet de la télémétrie UDP (format 2026).",
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"hôte UDP cible (défaut {DEFAULT_HOST})")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port UDP (défaut {DEFAULT_PORT})")
    parser.add_argument("--laps", type=int, default=DEFAULT_LAPS,
                        help=f"nombre de tours (défaut {DEFAULT_LAPS} ; {MONZA_RACE_LAPS} pour un GP Monza complet ; min {SCENARIO_LAPS})")
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY, help=f"secondes entre deux tours (défaut {DEFAULT_DELAY})")
    parser.add_argument("--step-delay", type=float, default=DEFAULT_STEP_DELAY,
                        help=f"secondes entre deux mises à jour pendant un tour (défaut {DEFAULT_STEP_DELAY}; 0 = ancien comportement)")
    parser.add_argument("--steps-per-lap", type=int, default=DEFAULT_STEPS_PER_LAP,
                        help=f"sous-étapes de position par tour (défaut {DEFAULT_STEPS_PER_LAP})")
    parser.add_argument("--fast", action="store_true", help="aucune pause, tout instantané (équivaut à --delay 0 --step-delay 0)")
    parser.add_argument("--no-udp", action="store_true", help="ne rien envoyer en UDP, affichage seulement")
    parser.add_argument("--send-end", action="store_true",
                        help="émettre l'événement SEND en fin (le parseur du projet remet alors son état à zéro)")
    parser.add_argument("--quiet", action="store_true", help="n'afficher rien")
    parser.add_argument("--check", action="store_true", help="vérifier le scénario et quitter sans rien émettre")
    args = parser.parse_args(argv)

    check_scenario()
    if args.check:
        if not args.quiet:
            print("Scénario OK :", flush=True)
            print(f"  Départ    : {top3_text(order_for_lap(0))}")
            print(f"  Après 3 tours : {top3_text(order_for_lap(SCENARIO_LAPS))}")
            print(f"  Circuit   : {TRACK_LONG_NAME} ({TRACK})")
            print(f"  Voitures  : {N_CARS} | format UDP {PACKET_FORMAT} | port {args.port}")
        return 0

    if args.fast:
        delay = 0.0
        step_delay = 0.0
    else:
        delay = max(0.0, args.delay)
        step_delay = max(0.0, args.step_delay)
    run(
        host=args.host,
        port=args.port,
        total_laps=args.laps,
        delay=delay,
        step_delay=step_delay,
        steps_per_lap=max(1, args.steps_per_lap),
        send_udp=not args.no_udp,
        send_end=args.send_end,
        quiet=args.quiet,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
