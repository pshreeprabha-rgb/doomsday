"""Milestone 1 mock server for Kimoyo Link.

Emits every server event defined in CONTRACT.md (v2) on a scripted loop
and responds plausibly to every client control, so the frontend can be
built and tested end-to-end against the exact WebSocket contract.

Run:
    python -m uvicorn server.mock_server:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import asyncio
import json
import math
import random
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

DEFAULT_SEED = 138
WEB_DIR = Path(__file__).resolve().parent.parent / "web"

app = FastAPI(title="Kimoyo Link (Mock Server)")
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(str(WEB_DIR / "index.html"))


def _make_original_glyph_pixels() -> list[int]:
    """Deterministic list of foreground pixel indices for an original 64x64 geometric glyph."""
    pixels: list[int] = []
    for y in range(64):
        for x in range(64):
            dx = x - 31.5
            dy = y - 31.5
            r = math.hypot(dx, dy)
            # Outer ring
            ring = 26 <= r <= 29
            # Inner diamond
            diamond = abs(dx) + abs(dy) <= 18 and abs(dx) + abs(dy) >= 14
            # Central spear/beacon
            pillar = abs(dx) <= 2.2 and abs(dy) <= 11
            # Corner chevrons
            chev = (abs(abs(dx) - abs(dy)) <= 1.2) and (19 <= r <= 25)
            if ring or diamond or pillar or chev:
                pixels.append(y * 64 + x)
    return pixels


GLYPH_PIXELS = _make_original_glyph_pixels()
DISTRESS_PAYLOAD = json.dumps(
    {
        "node": "OUTPOST-DELTA-7",
        "coords": "1.2921S, 36.8219E",
        "vitals": "HR:118 SPO2:91",
        "msg": "BREACH IN SECTOR 4. NEED EXTRACTION.",
    }
)


class MockSession:
    """Per-connection scripted mock simulation."""

    def __init__(self, ws: WebSocket) -> None:
        self.ws = ws
        self.seed = DEFAULT_SEED
        self.rng = random.Random(self.seed)
        self.start_mono = time.monotonic()
        self.sim_time = 0.0
        self.instability = 0.25
        self.jammer_mode = "off"
        self.bandwidth_pct = 100
        self.beacon_ok = True
        self.epoch = 1
        self.key_leaked = False
        self.next_id = 1
        self.sent = 0
        self.lost = 0
        self.quarantined = 0
        self.tier1_done = False
        self.tier1_packets = 0
        self.t_first_critical_ms: int | None = None
        self.tier2_decoded = 0
        self.tier2_total = 32
        self.tier2_accepted = 0
        self.tier2_frozen_overhead_pct: float | None = None
        self.revealed_pixels: list[int] = []
        self.arq_retransmits = 0
        self.arq_acks_lost = 0
        self.arq_delivered_pct = 0.0
        self.arq_stalled = False
        self.rep_delivered_pct = 0.0
        self.rep_stalled = False
        self.blacklisted: list[int] = []
        self.weights = [0.75, 0.72, 0.78, 0.74, 0.76]
        self.active_channel = 0
        self.nodes = ["SRC-0", "DST-0"]
        self.classes = [
            "normal_instability",
            "jamming",
            "follower_jamming",
            "spoofing_replay",
        ]
        self.demo_running = False
        self.demo_step = 0
        self.last_cls_time = -1.0
        self.last_tick_time = -1.0
        self.last_epoch_auto_bump = -20.0
        self.pending_events: list[dict[str, Any]] = []

    def t_ms(self) -> int:
        return int((time.monotonic() - self.start_mono) * 1000)

    def emit(self, event_type: str, **fields: Any) -> None:
        ev: dict[str, Any] = {"type": event_type, "t_ms": self.t_ms()}
        ev.update(fields)
        self.pending_events.append(ev)

    async def flush(self) -> None:
        if not self.pending_events:
            return
        batch = self.pending_events
        self.pending_events = []
        await self.ws.send_text(json.dumps(batch))

    def reset_state(self, new_seed: int) -> None:
        self.seed = new_seed
        self.rng = random.Random(self.seed)
        self.start_mono = time.monotonic()
        self.sim_time = 0.0
        self.instability = 0.25
        self.jammer_mode = "off"
        self.bandwidth_pct = 100
        self.beacon_ok = True
        self.epoch = 1
        self.key_leaked = False
        self.next_id = 1
        self.sent = 0
        self.lost = 0
        self.quarantined = 0
        self.tier1_done = False
        self.tier1_packets = 0
        self.t_first_critical_ms = None
        self.tier2_decoded = 0
        self.tier2_accepted = 0
        self.tier2_frozen_overhead_pct = None
        self.revealed_pixels = []
        self.arq_retransmits = 0
        self.arq_acks_lost = 0
        self.arq_delivered_pct = 0.0
        self.arq_stalled = False
        self.rep_delivered_pct = 0.0
        self.rep_stalled = False
        self.blacklisted = []
        self.weights = [0.75, 0.72, 0.78, 0.74, 0.76]
        self.active_channel = 0
        self.nodes = ["SRC-0", "DST-0"]
        self.demo_running = False
        self.demo_step = 0
        self.last_cls_time = -1.0
        self.last_tick_time = -1.0
        self.last_epoch_auto_bump = -20.0
        self.emit("hello", schema_version=2, seed=self.seed, mode="MOCK")
        self.emit(
            "tick",
            sim_time=0.0,
            instability=self.instability,
            jammer_mode=self.jammer_mode,
            epoch=self.epoch,
            seed=self.seed,
        )

    def handle_control(self, msg: dict[str, Any]) -> None:
        ctype = msg.get("type")
        if ctype == "set_instability":
            val = max(0.0, min(1.0, float(msg.get("value", self.instability))))
            self.instability = val
        elif ctype == "jam":
            mode = str(msg.get("mode", "off"))
            if mode in ("off", "sweep", "camp", "follow"):
                self.jammer_mode = mode
                if mode == "camp":
                    self.blacklisted = [2]
                elif mode == "off":
                    self.blacklisted = []
        elif ctype == "inject_forged":
            count = max(1, min(50, int(msg.get("count", 5))))
            for i in range(count):
                reason = "bad_tag" if i % 3 != 2 else "replay"
                if self.key_leaked and i % 2 == 0:
                    reason = "stale_epoch"
                did = self.next_id
                self.next_id += 1
                self.quarantined += 1
                self.emit(
                    "droplet_quarantined",
                    id=did,
                    reason=reason,
                    claimed_epoch=max(0, self.epoch - (2 if reason == "stale_epoch" else 0)),
                )
        elif ctype == "leak_key":
            self.key_leaked = True
            self.emit(
                "droplet_quarantined",
                id=self.next_id,
                reason="stale_epoch",
                claimed_epoch=self.epoch,
            )
            self.next_id += 1
            self.quarantined += 1
        elif ctype == "rotate_epoch":
            old = self.epoch
            self.epoch += 1
            self.key_leaked = False
            self.emit("epoch_changed", old=old, new=self.epoch, cause="manual")
        elif ctype == "kill_beacon":
            self.beacon_ok = not bool(msg.get("on", True))
        elif ctype == "set_bandwidth":
            self.bandwidth_pct = max(10, min(100, int(msg.get("pct", 100))))
        elif ctype == "reroll":
            new_seed = msg.get("seed")
            if new_seed is None:
                new_seed = self.rng.randint(1000, 99999)
            self.reset_state(int(new_seed))
        elif ctype == "reset":
            self.reset_state(DEFAULT_SEED)
        elif ctype == "add_node":
            node_id = f"RELAY-{len(self.nodes) - 1}"
            self.nodes.insert(-1, node_id)
            self.emit("node_added", node_id=node_id, relay_path=list(self.nodes))
        elif ctype == "retrain":
            attack = str(msg.get("attack") or "burst_spoof")
            if attack not in self.classes:
                self.classes.append(attack)
            self.emit(
                "retrain_done",
                attack=attack,
                accuracy=0.91,
                classes=list(self.classes),
            )
        elif ctype == "start_demo":
            self.reset_state(DEFAULT_SEED)
            self.demo_running = True
            self.demo_step = 0

    def step(self, dt: float) -> None:
        self.sim_time += dt

        if self.demo_running:
            self._advance_demo()

        # Tick every 0.5s
        if self.sim_time - self.last_tick_time >= 0.5:
            self.last_tick_time = self.sim_time
            self.emit(
                "tick",
                sim_time=round(self.sim_time, 2),
                instability=round(self.instability, 2),
                jammer_mode=self.jammer_mode,
                epoch=self.epoch,
                seed=self.seed,
            )

        # Emit a few droplets scaled by bandwidth
        n_droplets = max(1, int(3 * self.bandwidth_pct / 100))
        jam_ch = None
        if self.jammer_mode == "camp":
            jam_ch = 2
        elif self.jammer_mode == "sweep":
            jam_ch = int(self.sim_time) % 5
        elif self.jammer_mode == "follow":
            jam_ch = self.active_channel

        for _ in range(n_droplets):
            did = self.next_id
            self.next_id += 1
            ch = self.rng.randrange(5)
            while ch in self.blacklisted and self.rng.random() < 0.85:
                ch = self.rng.randrange(5)
            self.active_channel = ch
            tier = 1 if not self.tier1_done else 2
            self.sent += 1
            self.emit("droplet_sent", id=did, tier=tier, channel=ch, epoch=self.epoch)

            drop_p = self.instability * 0.85
            jammed = jam_ch is not None and ch == jam_ch
            if jammed:
                self.lost += 1
                self.emit("droplet_dropped", id=did, channel=ch, reason="jammed")
            elif self.rng.random() < drop_p:
                self.lost += 1
                self.emit("droplet_dropped", id=did, channel=ch, reason="loss")
            else:
                self.emit("droplet_accepted", id=did, tier=tier)
                if tier == 1:
                    self.tier1_packets += 1
                    if self.tier1_packets >= 14:
                        self.tier1_done = True
                        self.t_first_critical_ms = self.t_ms()
                        pct_sent = round(100.0 * self.tier1_packets / max(1, self.sent), 1)
                        self.emit(
                            "tier1_decoded",
                            packets_used=self.tier1_packets,
                            pct_of_sent=pct_sent,
                            payload=DISTRESS_PAYLOAD,
                        )
                elif self.tier2_decoded < self.tier2_total:
                    self.tier2_accepted += 1
                    if self.rng.random() < 0.45:
                        self.tier2_decoded += 1
                        target_count = int(
                            len(GLYPH_PIXELS) * (self.tier2_decoded / self.tier2_total)
                        )
                        new_pixels = GLYPH_PIXELS[:target_count]
                        self.revealed_pixels = new_pixels
                        if self.tier2_decoded >= self.tier2_total and self.tier2_frozen_overhead_pct is None:
                            self.tier2_frozen_overhead_pct = round(
                                max(0.0, (self.tier2_accepted / float(self.tier2_total) - 1.0) * 100.0),
                                1,
                            )
                        self.emit(
                            "tier2_progress",
                            decoded=self.tier2_decoded,
                            total=self.tier2_total,
                            pct=round(100.0 * self.tier2_decoded / self.tier2_total, 1),
                            pixels=new_pixels,
                        )

        # Update mock weights
        for i in range(5):
            target = 0.2 if (jam_ch == i) else max(0.25, 0.9 - self.instability * 0.65)
            self.weights[i] = round(self.weights[i] * 0.8 + target * 0.2, 3)

        self.emit(
            "channel_heatmap",
            weights=list(self.weights),
            blacklisted=list(self.blacklisted),
            beacon_ok=self.beacon_ok,
            active_channel=self.active_channel,
        )

        # Update mock baseline ARQ & repetition x3
        if self.instability >= 0.5 or self.jammer_mode != "off":
            self.arq_retransmits += 1
            if self.rng.random() < 0.65 or not self.beacon_ok:
                self.arq_acks_lost += 1
            if self.arq_retransmits >= 6:
                self.arq_stalled = True
            self.arq_delivered_pct = min(100.0, self.arq_delivered_pct + 0.4)
            self.rep_delivered_pct = min(100.0, self.rep_delivered_pct + 1.1)
            self.rep_stalled = self.instability >= 0.72
        else:
            self.arq_stalled = False
            self.arq_delivered_pct = min(100.0, self.arq_delivered_pct + 4.5)
            self.rep_delivered_pct = min(100.0, self.rep_delivered_pct + 6.0)
            self.rep_stalled = False

        self.emit(
            "baseline_stats",
            retransmits=self.arq_retransmits,
            acks_lost=self.arq_acks_lost,
            delivered_pct=round(self.arq_delivered_pct, 1),
            stalled=self.arq_stalled,
            repetition={
                "delivered_pct": round(self.rep_delivered_pct, 1),
                "stalled": self.rep_stalled,
            },
        )

        if self.tier2_frozen_overhead_pct is not None:
            overhead_pct = self.tier2_frozen_overhead_pct
        elif self.tier2_decoded == 0:
            overhead_pct = 0.0
        else:
            overhead_pct = round(
                max(0.0, (self.tier2_accepted / float(self.tier2_total) - 1.0) * 100.0),
                1,
            )
        self.emit(
            "stats",
            sent=self.sent,
            lost=self.lost,
            quarantined=self.quarantined,
            overhead_pct=overhead_pct,
            t_first_critical_ms=self.t_first_critical_ms,
        )

        # Threat classification every 1.0s
        if self.sim_time - self.last_cls_time >= 1.0:
            self.last_cls_time = self.sim_time
            if self.key_leaked:
                label = "spoofing_replay"
                conf = 0.89
                cm = "bump_epoch"
                if self.sim_time - self.last_epoch_auto_bump >= 10.0:
                    self.last_epoch_auto_bump = self.sim_time
            elif self.jammer_mode == "follow":
                label = "follower_jamming"
                conf = 0.84
                cm = "blacklist_channels"
            elif self.jammer_mode in ("camp", "sweep"):
                label = "jamming"
                conf = 0.91
                cm = "blacklist_channels"
            else:
                label = "normal_instability"
                conf = 0.82
                cm = "raise_overhead" if self.instability > 0.5 else "none"

            probs = {c: round(0.03, 3) for c in self.classes}
            probs[label] = conf
            self.emit(
                "threat_classification",
                label=label,
                confidence=conf,
                probs=probs,
                countermeasure=cm,
                window_features={
                    "loss_rate": round(self.lost / max(1, self.sent), 3),
                    "burstiness": round(self.instability * 3.2, 2),
                    "tag_fail_rate": round(self.quarantined / max(1, self.sent), 3),
                    "stale_epoch_rate": 0.0 if not self.key_leaked else 0.15,
                    "duplicate_rate": 0.02,
                },
            )

    def _advance_demo(self) -> None:
        schedule = [
            (0.0, {"type": "set_instability", "value": 0.15}),
            (10.0, {"type": "set_instability", "value": 0.6}),
            (22.0, {"type": "jam", "mode": "camp"}),
            (35.0, {"type": "inject_forged", "count": 6}),
            (48.0, {"type": "leak_key"}),
            (52.0, {"type": "rotate_epoch"}),
            (62.0, {"type": "kill_beacon", "on": True}),
            (74.0, {"type": "add_node"}),
            (84.0, {"type": "jam", "mode": "off"}),
            (86.0, {"type": "kill_beacon", "on": False}),
            (88.0, {"type": "set_instability", "value": 0.2}),
        ]
        while self.demo_step < len(schedule) and self.sim_time >= schedule[self.demo_step][0]:
            self.handle_control(schedule[self.demo_step][1])
            self.demo_step += 1


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    session = MockSession(ws)
    session.emit("hello", schema_version=2, seed=session.seed, mode="MOCK")
    session.emit(
        "tick",
        sim_time=0.0,
        instability=session.instability,
        jammer_mode=session.jammer_mode,
        epoch=session.epoch,
        seed=session.seed,
    )
    await session.flush()

    async def reader() -> None:
        while True:
            raw = await ws.receive_text()
            try:
                data = json.loads(raw)
                if isinstance(data, dict):
                    session.handle_control(data)
            except json.JSONDecodeError:
                continue

    reader_task = asyncio.create_task(reader())
    try:
        while True:
            await asyncio.sleep(0.1)
            session.step(0.1)
            await session.flush()
    except WebSocketDisconnect:
        pass
    finally:
        reader_task.cancel()
