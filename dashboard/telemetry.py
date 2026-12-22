from __future__ import annotations

import math
import socket
import struct
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any

from django.conf import settings

PACKET_FORMAT_DEFAULT = 2026

HEADER = struct.Struct("<HBBBBBQfIIBB")  # 29 octets

PACKET_MOTION = 0
PACKET_SESSION = 1
PACKET_LAP_DATA = 2
PACKET_EVENT = 3
PACKET_PARTICIPANTS = 4
PACKET_TIME_TRIAL = 14

EVENT_CODE_OFFSET = HEADER.size  # 29
EVENT_DETAILS_OFFSET = EVENT_CODE_OFFSET + 4  # 33
EVENT_SESSION_STARTED = b"SSTA"
EVENT_SESSION_ENDED = b"SEND"
EVENT_RETIREMENT = b"RTMT"
EVENT_OVERTAKE = b"OVTK"

RETIREMENT_REASON_FINISHED = 2

MAX_CARS = 24

# CarMotionData, F1 2026 (G-forces quantifiées en int16 -> 54 octets/voiture)
CAR_MOTION = struct.Struct("<ffffffhhhhhhhhhfff")  # 54 octets
MOTION_WORLD_POS_OFFSET = 0  # x, y, z float32

# PacketSessionData, offsets absolus depuis le début du paquet UDP
SESSION_TOTAL_LAPS_OFFSET = HEADER.size + 3  # 32 (uint8)
SESSION_TRACK_LENGTH_OFFSET = HEADER.size + 4  # 33 (uint16)
SESSION_TYPE_OFFSET = HEADER.size + 6  # 35 (uint8)
SESSION_TRACK_ID_OFFSET = HEADER.size + 7  # 36 (int8)
PACKET_SESSION_MIN_SIZE = SESSION_TRACK_ID_OFFSET + 1  # 37

TRACK_POINTS_MIN_STEP_M = 12.0
TRACK_POINTS_MAX = 600
TRACK_START_NEAR_M = 450.0
TRACK_WRAP_DROP_M = 1000.0
TRACK_LOOP_CLOSE_M = 40.0
TRACK_MIN_POINTS = 40
TRACK_MIN_LENGTH_FALLBACK_M = 1500.0

TRACK_NAMES: dict[int, tuple[str, str]] = {
    0: ("MELBOURNE", "Albert Park Circuit"),
    1: ("PAUL RICARD", "Circuit Paul Ricard"),
    2: ("SHANGHAI", "Shanghai International Circuit"),
    3: ("BAHRAIN", "Bahrain International Circuit"),
    4: ("CATALUNYA", "Circuit de Barcelona-Catalunya"),
    5: ("MONACO", "Circuit de Monaco"),
    6: ("MONTREAL", "Circuit Gilles-Villeneuve"),
    7: ("SILVERSTONE", "Silverstone Circuit"),
    8: ("HOCKENHEIM", "Hockenheimring"),
    9: ("HUNGARORING", "Hungaroring"),
    10: ("SPA", "Circuit de Spa-Francorchamps"),
    11: ("MONZA", "Autodromo Nazionale Monza"),
    12: ("SINGAPORE", "Marina Bay Street Circuit"),
    13: ("SUZUKA", "Suzuka Circuit"),
    14: ("ABU DHABI", "Yas Marina Circuit"),
    15: ("TEXAS", "Circuit of The Americas"),
    16: ("BRAZIL", "Autódromo José Carlos Pace"),
    17: ("AUSTRIA", "Red Bull Ring"),
    18: ("SOCHI", "Sochi Autodrom"),
    19: ("MEXICO", "Autódromo Hermanos Rodríguez"),
    20: ("BAKU", "Baku City Circuit"),
    25: ("HANOI", "Hanoi Street Circuit"),
    26: ("ZANDVOORT", "Circuit Zandvoort"),
    27: ("IMOLA", "Autodromo Enzo e Dino Ferrari"),
    28: ("PORTIMÃO", "Autódromo Internacional do Algarve"),
    29: ("JEDDAH", "Jeddah Corniche Circuit"),
    30: ("MIAMI", "Miami International Autodrome"),
    31: ("LAS VEGAS", "Las Vegas Strip Circuit"),
    32: ("LOSAIL", "Losail International Circuit"),
    39: ("MADRID", "IFEMA Madrid Circuit"),
}

PARTICIPANT_SIZE = 60
PARTICIPANT_RACE_NUMBER_OFFSET = 8
PARTICIPANT_NAME_OFFSET = 10
PARTICIPANT_NAME_LEN = 32

LAPDATA_SIZE = 57
LAPDATA_DISTANCE_OFFSET = 20  # m_lapDistance (float32)
LAPDATA_POSITION_OFFSET = 32  # m_carPosition
LAPDATA_CURRENT_LAP_OFFSET = 33  # m_currentLapNum
LAPDATA_RESULT_STATUS_OFFSET = 45  # m_resultStatus

RESULT_ACTIVE = 2
RESULT_FINISHED = 3
RESULT_DID_NOT_FINISH = 4
RESULT_DISQUALIFIED = 5
RESULT_NOT_CLASSIFIED = 6
RESULT_RETIRED = 7

NOT_RUNNING_STATUSES = {
    RESULT_DID_NOT_FINISH,
    RESULT_DISQUALIFIED,
    RESULT_NOT_CLASSIFIED,
    RESULT_RETIRED,
}

RESULT_STATUS_NAMES = {
    RESULT_DID_NOT_FINISH: "DNF",
    RESULT_DISQUALIFIED: "DÉCLASSÉ",
    RESULT_NOT_CLASSIFIED: "NON CLASSÉ",
    RESULT_RETIRED: "ABANDON",
}

TT_DATASET = struct.Struct("<BHIIIIBBBBBB")  # 25 octets
PACKET_TIME_TRIAL_SIZE = HEADER.size + 3 * TT_DATASET.size  # 104


@dataclass
class Driver:
    name: str
    number: int


@dataclass
class CarMotion:
    x: float
    y: float
    z: float
    vx: float
    vz: float
    yaw: float


class TelemetryState:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.drivers: dict[int, Driver] = {}
        self.positions: dict[int, int] = {}
        self.not_running: dict[int, int] = {}
        self.overtakes: deque[dict[str, Any]] = deque(maxlen=100)
        self.time_trial: list[dict[str, Any]] = []
        self.motion: dict[int, CarMotion] = {}
        self.lap_distances: dict[int, float] = {}
        self.current_laps: dict[int, int] = {}
        self.player_car_index: int | None = None
        self.track_id: int | None = None
        self.track_length: int | None = None
        self.total_laps: int | None = None
        self.track_points: list[tuple[float, float]] = []
        self.track_complete = False
        self._track_ref_car: int | None = None
        self._track_started_near_line = False
        self._track_last_lap_dist: float | None = None
        self._track_travelled = 0.0
        self.listening = False
        self.error: str | None = None
        self.packet_format: int | None = None
        self.packets_received = 0
        self.last_packet_at: float | None = None
        self.overtake_id = 0

    def _reset_track_trace_unlocked(self) -> None:
        self.track_points.clear()
        self.track_complete = False
        self._track_ref_car = None
        self._track_started_near_line = False
        self._track_last_lap_dist = None
        self._track_travelled = 0.0

    def reset_session(self) -> None:
        with self.lock:
            self.drivers.clear()
            self.positions.clear()
            self.not_running.clear()
            self.overtakes.clear()
            self.time_trial = []
            self.motion.clear()
            self.lap_distances.clear()
            self.current_laps.clear()
            self.player_car_index = None
            self.track_id = None
            self.track_length = None
            self.total_laps = None
            self._reset_track_trace_unlocked()

    def _pick_track_ref_car_unlocked(self) -> int | None:
        if self.player_car_index is not None and self.player_car_index in self.motion:
            return self.player_car_index
        if self._track_ref_car is not None and self._track_ref_car in self.motion:
            if self._track_ref_car not in self.not_running:
                return self._track_ref_car
        if self.positions:
            leader = min(self.positions, key=self.positions.__getitem__)
            if leader in self.motion:
                return leader
        if self.motion:
            return min(self.motion)
        return None

    def record_track_sample_unlocked(self) -> None:
        if self.track_complete:
            return

        ref_car = self._pick_track_ref_car_unlocked()
        if ref_car is None:
            return

        if ref_car != self._track_ref_car:
            if self._track_ref_car is not None and len(self.track_points) < TRACK_MIN_POINTS:
                self._reset_track_trace_unlocked()
            elif self._track_ref_car is not None:
                return
            self._track_ref_car = ref_car

        car = self.motion.get(ref_car)
        if car is None:
            return

        lap_dist = self.lap_distances.get(ref_car)
        if lap_dist is not None and (not math.isfinite(lap_dist) or lap_dist < 0):
            lap_dist = None

        # Détection du passage sur la ligne de départ/arrivée
        if (
            lap_dist is not None
            and self._track_last_lap_dist is not None
            and lap_dist < self._track_last_lap_dist - TRACK_WRAP_DROP_M
            and len(self.track_points) >= TRACK_MIN_POINTS
        ):
            if self._track_started_near_line:
                self.track_complete = True
                self._track_last_lap_dist = lap_dist
                return
            # On repart proprement depuis la ligne de départ/arrivée
            self.track_points.clear()
            self._track_travelled = 0.0
            self._track_started_near_line = True

        point = (round(car.x, 1), round(car.z, 1))
        if not self.track_points:
            self.track_points.append(point)
            self._track_started_near_line = lap_dist is not None and lap_dist <= TRACK_START_NEAR_M
            self._track_last_lap_dist = lap_dist
            return

        last_x, last_z = self.track_points[-1]
        step = math.hypot(point[0] - last_x, point[1] - last_z)
        if step < TRACK_POINTS_MIN_STEP_M:
            if lap_dist is not None:
                self._track_last_lap_dist = lap_dist
            return

        # Repli si m_lapDistance n'est pas renseigné : boucle fermée géométriquement
        if self._track_travelled >= TRACK_MIN_LENGTH_FALLBACK_M and len(self.track_points) >= TRACK_MIN_POINTS:
            start_x, start_z = self.track_points[0]
            if math.hypot(point[0] - start_x, point[1] - start_z) <= TRACK_LOOP_CLOSE_M:
                self.track_complete = True
                self._track_last_lap_dist = lap_dist
                return

        if len(self.track_points) < TRACK_POINTS_MAX:
            self.track_points.append(point)
            self._track_travelled += step
        self._track_last_lap_dist = lap_dist

    def note_packet(self, packet_format: int) -> None:
        with self.lock:
            self.packets_received += 1
            self.last_packet_at = time.time()
            self.packet_format = packet_format

    def set_listening(self, listening: bool, error: str | None = None) -> None:
        with self.lock:
            self.listening = listening
            self.error = error

    def driver_label(self, car_index: int) -> str:
        driver = self.drivers.get(car_index)
        if driver is None:
            return f"Pilote {car_index + 1} #?"
        return f"{driver.name} #{driver.number}"

    def result_status_name(self, status: int) -> str:
        return RESULT_STATUS_NAMES.get(status, f"STATUT {status}")

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            order = sorted(self.positions, key=self.positions.__getitem__)
            stopped = sorted(self.not_running, key=lambda idx: (self.not_running[idx], idx))

            positions = [
                {
                    "car_index": car_index,
                    "position": self.positions[car_index],
                    "name": self.drivers.get(car_index, Driver("?", 0)).name,
                    "number": self.drivers.get(car_index, Driver("?", 0)).number,
                    "label": self.driver_label(car_index),
                    "lap": self.current_laps.get(car_index),
                    "lap_distance": round(self.lap_distances[car_index], 1)
                    if car_index in self.lap_distances
                    else None,
                }
                for car_index in order
            ]

            cars_motion = [
                {
                    "car_index": car_index,
                    "position": self.positions.get(car_index),
                    "name": self.drivers.get(car_index, Driver("?", 0)).name,
                    "number": self.drivers.get(car_index, Driver("?", 0)).number,
                    "label": self.driver_label(car_index),
                    "x": round(m.x, 1),
                    "z": round(m.z, 1),
                    "vx": round(m.vx, 1),
                    "vz": round(m.vz, 1),
                    "yaw": round(m.yaw, 3),
                    "is_player": car_index == self.player_car_index,
                    "out": car_index in self.not_running,
                    "lap_distance": round(self.lap_distances[car_index], 1)
                    if car_index in self.lap_distances
                    else None,
                }
                for car_index, m in sorted(self.motion.items())
            ]

            track_info = TRACK_NAMES.get(self.track_id) if self.track_id is not None else None
            track_name = track_info[0] if track_info else (f"TRACK {self.track_id}" if self.track_id is not None else None)
            track_long_name = track_info[1] if track_info else None

            hors_course = [
                {
                    "car_index": car_index,
                    "status": self.not_running[car_index],
                    "status_name": self.result_status_name(self.not_running[car_index]),
                    "name": self.drivers.get(car_index, Driver("?", 0)).name,
                    "number": self.drivers.get(car_index, Driver("?", 0)).number,
                    "label": self.driver_label(car_index),
                }
                for car_index in stopped
            ]

            drivers = [
                {
                    "car_index": car_index,
                    "name": driver.name,
                    "number": driver.number,
                    "label": self.driver_label(car_index),
                }
                for car_index, driver in sorted(self.drivers.items())
            ]

            return {
                "positions": positions,
                "hors_course": hors_course,
                "overtakes": list(self.overtakes),
                "time_trial": list(self.time_trial),
                "drivers": drivers,
                "motion": cars_motion,
                "track_id": self.track_id,
                "track": track_name,
                "track_long_name": track_long_name,
                "track_length": self.track_length,
                "total_laps": self.total_laps,
                "track_points": list(self.track_points),
                "track_complete": self.track_complete,
                "player_car_index": self.player_car_index,
                "listening": self.listening,
                "error": self.error,
                "packet_format": self.packet_format,
                "packets_received": self.packets_received,
                "last_packet_at": self.last_packet_at,
                "max_cars": MAX_CARS,
            }


STATE = TelemetryState()

_listener_lock = threading.Lock()
_listener_thread: threading.Thread | None = None
_stop_event = threading.Event()


def start_listener() -> None:
    global _listener_thread

    host = getattr(settings, "TELEMETRY_HOST", "0.0.0.0")
    port = int(getattr(settings, "TELEMETRY_PORT", 20777))

    with _listener_lock:
        if _listener_thread and _listener_thread.is_alive():
            return

        _stop_event.clear()
        _listener_thread = threading.Thread(
            target=_listen,
            args=(host, port),
            daemon=True,
            name="f1-udp-listener",
        )
        _listener_thread.start()


def stop_listener() -> None:
    _stop_event.set()
    STATE.set_listening(False)


def _listen(host: str, port: int) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.settimeout(0.5)

    try:
        sock.bind((host, port))
    except OSError as exc:
        STATE.set_listening(False, str(exc))
        sock.close()
        return

    STATE.set_listening(True)

    try:
        while not _stop_event.is_set():
            try:
                data, _addr = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError as exc:
                STATE.set_listening(False, str(exc))
                break

            handle_packet(data)
    finally:
        sock.close()
        STATE.set_listening(False)


def decode_name(raw: bytes) -> str:
    name = raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace").strip()
    return name or "?"


def position_text(position: int | None) -> str:
    return f"P{position}" if position else "P?"


def handle_packet(data: bytes) -> None:
    if len(data) < HEADER.size:
        return

    header = HEADER.unpack_from(data)
    packet_format = header[0]
    packet_id = header[5]
    player_car_index = header[10]
    expected_format = int(getattr(settings, "TELEMETRY_PACKET_FORMAT", PACKET_FORMAT_DEFAULT))
    if packet_format != expected_format:
        return

    STATE.note_packet(packet_format)
    if player_car_index < MAX_CARS:
        with STATE.lock:
            STATE.player_car_index = player_car_index

    if packet_id == PACKET_MOTION:
        parse_motion(data)
    elif packet_id == PACKET_SESSION:
        parse_session(data)
    elif packet_id == PACKET_PARTICIPANTS:
        parse_participants(data)
    elif packet_id == PACKET_LAP_DATA:
        parse_lap_data(data)
    elif packet_id == PACKET_EVENT:
        handle_event(data)
    elif packet_id == PACKET_TIME_TRIAL:
        parse_time_trial(data)


def parse_motion(data: bytes) -> None:
    base = HEADER.size
    available = (len(data) - base) // CAR_MOTION.size
    new_motion: dict[int, CarMotion] = {}

    for car_index in range(min(MAX_CARS, available)):
        offset = base + car_index * CAR_MOTION.size
        fields = CAR_MOTION.unpack_from(data, offset)
        x, y, z = fields[0], fields[1], fields[2]
        vx, vz = fields[3], fields[5]
        yaw = fields[15]

        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
            continue
        if x == 0.0 and y == 0.0 and z == 0.0:
            continue

        new_motion[car_index] = CarMotion(
            x=x,
            y=y,
            z=z,
            vx=vx if math.isfinite(vx) else 0.0,
            vz=vz if math.isfinite(vz) else 0.0,
            yaw=yaw if math.isfinite(yaw) else 0.0,
        )

    if not new_motion:
        return

    with STATE.lock:
        STATE.motion.clear()
        STATE.motion.update(new_motion)
        STATE.record_track_sample_unlocked()


def parse_session(data: bytes) -> None:
    if len(data) < PACKET_SESSION_MIN_SIZE:
        return

    total_laps = data[SESSION_TOTAL_LAPS_OFFSET]
    track_length = struct.unpack_from("<H", data, SESSION_TRACK_LENGTH_OFFSET)[0]
    track_id = struct.unpack_from("<b", data, SESSION_TRACK_ID_OFFSET)[0]

    with STATE.lock:
        if track_id >= 0 and STATE.track_id is not None and track_id != STATE.track_id:
            STATE._reset_track_trace_unlocked()
        if track_id >= 0:
            STATE.track_id = track_id
        if track_length > 0:
            STATE.track_length = track_length
        if total_laps > 0:
            STATE.total_laps = total_laps


def parse_participants(data: bytes) -> None:
    if len(data) <= HEADER.size:
        return

    num_active_cars = data[HEADER.size]
    base = HEADER.size + 1
    available = (len(data) - base) // PARTICIPANT_SIZE
    new_drivers: dict[int, Driver] = {}

    for car_index in range(min(num_active_cars, MAX_CARS, available)):
        participant_base = base + car_index * PARTICIPANT_SIZE
        name_raw = data[
            participant_base + PARTICIPANT_NAME_OFFSET:
            participant_base + PARTICIPANT_NAME_OFFSET + PARTICIPANT_NAME_LEN
        ]
        number = data[participant_base + PARTICIPANT_RACE_NUMBER_OFFSET]
        new_drivers[car_index] = Driver(name=decode_name(name_raw), number=number)

    with STATE.lock:
        STATE.drivers.clear()
        STATE.drivers.update(new_drivers)


def parse_lap_data(data: bytes) -> None:
    base = HEADER.size
    available = (len(data) - base) // LAPDATA_SIZE
    new_positions: dict[int, int] = {}
    new_not_running: dict[int, int] = {}
    new_lap_distances: dict[int, float] = {}
    new_current_laps: dict[int, int] = {}

    for car_index in range(min(MAX_CARS, available)):
        lap_base = base + car_index * LAPDATA_SIZE
        lap_distance = struct.unpack_from("<f", data, lap_base + LAPDATA_DISTANCE_OFFSET)[0]
        car_position = data[lap_base + LAPDATA_POSITION_OFFSET]
        current_lap = data[lap_base + LAPDATA_CURRENT_LAP_OFFSET]
        result_status = data[lap_base + LAPDATA_RESULT_STATUS_OFFSET]

        if math.isfinite(lap_distance):
            new_lap_distances[car_index] = lap_distance
        if current_lap > 0:
            new_current_laps[car_index] = current_lap

        if result_status in NOT_RUNNING_STATUSES:
            new_not_running[car_index] = result_status
        elif result_status in (RESULT_ACTIVE, RESULT_FINISHED) and car_position > 0:
            new_positions[car_index] = car_position

    with STATE.lock:
        STATE.positions.clear()
        STATE.positions.update(new_positions)
        STATE.not_running.clear()
        STATE.not_running.update(new_not_running)
        STATE.lap_distances.clear()
        STATE.lap_distances.update(new_lap_distances)
        STATE.current_laps.clear()
        STATE.current_laps.update(new_current_laps)


def handle_event(data: bytes) -> None:
    if len(data) < EVENT_DETAILS_OFFSET:
        return

    event_code = data[EVENT_CODE_OFFSET:EVENT_CODE_OFFSET + 4]
    if event_code in (EVENT_SESSION_STARTED, EVENT_SESSION_ENDED):
        STATE.reset_session()
    elif event_code == EVENT_RETIREMENT:
        handle_retirement(data)
    elif event_code == EVENT_OVERTAKE:
        handle_overtake(data)


def handle_retirement(data: bytes) -> None:
    if len(data) < EVENT_DETAILS_OFFSET + 2:
        return

    car_index = data[EVENT_DETAILS_OFFSET]
    reason = data[EVENT_DETAILS_OFFSET + 1]
    if reason == RETIREMENT_REASON_FINISHED:
        return

    with STATE.lock:
        STATE.not_running[car_index] = RESULT_RETIRED
        STATE.positions.pop(car_index, None)


def handle_overtake(data: bytes) -> None:
    if len(data) < EVENT_DETAILS_OFFSET + 2:
        return

    overtaking_idx = data[EVENT_DETAILS_OFFSET]
    being_overtaken_idx = data[EVENT_DETAILS_OFFSET + 1]

    with STATE.lock:
        if overtaking_idx in STATE.not_running or being_overtaken_idx in STATE.not_running:
            return

        overtaking_before = STATE.positions.get(overtaking_idx)
        overtaken_before = STATE.positions.get(being_overtaken_idx)
        overtaking_after = overtaking_before - 1 if overtaking_before is not None else None
        overtaken_after = overtaken_before + 1 if overtaken_before is not None else None

        overtaking_name = STATE.drivers.get(overtaking_idx, Driver("Pilote ?", 0))
        overtaken_name = STATE.drivers.get(being_overtaken_idx, Driver("Pilote ?", 0))
        overtaking_number = overtaking_name.number
        overtaken_number = overtaken_name.number
        overtaking_label = STATE.driver_label(overtaking_idx)
        overtaken_label = STATE.driver_label(being_overtaken_idx)

        STATE.overtake_id += 1
        message = (
            f"DÉPASSEMENT {overtaking_label} "
            f"{position_text(overtaking_before)} -> {position_text(overtaking_after)} "
            f"dépasse {overtaken_label} "
            f"{position_text(overtaken_before)} -> {position_text(overtaken_after)}"
        )

        STATE.overtakes.appendleft(
            {
                "id": STATE.overtake_id,
                "overtaking_idx": overtaking_idx,
                "overtaking_name": overtaking_name.name,
                "overtaking_number": overtaking_number,
                "overtaking_label": overtaking_label,
                "overtaking_before": overtaking_before,
                "overtaking_after": overtaking_after,
                "overtaking_before_text": position_text(overtaking_before),
                "overtaking_after_text": position_text(overtaking_after),
                "overtaken_idx": being_overtaken_idx,
                "overtaken_name": overtaken_name.name,
                "overtaken_number": overtaken_number,
                "overtaken_label": overtaken_label,
                "overtaken_before": overtaken_before,
                "overtaken_after": overtaken_after,
                "overtaken_before_text": position_text(overtaken_before),
                "overtaken_after_text": position_text(overtaken_after),
                "message": message,
                "time": time.time(),
            }
        )


def format_ms(ms: int) -> str:
    if ms <= 0 or ms == 0xFFFFFFFF:
        return "-"
    minutes, remainder = divmod(ms, 60_000)
    seconds = remainder / 1000
    return f"{minutes}:{seconds:06.3f}"


def time_trial_line(label: str, car_index: int, lap_ms: int, valid: int) -> dict[str, Any]:
    driver = None
    with STATE.lock:
        driver = STATE.drivers.get(car_index)

    is_valid = bool(valid and car_index != 0xFF and lap_ms > 0 and lap_ms != 0xFFFFFFFF)
    name = driver.name if driver else ("?" if is_valid else "")
    number = driver.number if driver else None
    label_text = f"{name} #{number}" if driver else "-"

    return {
        "label": label,
        "car_index": car_index,
        "valid": is_valid,
        "name": name,
        "number": number,
        "driver_label": label_text,
        "lap_ms": lap_ms if is_valid else None,
        "time": format_ms(lap_ms) if is_valid else "-",
        "message": f"TT {label} {label_text} {format_ms(lap_ms)}" if is_valid else f"TT {label} -",
    }


def parse_time_trial(data: bytes) -> None:
    if len(data) < PACKET_TIME_TRIAL_SIZE:
        return

    labels = ("SESSION", "PERSO", "RIVAL")
    lines: list[dict[str, Any]] = []

    for index, label in enumerate(labels):
        offset = HEADER.size + index * TT_DATASET.size
        car_index, _team_id, lap_ms, _s1, _s2, _s3, _tc, _gearbox, _abs, _equal, _custom, valid = TT_DATASET.unpack_from(
            data,
            offset,
        )
        lines.append(time_trial_line(label, car_index, lap_ms, valid))

    with STATE.lock:
        STATE.time_trial = lines
