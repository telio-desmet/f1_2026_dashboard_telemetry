from __future__ import annotations

import socket
import struct
from dataclasses import dataclass

PORT = 20777
PACKET_FORMAT = 2026  # UDP Format dans F1 2026 / F1 25 + 2026 Season Pack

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

# ParticipantData, packetFormat=2026
PARTICIPANT_SIZE = 60
PARTICIPANT_RACE_NUMBER_OFFSET = 8
PARTICIPANT_NAME_OFFSET = 10
PARTICIPANT_NAME_LEN = 32

# LapData, F1 2026
LAPDATA_SIZE = 57
LAPDATA_POSITION_OFFSET = 32  # m_carPosition
LAPDATA_RESULT_STATUS_OFFSET = 45  # m_resultStatus

# m_resultStatus, F1 2026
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

# TimeTrialDataSet, F1 2026
TT_DATASET = struct.Struct("<BHIIIIBBBBBB")  # 25 octets
PACKET_TIME_TRIAL_SIZE = HEADER.size + 3 * TT_DATASET.size  # 104


@dataclass
class Driver:
    name: str
    number: int


drivers: dict[int, Driver] = {}
positions: dict[int, int] = {}  # carIndex -> m_carPosition, voitures encore en course
not_running: dict[int, int] = {}  # carIndex -> m_resultStatus, DNF / abandon / déclassé...
last_order: list[int] = []
last_stopped: list[int] = []
last_tt: tuple[str, str, str] | None = None


def reset_session() -> None:
    global last_tt

    drivers.clear()
    positions.clear()
    not_running.clear()
    last_order.clear()
    last_stopped.clear()
    last_tt = None


def decode_name(raw: bytes) -> str:
    name = raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace").strip()
    return name or "?"


def driver_label(car_index: int) -> str:
    driver = drivers.get(car_index)
    if driver is None:
        return f"Pilote {car_index + 1} #?"
    return f"{driver.name} #{driver.number}"


def position_text(position: int | None) -> str:
    return f"P{position}" if position else "P?"


def result_status_name(status: int) -> str:
    return RESULT_STATUS_NAMES.get(status, f"STATUT {status}")


def print_positions(order: list[int], stopped: list[int]) -> None:
    print("POSITIONS", flush=True)
    for car_index in order:
        print(f"{position_text(positions[car_index])} {driver_label(car_index)}", flush=True)

    if stopped:
        print("HORS COURSE", flush=True)
        for car_index in stopped:
            status = not_running[car_index]
            print(f"{result_status_name(status)} {driver_label(car_index)}", flush=True)


def refresh_order() -> None:
    global last_order, last_stopped

    order = sorted(positions, key=positions.__getitem__)
    stopped = sorted(not_running, key=lambda idx: (not_running[idx], idx))

    if order != last_order or stopped != last_stopped:
        last_order = order.copy()
        last_stopped = stopped.copy()
        print_positions(order, stopped)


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

    drivers.clear()
    drivers.update(new_drivers)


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

    positions.clear()
    positions.update(new_positions)
    not_running.clear()
    not_running.update(new_not_running)
    refresh_order()


def handle_overtake(data: bytes) -> None:
    if len(data) < EVENT_DETAILS_OFFSET + 2:
        return

    overtaking_idx = data[EVENT_DETAILS_OFFSET]
    being_overtaken_idx = data[EVENT_DETAILS_OFFSET + 1]

    if overtaking_idx in not_running or being_overtaken_idx in not_running:
        return

    overtaking_before = positions.get(overtaking_idx)
    overtaken_before = positions.get(being_overtaken_idx)
    overtaking_after = overtaking_before - 1 if overtaking_before is not None else None
    overtaken_after = overtaken_before + 1 if overtaken_before is not None else None

    print(
        "DÉPASSEMENT "
        f"{driver_label(overtaking_idx)} "
        f"{position_text(overtaking_before)} -> {position_text(overtaking_after)} "
        f"dépasse {driver_label(being_overtaken_idx)} "
        f"{position_text(overtaken_before)} -> {position_text(overtaken_after)}",
        flush=True,
    )


def handle_retirement(data: bytes) -> None:
    if len(data) < EVENT_DETAILS_OFFSET + 2:
        return

    car_index = data[EVENT_DETAILS_OFFSET]
    reason = data[EVENT_DETAILS_OFFSET + 1]
    if reason == RETIREMENT_REASON_FINISHED:
        return

    not_running[car_index] = RESULT_RETIRED
    positions.pop(car_index, None)
    refresh_order()


def handle_event(data: bytes) -> None:
    if len(data) < EVENT_DETAILS_OFFSET:
        return

    event_code = data[EVENT_CODE_OFFSET:EVENT_CODE_OFFSET + 4]
    if event_code in (EVENT_SESSION_STARTED, EVENT_SESSION_ENDED):
        reset_session()
    elif event_code == EVENT_RETIREMENT:
        handle_retirement(data)
    elif event_code == EVENT_OVERTAKE:
        handle_overtake(data)


def format_ms(ms: int) -> str:
    if ms <= 0 or ms == 0xFFFFFFFF:
        return "-"
    minutes, remainder = divmod(ms, 60_000)
    seconds = remainder / 1000
    return f"{minutes}:{seconds:06.3f}"


def time_trial_line(label: str, car_index: int, lap_ms: int, valid: int) -> str:
    if not valid or car_index == 0xFF or lap_ms <= 0 or lap_ms == 0xFFFFFFFF:
        return f"TT {label} -"
    return f"TT {label} {driver_label(car_index)} {format_ms(lap_ms)}"


def parse_time_trial(data: bytes) -> None:
    global last_tt

    if len(data) < PACKET_TIME_TRIAL_SIZE:
        return

    labels = ("SESSION", "PERSO", "RIVAL")
    lines: list[str] = []

    for index, label in enumerate(labels):
        offset = HEADER.size + index * TT_DATASET.size
        car_index, _team_id, lap_ms, _s1, _s2, _s3, _tc, _gearbox, _abs, _equal, _custom, valid = TT_DATASET.unpack_from(
            data,
            offset,
        )
        lines.append(time_trial_line(label, car_index, lap_ms, valid))

    snapshot = (lines[0], lines[1], lines[2])
    if snapshot != last_tt:
        last_tt = snapshot
        for line in snapshot:
            print(line, flush=True)


def handle_packet(data: bytes) -> None:
    if len(data) < HEADER.size:
        return

    header = HEADER.unpack_from(data)
    packet_format = header[0]
    packet_id = header[5]
    if packet_format != PACKET_FORMAT:
        return

    if packet_id == PACKET_PARTICIPANTS:
        parse_participants(data)
    elif packet_id == PACKET_LAP_DATA:
        parse_lap_data(data)
    elif packet_id == PACKET_EVENT:
        handle_event(data)
    elif packet_id == PACKET_TIME_TRIAL:
        parse_time_trial(data)


def main() -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", PORT))

    try:
        while True:
            data, _addr = sock.recvfrom(65535)
            handle_packet(data)
    except KeyboardInterrupt:
        pass
    finally:
        sock.close()


if __name__ == "__main__":
    main()
