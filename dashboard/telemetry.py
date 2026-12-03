from __future__ import annotations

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

PARTICIPANT_SIZE = 60
PARTICIPANT_RACE_NUMBER_OFFSET = 8
PARTICIPANT_NAME_OFFSET = 10
PARTICIPANT_NAME_LEN = 32

LAPDATA_SIZE = 57
LAPDATA_POSITION_OFFSET = 32  # m_carPosition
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


class TelemetryState:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.drivers: dict[int, Driver] = {}
        self.positions: dict[int, int] = {}
        self.not_running: dict[int, int] = {}
        self.overtakes: deque[dict[str, Any]] = deque(maxlen=100)
        self.time_trial: list[dict[str, Any]] = []
        self.listening = False
        self.error: str | None = None
        self.packet_format: int | None = None
        self.packets_received = 0
        self.last_packet_at: float | None = None
        self.overtake_id = 0

    def reset_session(self) -> None:
        with self.lock:
            self.drivers.clear()
            self.positions.clear()
            self.not_running.clear()
            self.overtakes.clear()
            self.time_trial = []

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
                }
                for car_index in order
            ]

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
    expected_format = int(getattr(settings, "TELEMETRY_PACKET_FORMAT", PACKET_FORMAT_DEFAULT))
    if packet_format != expected_format:
        return

    STATE.note_packet(packet_format)

    if packet_id == PACKET_PARTICIPANTS:
        parse_participants(data)
    elif packet_id == PACKET_LAP_DATA:
        parse_lap_data(data)
    elif packet_id == PACKET_EVENT:
        handle_event(data)
    elif packet_id == PACKET_TIME_TRIAL:
        parse_time_trial(data)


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

    for car_index in range(min(MAX_CARS, available)):
        lap_base = base + car_index * LAPDATA_SIZE
        car_position = data[lap_base + LAPDATA_POSITION_OFFSET]
        result_status = data[lap_base + LAPDATA_RESULT_STATUS_OFFSET]

        if result_status in NOT_RUNNING_STATUSES:
            new_not_running[car_index] = result_status
        elif result_status in (RESULT_ACTIVE, RESULT_FINISHED) and car_position > 0:
            new_positions[car_index] = car_position

    with STATE.lock:
        STATE.positions.clear()
        STATE.positions.update(new_positions)
        STATE.not_running.clear()
        STATE.not_running.update(new_not_running)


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
