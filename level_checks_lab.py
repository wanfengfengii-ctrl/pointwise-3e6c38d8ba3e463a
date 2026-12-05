from contextlib import ExitStack, contextmanager
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from tests.support import Client, route


def ports():
    with ExitStack() as stack:
        listeners = [stack.enter_context(socket.socket()) for _ in range(3)]
        for listener in listeners:
            listener.bind(("127.0.0.1", 0))
        return dict(zip(("desk", "A", "B"), (s.getsockname()[1] for s in listeners)))


class Lab:
    def __init__(self, root, feature):
        self.root = Path(root)
        self.feature = feature
        self.ports = ports()

    @contextmanager
    def node(self, name):
        port = self.ports[name]
        command = [sys.executable, "-B", "-m", "monitor.http_service",
                   "--db", str(self.root / (name + ".sqlite3")), "--port", str(port)]
        if self.feature and name != "desk":
            peer = "B" if name == "A" else "A"
            command += ["--level-seat", name, "--level-peer", f"http://127.0.0.1:{self.ports[peer]}"]
        env = dict(os.environ, LEVEL_CHECK_KEY="pointwise-rehearsal-fixture-only-423")
        with subprocess.Popen(command, env=env, stdout=subprocess.DEVNULL) as process:
            client = Client(port)
            try:
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline and process.poll() is None:
                    try:
                        if client.get("/routes")[0] == 200:
                            break
                    except (OSError, HTTPException):
                        pass
                    time.sleep(0.04)
                else:
                    raise RuntimeError(f"{name} failed to start (exit={process.poll()})")
                yield client
            finally:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def expect(result, status):
    actual, body = result
    if actual != status:
        raise AssertionError((status, actual, body))
    return body


def seed(client, *frame_ids):
    revision = expect(client.post("/route_save", route("foldback", "outer")), 201)["revision_id"]
    take = expect(client.post("/open_take", {"revision_id": revision}), 201)["take_id"]
    frames = {}
    for frame_id in frame_ids:
        point = {"take_id": take, "frame_id": frame_id}
        for source, sample in (("A", 100), ("B", 80)):
            expect(client.post("/frame_submit", dict(point, source=source, sample=sample)), 200)
        frames[frame_id] = expect(client.post("/frame_freeze", point), 200)["frame"]
    expect(client.post("/route_save", route("foldback", "inner")), 201)
    return take, frames


def choice(name, mode, cue):
    return {"id": name, "mode": mode, "cue": cue}


A40 = choice("a-low", "no_self", -40)
A80 = choice("a-high", "no_self", 0)
A40_OTHER = choice("a-normal", "normal", -87)
B40 = choice("b-low", "normal", -87)
B80 = choice("b-high", "normal", -47)
B40_OTHER = choice("b-no-self", "no_self", -87)


def check(condition, details):
    if not condition:
        raise AssertionError(details)


def v1(lab):
    issued = {}
    for seat, option, value in (("A", A40, 40), ("B", B80, 80)):
        with lab.node(seat) as client:
            take, frames = seed(client, 20)
            body = {"take_id": take, "frame_id": 20, "seat": seat,
                    "mode": option["mode"], "cue": option["cue"]}
            receipt = expect(client.post("/monitor_get", body), 201)["receipt"]
            check(receipt["sample"] == value and receipt["frame"] == frames[20], receipt)
            snapshot = expect(client.post("/finish_take", {"take_id": take}), 200)
            check(snapshot["frames"][0]["receipts"] == [receipt], snapshot)
        with lab.node(seat) as client:
            receipt_id = receipt["receipt_id"]
            actual = expect(client.get(f"/receipt_get/{receipt_id}"), 200)["receipt"]
            check(actual == receipt, actual)
        issued[seat] = receipt
    print(json.dumps(issued, ensure_ascii=False, sort_keys=True))


def listen_body(check_id, option, first=None):
    body = {"check_id": check_id, "candidate_id": option["id"]}
    if first is not None:
        body["first_receipt"] = first
    return body


def discard_success(client, body):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        connection = HTTPConnection("127.0.0.1", client.port, timeout=3)
        try:
            connection.request("POST", "/level_listen", json.dumps(body), {"Content-Type": "application/json"})
            with connection.getresponse() as response:
                if response.status == 201:
                    return
                check(response.status == 202, response.status)
        finally:
            connection.close()
        time.sleep(0.04)
    raise AssertionError("first listen never produced a receipt")


def verify(lab):
    def open_request(number, frame_id, left, right):
        return {"check_id": number, "take_id": take, "frame_id": frame_id,
                "candidates": {"A": left, "B": right}}

    with lab.node("desk") as desk:
        take, frames = seed(desk, 20, 3, 9, 11)
        partial_request = open_request(21, 20, [A40, A80], [B40, B80])
        partial = expect(desk.post("/level_checks", partial_request), 201)
        full = expect(desk.post("/level_checks", open_request(22, 3, [A40, A40_OTHER], [B40, B40_OTHER])), 201)
        isolated = expect(desk.post("/level_checks", open_request(23, 9, [A40, A80], [B40])), 201)
        expect(desk.post("/level_checks", open_request(24, 11, [A40], [B80])), 409)
        expect(desk.get("/level_checks/24"), 404)
        expected = {"A": {"a-low": 40, "a-high": 80}, "B": {"b-low": 40, "b-high": 80}}
        scores = {seat: {entry["id"]: entry["sample"] for entry in options}
                  for seat, options in partial["eligible"].items()}
        check(partial["frame"] == frames[20] and scores == expected, partial)
        check(full["policy"]["kind"] == isolated["policy"]["kind"] == "independent", (full, isolated))

    install_replies = {}
    for seat in ("A", "B"):
        with lab.node(seat) as client:
            for check_id, order in ((21, partial), (22, full), (23, isolated)):
                answer = expect(client.post("/level_install", {"offer": order["offer"]}), 200)
                check(answer["seat"] == seat and answer["check_id"] == check_id, answer)
                install_replies[seat, check_id] = answer

    policy = partial["policy"]
    kind = policy["kind"]
    check(kind in {"fixed", "coordinated"}, policy)
    first_seat = policy["first_seat"] if kind == "fixed" else "B"
    later_seat = "B" if first_seat == "A" else "A"
    low, high = {"A": A40, "B": B40}, {"A": A80, "B": B80}
    first_body = listen_body(21, low[first_seat])
    with lab.node(later_seat) as client:
        waiting = expect(client.post("/level_listen", listen_body(21, low[later_seat])), 202)
        check(bool(waiting["missing"]) and "receipt" not in waiting, waiting)
    with ExitStack() as stack:
        first = stack.enter_context(lab.node(first_seat))
        if kind == "coordinated":
            stack.enter_context(lab.node(later_seat))
        discard_success(first, first_body)
    with lab.node(first_seat) as client:
        first = expect(client.post("/level_listen", first_body), 201)["receipt"]
        expect(client.post("/level_listen", listen_body(21, high[first_seat])), 409)
        install = expect(client.post("/level_install", {"offer": partial["offer"]}), 200)
        check(install == install_replies[first_seat, 21], install)

    receipts = {first_seat: first}
    independent = {}
    for seat, option in (("A", A40_OTHER), ("B", B40_OTHER)):
        with lab.node(seat) as client:
            independent[seat] = expect(client.post("/level_listen", listen_body(22, option)), 201)["receipt"]
            check(independent[seat]["candidate_id"] == option["id"], independent[seat])
            if seat == "A":
                expect(client.post("/level_listen", listen_body(23, A80)), 409)
                expect(client.post("/level_listen", listen_body(23, A40)), 201)
            if seat == later_seat:
                wrong = expect(client.post("/level_listen", listen_body(21, high[seat], first)), 409)
                check("receipt" not in wrong, wrong)
                changed = dict(first, sample=80)
                expect(client.post("/level_listen", listen_body(21, low[seat], changed)), 409)
                body = listen_body(21, low[seat], first)
                receipts[seat] = expect(client.post("/level_listen", body), 201)["receipt"]
                check(expect(client.post("/level_listen", body), 201)["receipt"] == receipts[seat], receipts[seat])

    for check_id, frame_id, pair in ((21, 20, receipts), (22, 3, independent)):
        for seat, receipt in pair.items():
            check((receipt["check_id"], receipt["seat"], receipt["sample"], receipt["frame"])
                  == (check_id, seat, 40, frames[frame_id]), receipt)

    def receipt_body(check_id, receipt):
        return {"check_id": check_id, "receipt": receipt}

    later_return = receipt_body(21, receipts[later_seat])
    with lab.node("desk") as desk:
        check(expect(desk.post("/level_checks", partial_request), 201) == partial, partial)
        expect(desk.post("/level_checks", dict(partial_request, frame_id=11)), 409)
        expect(desk.post("/level_return", receipt_body(21, independent[later_seat])), 409)
        expect(desk.post("/level_return", receipt_body(21, dict(receipts[later_seat], sample=80))), 409)
        later_ack = expect(desk.post("/level_return", later_return), 200)
        waiting = expect(desk.get("/level_checks/21"), 202)
        check(waiting["receipts"] == {later_seat: receipts[later_seat]} and
              waiting["missing_seats"] == [first_seat], waiting)
        expect(desk.post("/level_return", receipt_body(21, first)), 200)
        final = expect(desk.get("/level_checks/21"), 200)
        check(final["receipts"] == receipts and final["missing_seats"] == [], final)
        for receipt in independent.values():
            expect(desk.post("/level_return", receipt_body(22, receipt)), 200)
        both = expect(desk.get("/level_checks/22"), 200)
        check(both["receipts"] == independent, both)
    with lab.node("desk") as desk:
        check(expect(desk.post("/level_return", later_return), 200) == later_ack, later_ack)
        check(expect(desk.get("/level_checks/21"), 200) == final, final)
    print(json.dumps({"partial": final, "independent": both}, ensure_ascii=False, sort_keys=True))


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ("v1", "verify"):
        raise SystemExit("usage: level_checks_lab.py {v1|verify}")
    feature = sys.argv[1] == "verify"
    with TemporaryDirectory() as root:
        lab = Lab(root, feature)
        (verify if feature else v1)(lab)


if __name__ == "__main__":
    main()
