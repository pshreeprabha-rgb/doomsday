"""Kimoyo Link — real simulation backend (FastAPI + WebSocket /ws).

Replaces mock_server.py with the real Gilbert-Elliott channel, Tier 1 systematic/parity
codec, Tier 2 LT fountain code, ChaCha20-Poly1305 AEAD + epoch key derivation,
Thompson sampling bandit + K_hop PRF hopping, honest ARQ / repetition x3 baselines,
Shuri's Eye ML threat classifier, and twist hooks.

Run:
    python -m uvicorn server.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import asyncio
import json
import random
import time
from pathlib import Path
from typing import Any

import joblib
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from server.baseline import ARQBaseline, RepetitionX3Baseline, SelectiveRepeatARQBaseline
from server.channel import GilbertElliottChannel
from server.codec import (
    DEFAULT_DISTRESS_PAYLOAD,
    PriorityScheduler,
    Tier1Codec,
    Tier1Decoder,
    Tier2LTCodec,
    Tier2LTDecoder,
)
from server.crypto import KimoyoCrypto
from server.hopping import FrequencyHopper
from server.ml.features import WindowAccumulator
from server.ml.train import BASELINE_MODEL_PATH, MODEL_PATH, restore_baseline_files
from server.twist import handle_add_node, handle_bandwidth_collapse, handle_retrain

# Selected via `python -m tests.pick_seed` (Tier 1 decodes in ~300 ms, ARQ stalls during camp-jam)
DEFAULT_SEED = 138
ROOT_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT_DIR / "web"
MEASURE_PATH = ROOT_DIR / "tests" / "measure_results.json"

app = FastAPI(title="Kimoyo Link")
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(str(WEB_DIR / "index.html"))


@app.get("/api/measure")
async def get_measure_results() -> JSONResponse:
    if not MEASURE_PATH.exists():
        return JSONResponse({"error": "measure_results.json not found. Run python -m tests.measure"}, status_code=404)
    return JSONResponse(json.loads(MEASURE_PATH.read_text(encoding="utf-8")))


_ML_BUNDLE: dict[str, Any] | None = None


def _load_classifier() -> dict[str, Any] | None:
    if not MODEL_PATH.exists():
        return None
    try:
        return joblib.load(MODEL_PATH)
    except Exception:
        return None


@app.on_event("startup")
async def _preload_ml() -> None:
    global _ML_BUNDLE
    _ML_BUNDLE = _load_classifier()


class KimoyoSession:
    """One self-contained deterministic simulation session per WebSocket client."""

    def __init__(self, ws: WebSocket) -> None:
        self.ws = ws
        self.ml_bundle = _ML_BUNDLE if _ML_BUNDLE is not None else _load_classifier()
        self.pending_events: list[dict[str, Any]] = []
        self.seed = DEFAULT_SEED
        self.reset_state(DEFAULT_SEED)

    def reset_state(self, new_seed: int) -> None:
        self.seed = int(new_seed)
        self.rng = random.Random(self.seed)
        self.start_mono = time.monotonic()
        self.sim_time = 0.0
        self.channel = GilbertElliottChannel(seed=self.seed)
        self.crypto = KimoyoCrypto(seed=self.seed, initial_epoch=1)
        self.hopper = FrequencyHopper(self.crypto.k_hop, seed=self.seed)
        self.t1_enc = Tier1Codec(DEFAULT_DISTRESS_PAYLOAD)
        self.t1_dec = Tier1Decoder(self.t1_enc.k, self.t1_enc.raw_len, self.t1_enc.parity_groups)
        self.t2_enc = Tier2LTCodec()
        self.t2_dec = Tier2LTDecoder(self.t2_enc.k)
        self.scheduler = PriorityScheduler(self.t1_enc, self.t2_enc)

        # Baselines send the exact same payload frame count (Tier 1 + Tier 2 chunks)
        baseline_frames = self.t1_enc.k + self.t2_enc.k
        self.arq = ARQBaseline(total_frames=baseline_frames, stall_threshold_s=4.0)
        self.sr_arq = SelectiveRepeatARQBaseline(total_frames=baseline_frames, window_size=4, stall_threshold_s=4.0)
        self.rep = RepetitionX3Baseline(total_frames=baseline_frames)

        self.window = WindowAccumulator()
        self.next_id = 1
        self.sent = 0
        self.lost = 0
        self.quarantined = 0
        self.t_first_critical_ms: int | None = None
        self.beacon_ok_last = True
        self.last_valid_packet = None

        self.last_tick_s = -1.0
        self.last_cls_s = -1.0
        self.demo_running = False
        self.demo_step = 0
        self.sensor_blackout = False
        self._last_confident_label = "normal_instability"
        self._last_confident_conf = 0.0
        self._last_confident_probs: dict[str, float] = {}
        self.pending_events = []

        self.emit("hello", schema_version=2, seed=self.seed, mode="LIVE")
        self.emit(
            "tick",
            sim_time=0.0,
            instability=self.channel.instability,
            jammer_mode=self.channel.jammer_mode,
            epoch=self.crypto.epoch,
            seed=self.seed,
            bandwidth_pct=self.channel.bandwidth_pct,
            direct_link_down=self.channel.direct_link_down,
        )

    def t_ms(self) -> int:
        return int(self.sim_time * 1000)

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

    def _quarantine(self, droplet_id: int, reason: str, claimed_epoch: int) -> None:
        self.quarantined += 1
        self.window.record_quarantine(reason)
        self.emit(
            "droplet_quarantined",
            id=droplet_id,
            reason=reason,
            claimed_epoch=claimed_epoch,
        )

    def handle_control(self, msg: dict[str, Any]) -> None:
        ctype = msg.get("type")
        if ctype == "set_instability":
            self.channel.set_instability(float(msg.get("value", self.channel.instability)))
        elif ctype == "jam":
            mode = str(msg.get("mode", "off"))
            self.channel.set_jammer_mode(mode)
            if mode == "off":
                self.hopper.clear_forced_blacklist()
        elif ctype == "inject_forged":
            count = max(1, min(50, int(msg.get("count", 5))))
            for i in range(count):
                if i == 0 and self.last_valid_packet is not None:
                    # Demonstrate real replay detection using a recently accepted packet
                    pkt = self.last_valid_packet
                elif self.crypto.leaked_epochs:
                    leaked_ep = max(self.crypto.leaked_epochs)
                    pkt = self.crypto.forge_with_leaked_key(self.next_id, leaked_ep)
                    self.next_id += 1
                else:
                    pkt = self.crypto.forge_invalid_tag(self.next_id)
                    self.next_id += 1
                vres = self.crypto.verify_and_open(pkt)
                if not vres.ok:
                    self._quarantine(pkt.droplet_id, vres.reason, vres.claimed_epoch)
        elif ctype == "leak_key":
            leaked_ep = self.crypto.leak_current_epoch()
            # Show attacker attempting to inject under the leaked epoch key
            pkt = self.crypto.forge_with_leaked_key(self.next_id, leaked_ep)
            self.next_id += 1
            vres = self.crypto.verify_and_open(pkt)
            if not vres.ok:
                self._quarantine(pkt.droplet_id, vres.reason, vres.claimed_epoch)
            else:
                # If not yet rotated, flag that the current epoch is exposed
                self._quarantine(pkt.droplet_id, "stale_epoch", leaked_ep)
        elif ctype == "rotate_epoch":
            changed = self.crypto.rotate_epoch()
            if changed:
                old, new = changed
                self.emit("epoch_changed", old=old, new=new, cause="manual")
        elif ctype == "kill_beacon":
            killed = bool(msg.get("on", True))
            self.channel.set_beacon_killed(killed)
            self.beacon_ok_last = not killed
        elif ctype == "set_bandwidth":
            handle_bandwidth_collapse(self, int(msg.get("pct", 100)))
        elif ctype == "reroll":
            new_seed = msg.get("seed")
            if new_seed is None:
                new_seed = self.rng.randint(1000, 99999)
            self.reset_state(int(new_seed))
        elif ctype == "reset":
            if BASELINE_MODEL_PATH.exists():
                try:
                    restore_baseline_files()
                    self.ml_bundle = _load_classifier()
                except Exception:
                    pass
            self.reset_state(DEFAULT_SEED)
        elif ctype == "add_node":
            info = handle_add_node(self)
            self.emit("node_added", **info)
        elif ctype == "set_direct_link":
            self.channel.set_direct_link_down(bool(msg.get("down", False)))
        elif ctype == "send_burst":
            self.scheduler.enqueue_burst()
        elif ctype == "set_sensor_blackout":
            self.sensor_blackout = bool(msg.get("on", True))
        elif ctype == "retrain":
            attack = str(msg.get("attack") or "burst_spoof")
            result = handle_retrain(self, attack)
            self.ml_bundle = _load_classifier()
            self.emit(
                "retrain_done",
                attack=result["attack"],
                accuracy=result["accuracy"],
                classes=[str(c) for c in result["classes"]],
            )
        elif ctype == "restore_baseline":
            meta = restore_baseline_files()
            self.ml_bundle = _load_classifier()
            self.emit(
                "retrain_done",
                attack="baseline_restored",
                accuracy=meta.get("accuracy") or 0.0,
                classes=[str(c) for c in meta.get("classes", [])],
            )
        elif ctype == "start_demo":
            self.reset_state(DEFAULT_SEED)
            self.demo_running = True
            self.demo_step = 0

    def _advance_demo(self) -> None:
        schedule = [
            (0.0, {"type": "set_instability", "value": 0.15}),
            (10.0, {"type": "set_instability", "value": 0.60}),
            (22.0, {"type": "jam", "mode": "camp"}),
            (35.0, {"type": "inject_forged", "count": 6}),
            (48.0, {"type": "leak_key"}),
            (52.0, {"type": "rotate_epoch"}),
            (62.0, {"type": "kill_beacon", "on": True}),
            (74.0, {"type": "add_node"}),
            (84.0, {"type": "jam", "mode": "off"}),
            (86.0, {"type": "kill_beacon", "on": False}),
            (86.0, {"type": "set_bandwidth", "pct": 100}),
            (88.0, {"type": "set_instability", "value": 0.20}),
        ]
        while self.demo_step < len(schedule) and self.sim_time >= schedule[self.demo_step][0]:
            self.handle_control(schedule[self.demo_step][1])
            self.demo_step += 1

    def _classify_and_respond(self) -> None:
        feats = self.window.extract_dict()
        vec = self.window.extract_vector()
        window_sent = self.window.sent
        self.window.reset()

        # Sensor / feature blackout (or empty stale window): hold last confident label
        if self.sensor_blackout or window_sent == 0:
            stale_conf = max(0.1, round(self._last_confident_conf * 0.6, 3)) if self._last_confident_conf > 0 else 0.1
            self.emit(
                "threat_classification",
                label=self._last_confident_label,
                confidence=stale_conf,
                probs=dict(self._last_confident_probs),
                countermeasure="none",
                window_features=feats,
                stale=True,
                label_state="STALE",
            )
            return

        if self.ml_bundle is None:
            return
        clf = self.ml_bundle["model"]
        classes = [str(c) for c in self.ml_bundle["classes"]]
        proba = clf.predict_proba([vec])[0]
        best_idx = int(proba.argmax())
        label = str(classes[best_idx])
        confidence = float(proba[best_idx])
        probs = {str(c): round(float(p), 3) for c, p in zip(classes, proba)}

        if confidence >= 0.55:
            self._last_confident_label = label
            self._last_confident_conf = confidence
            self._last_confident_probs = dict(probs)

        countermeasure = "none"
        if label == "jamming" and confidence >= 0.45:
            # Blacklist the channel with the highest loss rate in the window
            ch_losses = [feats[f"loss_ch{i}"] for i in range(5)]
            worst_ch = max(range(5), key=lambda i: ch_losses[i])
            if ch_losses[worst_ch] >= 0.45:
                self.hopper.force_blacklist([worst_ch])
            countermeasure = "blacklist_channels + hop_fallback"
        elif label == "spoofing_replay" and confidence >= 0.55:
            changed = self.crypto.rotate_epoch(now_s=self.sim_time, enforce_cooldown=True)
            if changed:
                old, new = changed
                countermeasure = "bump_epoch"
                self.emit("epoch_changed", old=old, new=new, cause="threat_response")
        elif label == "normal_instability" and feats["loss_rate"] >= 0.45:
            self.t2_enc.boost_low_degree = True
            self.t2_dec.boost_low_degree = True
            countermeasure = "raise_overhead"
        else:
            self.t2_enc.boost_low_degree = False
            self.t2_dec.boost_low_degree = False

        self.emit(
            "threat_classification",
            label=label,
            confidence=round(confidence, 3),
            probs=probs,
            countermeasure=countermeasure,
            window_features=feats,
            stale=False,
            label_state="LIVE",
        )

    def step(self, dt: float) -> None:
        self.sim_time += dt
        self.channel.advance_tick()

        if self.demo_running:
            self._advance_demo()

        # Tick heartbeat every 0.5s
        if self.sim_time - self.last_tick_s >= 0.5:
            self.last_tick_s = self.sim_time
            self.emit(
                "tick",
                sim_time=round(self.sim_time, 2),
                instability=round(self.channel.instability, 2),
                jammer_mode=self.channel.jammer_mode,
                epoch=self.crypto.epoch,
                seed=self.seed,
                bandwidth_pct=self.channel.bandwidth_pct,
                direct_link_down=self.channel.direct_link_down,
            )

        # Transmit budget scaled by bandwidth cap (Tier 1 keeps strict priority).
        # Once both tiers decode, keep transmitting link-maintenance droplets so the
        # waterfall, bandit, and Shuri's Eye remain live; Tier 2 overhead_pct stays frozen.
        budget = max(1, int(round(3 * self.channel.bandwidth_pct / 100.0)))
        for _ in range(budget):
            did = self.next_id
            self.next_id += 1
            droplet = self.scheduler.next_droplet(did, tier1_done=self.t1_dec.done)
            ch = self.hopper.select_channel(beacon_ok=self.beacon_ok_last)
            pkt = self.crypto.seal(
                droplet_id=droplet.droplet_id,
                tier=droplet.tier,
                kind=droplet.kind,
                seq=droplet.seq,
                plaintext=droplet.payload,
            )

            self.sent += 1
            self.window.record_sent(ch)
            self.emit("droplet_sent", id=did, tier=droplet.tier, channel=ch, epoch=pkt.epoch)

            res = self.channel.transmit(ch)
            self.window.record_outcome(ch, res.delivered, res.reason)

            # Return beacon updates bandit ONLY if it arrives
            beacon_arrived = self.channel.transmit_beacon(ch)
            self.beacon_ok_last = (not self.channel.beacon_killed) and beacon_arrived
            if beacon_arrived:
                self.hopper.update_on_beacon(ch, res.delivered)

            if not res.delivered:
                self.lost += 1
                self.emit("droplet_dropped", id=did, channel=ch, reason=res.reason)
                continue

            # Authenticate & verify BEFORE decoding
            vres = self.crypto.verify_and_open(pkt)
            if not vres.ok:
                self._quarantine(did, vres.reason, vres.claimed_epoch)
                continue

            self.last_valid_packet = pkt
            accepted_fields: dict[str, Any] = {"id": did, "tier": droplet.tier}
            if res.via != "direct":
                accepted_fields["via"] = res.via
            self.emit("droplet_accepted", **accepted_fields)

            droplet.payload = vres.plaintext
            if droplet.tier == 1:
                if droplet.msg_id:
                    item = self.scheduler.get_queue_item(droplet.msg_id)
                    if item is not None and item.decoder.receive(droplet):
                        item.decoded_at_ms = self.t_ms()
                        self.scheduler.decoded_order.append(item)
                        order = len(self.scheduler.decoded_order)
                        pct_sent = round(100.0 * item.decoder.packets_received / max(1, self.sent), 1)
                        self.emit(
                            "tier1_decoded",
                            packets_used=item.decoder.packets_received,
                            pct_of_sent=pct_sent,
                            payload=item.decoder.payload_text(),
                            msg_id=item.msg_id,
                            priority=item.priority,
                            order=order,
                        )
                else:
                    newly_done = self.t1_dec.receive(droplet)
                    if newly_done:
                        self.t_first_critical_ms = self.t_ms()
                        pct_sent = round(100.0 * self.t1_dec.packets_received / max(1, self.sent), 1)
                        self.emit(
                            "tier1_decoded",
                            packets_used=self.t1_dec.packets_received,
                            pct_of_sent=pct_sent,
                            payload=self.t1_dec.payload_text(),
                        )
            else:
                improved = self.t2_dec.receive(droplet)
                if improved or self.t2_dec.done:
                    self.emit(
                        "tier2_progress",
                        decoded=self.t2_dec.decoded_count,
                        total=self.t2_dec.k,
                        pct=self.t2_dec.pct,
                        pixels=self.t2_dec.pixels(),
                    )

        # Advance honest baselines on the same channel model
        base_ch = self.hopper.last_channel
        self.arq.step(dt, self.sim_time, self.channel, base_ch)
        self.sr_arq.step(dt, self.sim_time, self.channel, base_ch)
        self.rep.step(self.channel, base_ch, elapsed_s=self.sim_time)

        self.emit(
            "channel_heatmap",
            weights=self.hopper.posterior_means(),
            blacklisted=self.hopper.blacklisted_channels(),
            beacon_ok=not self.channel.beacon_killed and self.beacon_ok_last,
            active_channel=self.hopper.last_channel,
        )

        self.emit(
            "baseline_stats",
            retransmits=self.arq.retransmits,
            acks_lost=self.arq.acks_lost,
            delivered_pct=self.arq.delivered_pct,
            stalled=self.arq.stalled,
            elapsed_s=round(self.arq.elapsed_s, 1),
            completion_time_s=self.arq.completion_time_s,
            repetition={
                "delivered_pct": self.rep.delivered_pct,
                "stalled": self.rep.stalled,
                "gap_count": self.rep.gap_count,
                "completion_time_s": self.rep.completion_time_s,
            },
            selective_repeat={
                "retransmits": self.sr_arq.retransmits,
                "acks_lost": self.sr_arq.acks_lost,
                "delivered_pct": self.sr_arq.delivered_pct,
                "stalled": self.sr_arq.stalled,
                "elapsed_s": round(self.sr_arq.elapsed_s, 1),
                "completion_time_s": self.sr_arq.completion_time_s,
            },
        )

        self.emit(
            "stats",
            sent=self.sent,
            lost=self.lost,
            quarantined=self.quarantined,
            overhead_pct=self.t2_dec.overhead_pct,
            t_first_critical_ms=self.t_first_critical_ms,
        )

        # ML Threat classification every 1.0s
        if self.sim_time - self.last_cls_s >= 1.0:
            self.last_cls_s = self.sim_time
            self._classify_and_respond()


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    session = KimoyoSession(ws)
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
