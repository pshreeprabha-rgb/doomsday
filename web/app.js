/* KIMOYO LINK — Specialist Communications Console Client
   Strictly conforms to CONTRACT.md (v2).
   Every displayed metric comes exclusively from real WebSocket events.
*/

(() => {
  "use strict";

  const WS_URL = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`;
  const MAX_TICKER = 140;

  const DEMO_CAPTIONS = [
    [0, "Normal link conditions — baseline & Kimoyo Link running in parallel."],
    [10, "Instability raised to 0.60 (~60% loss). Watch conventional ARQ starve on lost ACKs."],
    [22, "Camp jammer active on a fixed channel. Shuri's Eye classifies & bandit blacklists it."],
    [35, "Forged packets injected — quarantined before reaching the decoder."],
    [48, "Session key leaked! Attacker can forge for the current epoch only."],
    [52, "Epoch rotated via K_bump. Old-key forgeries are quarantined; hop key K_hop unaffected."],
    [62, "Return beacon killed — falling back to key-derived pseudo-random hopping."],
    [74, "Relay node added — store-and-forward path active."],
    [84, "Restoring link to nominal conditions."],
  ];

  // DOM references
  const $ = (id) => document.getElementById(id);
  const el = {
    flash: $("flash-overlay"),
    wsStatus: $("ws-status"),
    epoch: $("epoch-value"),
    seed: $("seed-value"),
    nodes: $("nodes-value"),
    topJamBadge: $("top-jam-badge"),
    mockBanner: $("mock-banner"),
    relayPathBar: $("relay-path-bar"),
    jamEvadeBar: $("jam-evade-bar"),
    captionBar: $("caption-bar"),
    captionText: $("caption-text"),
    statSent: $("stat-sent"),
    statLost: $("stat-lost"),
    statQuarantined: $("stat-quarantined"),
    statOverhead: $("stat-overhead"),
    statTFirst: $("stat-tfirst"),
    statSimTime: $("stat-simtime"),
    arqState: $("arq-state"),
    raceLine: $("race-line"),
    arqPct: $("arq-pct"),
    arqBar: $("arq-bar"),
    arqRetrans: $("arq-retransmits"),
    arqAcksLost: $("arq-acks-lost"),
    arqReason: $("arq-reason"),
    srBar: $("sr-bar"),
    srPct: $("sr-pct"),
    srState: $("sr-state"),
    repBar: $("rep-bar"),
    repPct: $("rep-pct"),
    repState: $("rep-state"),
    resultsGrid: $("results-grid"),
    btnRefreshResults: $("btn-refresh-results"),
    kimoyoState: $("kimoyo-state"),
    t1Status: $("t1-status"),
    t1Payload: $("t1-payload"),
    t1Packets: $("t1-packets"),
    t1Time: $("t1-time"),
    t1PctSent: $("t1-pct-sent"),
    burstList: $("burst-list"),
    t2Pct: $("t2-pct"),
    t2Bar: $("t2-bar"),
    t2Chunks: $("t2-chunks"),
    emblemCanvas: $("emblem-canvas"),
    emblemCaption: $("emblem-caption"),
    wfCanvas: $("waterfall-canvas"),
    jamBadge: $("jam-badge"),
    beaconBadge: $("beacon-badge"),
    shuriState: $("shuri-state"),
    shuriLabel: $("shuri-label"),
    shuriConf: $("shuri-conf"),
    shuriCm: $("shuri-cm"),
    shuriProbs: $("shuri-probs"),
    ticker: $("security-ticker"),
    tickerQ: $("ticker-q-num"),
    ctrlFeedback: $("ctrl-feedback"),
    sliderInstab: $("slider-instability"),
    valInstab: $("val-instability"),
    sliderBw: $("slider-bandwidth"),
    valBw: $("val-bandwidth"),
    btnForged: $("btn-forged"),
    btnLeak: $("btn-leak"),
    btnRotate: $("btn-rotate"),
    btnBeacon: $("btn-beacon"),
    btnAddNode: $("btn-add-node"),
    btnDirectLink: $("btn-direct-link"),
    btnBurst: $("btn-burst"),
    btnBlackout: $("btn-blackout"),
    btnReroll: $("btn-reroll"),
    btnRestoreMl: $("btn-restore-ml"),
    btnRetrain: $("btn-retrain"),
    retrainInput: $("retrain-input"),
    btnReset: $("btn-reset"),
    btnClearLog: $("btn-clear-log"),
    btnDemo: $("btn-demo"),
    btnDoomsday: $("btn-doomsday"),
  };

  const emblemCtx = el.emblemCanvas.getContext("2d");
  const wfCtx = el.wfCanvas.getContext("2d");

  // State
  let ws = null;
  let reconnectTimer = null;
  let connected = false;
  let beaconKilled = false;
  let directLinkDown = false;
  let sensorBlackoutOn = false;
  let relayLoggedOnce = false;
  let relayPath = ["SRC-0", "DST-0"];
  let leakConfirmTimer = null;
  let demoActive = false;
  let demoUrlStarted = false;
  let quarantinedCount = 0;
  let activeChannel = -1;
  let blacklisted = new Set();
  let channelWeights = [0, 0, 0, 0, 0];
  let currentJamMode = "off";
  let currentBeaconOk = true;
  let tier1Decoded = false;
  let tFirstCriticalMs = null;
  let lastArqSummary = "waiting";
  let nodesCount = 2;
  let draggingInstab = false;
  let draggingBw = false;

  // Waterfall event buffer for the current scroll row
  const chRowEvents = [
    { sent: 0, loss: 0, jammed: 0, accepted: 0 },
    { sent: 0, loss: 0, jammed: 0, accepted: 0 },
    { sent: 0, loss: 0, jammed: 0, accepted: 0 },
    { sent: 0, loss: 0, jammed: 0, accepted: 0 },
    { sent: 0, loss: 0, jammed: 0, accepted: 0 },
  ];
  let wfRows = [];
  const WF_ROW_H = 4;
  let lastWfPush = 0;
  let rafId = null;

  function triggerFlash() {
    el.flash.classList.add("active");
    window.setTimeout(() => el.flash.classList.remove("active"), 130);
  }

  function showFeedback(text) {
    el.ctrlFeedback.textContent = text;
    window.setTimeout(() => {
      if (el.ctrlFeedback.textContent === text) {
        el.ctrlFeedback.textContent = "";
      }
    }, 2600);
  }

  function setCaption(text) {
    if (!text) {
      el.captionBar.classList.add("hidden");
      el.captionText.textContent = "";
      return;
    }
    el.captionBar.classList.remove("hidden");
    el.captionText.textContent = text;
  }

  function addTicker(kind, tMs, text) {
    const div = document.createElement("div");
    div.className = `ticker-entry ${kind}`;
    const sec = ((tMs || 0) / 1000).toFixed(2).padStart(6, " ");
    div.textContent = `[${sec}s] ${text}`;
    el.ticker.prepend(div);
    while (el.ticker.children.length > MAX_TICKER) {
      el.ticker.removeChild(el.ticker.lastChild);
    }
  }

  function resetDisplaysForDisconnect() {
    el.wsStatus.textContent = "DISCONNECTED";
    el.wsStatus.className = "status-badge disconnected";
    el.epoch.textContent = "—";
    el.seed.textContent = "—";
    el.nodes.textContent = "—";
    el.statSent.textContent = "—";
    el.statLost.textContent = "—";
    el.statQuarantined.textContent = "—";
    el.statOverhead.textContent = "—";
    el.statTFirst.textContent = "—";
    el.statSimTime.textContent = "—";
    el.arqState.textContent = "OFFLINE";
    el.arqState.className = "status-badge disconnected";
    el.kimoyoState.textContent = "OFFLINE";
    el.kimoyoState.className = "status-badge disconnected";
    el.jamBadge.textContent = "JAM: —";
    el.topJamBadge.textContent = "—";
    el.topJamBadge.className = "status-badge neutral sm";
    if (el.mockBanner) el.mockBanner.classList.add("hidden");
    el.beaconBadge.textContent = "BCN: —";
  }

  function updateRaceLine() {
    const kPart =
      tFirstCriticalMs != null
        ? `Kimoyo Tier 1 at ${tFirstCriticalMs} ms`
        : "Kimoyo Tier 1 pending";
    el.raceLine.textContent = `RACE: ${kPart} vs stop-and-wait ARQ ${lastArqSummary}`;
  }

  function updateJamEvadeBanner() {
    if (currentJamMode !== "off" && blacklisted.size > 0) {
      const chans = Array.from(blacklisted).sort().map((c) => `CH${c}`).join(", ");
      el.jamEvadeBar.textContent = `jammer still active (${currentJamMode.toUpperCase()}); routing around ${chans}`;
      el.jamEvadeBar.classList.remove("hidden");
    } else if (currentJamMode !== "off") {
      el.jamEvadeBar.textContent = `jammer active (${currentJamMode.toUpperCase()})`;
      el.jamEvadeBar.classList.remove("hidden");
    } else {
      el.jamEvadeBar.classList.add("hidden");
      el.jamEvadeBar.textContent = "";
    }
  }

  function updateRelayPathBar(viaRelayActive) {
    el.relayPathBar.textContent = `PATH: ${relayPath.join(" → ")}${directLinkDown ? " [DIRECT DOWN]" : ""}`;
    el.relayPathBar.classList.toggle("relay-active", relayPath.length > 2 || viaRelayActive);
  }

  function resetLocalRunState() {
    quarantinedCount = 0;
    tier1Decoded = false;
    tFirstCriticalMs = null;
    lastArqSummary = "waiting";
    currentJamMode = "off";
    directLinkDown = false;
    sensorBlackoutOn = false;
    if (el.btnBlackout) el.btnBlackout.textContent = "SENSOR BLACKOUT";
    if (el.burstList) {
      el.burstList.innerHTML = "";
      el.burstList.classList.add("hidden");
    }
    if (el.shuriState) {
      el.shuriState.textContent = "—";
      el.shuriState.className = "status-badge neutral sm";
    }
    relayLoggedOnce = false;
    relayPath = ["SRC-0", "DST-0"];
    if (el.btnDirectLink) el.btnDirectLink.textContent = "CUT DIRECT LINK";
    activeChannel = -1;
    blacklisted = new Set();
    wfRows = [];
    updateChannelLabels();
    updateRelayPathBar(false);
    updateJamEvadeBanner();
    updateRaceLine();
    el.arqPct.textContent = "—";
    el.arqBar.style.width = "0%";
    el.arqRetrans.textContent = "—";
    el.arqAcksLost.textContent = "—";
    el.srPct.textContent = "—";
    el.srBar.style.width = "0%";
    el.repPct.textContent = "—";
    el.repBar.style.width = "0%";
    nodesCount = 2;
    el.nodes.textContent = String(nodesCount);
    el.tickerQ.textContent = "0";
    el.t1Status.textContent = "PENDING";
    el.t1Status.className = "status-badge neutral sm";
    el.t1Payload.textContent = "Waiting for systematic / parity droplets...";
    el.t1Payload.classList.remove("decoded");
    el.t1Packets.textContent = "—";
    el.t1Time.textContent = "—";
    el.t1PctSent.textContent = "—";
    el.t2Pct.textContent = "—";
    el.t2Bar.style.width = "0%";
    el.t2Chunks.textContent = "—";
    el.emblemCaption.textContent = "64×64 GLYPH";
    clearEmblem();
  }

  function clearEmblem() {
    emblemCtx.fillStyle = "#09090b";
    emblemCtx.fillRect(0, 0, el.emblemCanvas.width, el.emblemCanvas.height);
    // Subtle 8x8 guide grid
    emblemCtx.strokeStyle = "#18181b";
    emblemCtx.lineWidth = 1;
    for (let i = 32; i < 256; i += 32) {
      emblemCtx.beginPath();
      emblemCtx.moveTo(i, 0);
      emblemCtx.lineTo(i, 256);
      emblemCtx.stroke();
      emblemCtx.beginPath();
      emblemCtx.moveTo(0, i);
      emblemCtx.lineTo(256, i);
      emblemCtx.stroke();
    }
  }

  function renderEmblemPixels(pixels) {
    clearEmblem();
    const scale = 4; // 64 * 4 = 256
    emblemCtx.fillStyle = "#e5a93c";
    for (let i = 0; i < pixels.length; i++) {
      const idx = pixels[i];
      if (idx < 0 || idx >= 4096) continue;
      const x = idx % 64;
      const y = (idx / 64) | 0;
      emblemCtx.fillRect(x * scale, y * scale, scale, scale);
    }
  }

  function updateChannelLabels() {
    for (let ch = 0; ch < 5; ch++) {
      const lbl = $(`ch-lbl-${ch}`);
      lbl.className = "";
      if (blacklisted.has(ch)) {
        lbl.classList.add("blacklisted");
        lbl.textContent = `CH${ch} [BLK]`;
      } else if (ch === activeChannel) {
        lbl.classList.add("active");
        lbl.textContent = `CH${ch} [*]`;
      } else {
        lbl.textContent = `CH${ch}`;
      }
    }
  }

  function updateDemoCaption(simTime) {
    if (!demoActive) return;
    let activeText = "";
    for (let i = 0; i < DEMO_CAPTIONS.length; i++) {
      if (simTime >= DEMO_CAPTIONS[i][0]) {
        activeText = DEMO_CAPTIONS[i][1];
      }
    }
    setCaption(activeText);
  }

  function sendControl(payload) {
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      showFeedback("NOT CONNECTED");
      return false;
    }
    try {
      ws.send(JSON.stringify(payload));
      return true;
    } catch (err) {
      showFeedback(`SEND ERR: ${err.message}`);
      return false;
    }
  }

  function handleEvent(ev) {
    if (!ev || typeof ev !== "object" || typeof ev.type !== "string") return;
    const tMs = typeof ev.t_ms === "number" ? ev.t_ms : 0;

    switch (ev.type) {
      case "hello":
        el.seed.textContent = String(ev.seed);
        if (el.mockBanner) {
          el.mockBanner.classList.toggle("hidden", ev.mode !== "MOCK");
        }
        resetLocalRunState();
        addTicker("info", tMs, `HELLO schema=v${ev.schema_version} seed=${ev.seed}${ev.mode ? ` mode=${ev.mode}` : ""}`);
        break;

      case "tick":
        el.seed.textContent = String(ev.seed);
        el.epoch.textContent = String(ev.epoch);
        el.statSimTime.textContent = `${Number(ev.sim_time).toFixed(1)}s`;
        currentJamMode = ev.jammer_mode;
        el.jamBadge.textContent = `JAM: ${String(ev.jammer_mode).toUpperCase()}`;
        el.jamBadge.className = `status-badge sm ${ev.jammer_mode === "off" ? "ok" : "bad"}`;
        el.topJamBadge.textContent = String(ev.jammer_mode).toUpperCase();
        el.topJamBadge.className = `status-badge sm ${ev.jammer_mode === "off" ? "ok" : "bad"}`;
        if (typeof ev.direct_link_down === "boolean") {
          directLinkDown = ev.direct_link_down;
          if (el.btnDirectLink) {
            el.btnDirectLink.textContent = directLinkDown ? "RESTORE DIRECT" : "CUT DIRECT LINK";
          }
          updateRelayPathBar(false);
        }
        updateJamEvadeBanner();
        // Sync sliders to backend state unless the user is actively dragging
        if (!draggingInstab && typeof ev.instability === "number") {
          el.sliderInstab.value = String(ev.instability);
          el.valInstab.textContent = Number(ev.instability).toFixed(2);
        }
        if (!draggingBw && typeof ev.bandwidth_pct === "number") {
          el.sliderBw.value = String(ev.bandwidth_pct);
          el.valBw.textContent = `${ev.bandwidth_pct}%`;
        }
        // Sync jam button highlight
        document.querySelectorAll(".btn-jam").forEach((b) => {
          b.classList.toggle("active", b.dataset.jam === ev.jammer_mode);
        });
        if (demoActive) {
          updateDemoCaption(Number(ev.sim_time));
        }
        break;

      case "epoch_changed":
        el.epoch.textContent = String(ev.new);
        addTicker("epoch", tMs, `EPOCH ${ev.old} -> ${ev.new} (cause=${ev.cause})`);
        triggerFlash();
        break;

      case "droplet_sent":
        if (ev.channel >= 0 && ev.channel < 5) {
          chRowEvents[ev.channel].sent += 1;
          activeChannel = ev.channel;
        }
        break;

      case "droplet_dropped":
        if (ev.channel >= 0 && ev.channel < 5) {
          if (ev.reason === "jammed") {
            chRowEvents[ev.channel].jammed += 1;
          } else {
            chRowEvents[ev.channel].loss += 1;
          }
        }
        break;

      case "droplet_accepted":
        if (activeChannel >= 0 && activeChannel < 5) {
          chRowEvents[activeChannel].accepted += 1;
        }
        if (ev.via) {
          updateRelayPathBar(true);
          if (!relayLoggedOnce) {
            relayLoggedOnce = true;
            addTicker("epoch", tMs, `RELAY ACTIVE: droplets delivered via ${ev.via}`);
          }
        }
        break;

      case "droplet_quarantined":
        quarantinedCount += 1;
        el.tickerQ.textContent = String(quarantinedCount);
        addTicker(
          "q",
          tMs,
          `QUARANTINE id=${ev.id} reason=${ev.reason} claimed_epoch=${ev.claimed_epoch}`
        );
        triggerFlash();
        break;

      case "tier1_decoded": {
        if (ev.msg_id && ev.priority) {
          if (el.burstList) {
            el.burstList.classList.remove("hidden");
            const row = document.createElement("div");
            row.className = "burst-item";
            row.innerHTML = `<span class="gold">#${ev.order || "?"} ${ev.priority}</span><span>${tMs} ms (${ev.packets_used} pkts)</span>`;
            el.burstList.appendChild(row);
          }
          addTicker("ok", tMs, `BURST #${ev.order || "?"} ${ev.priority} DECODED (${ev.packets_used} pkts)`);
          break;
        }
        tier1Decoded = true;
        el.t1Status.textContent = "DECODED";
        el.t1Status.className = "status-badge ok sm";
        el.kimoyoState.textContent = "TIER 1 OK";
        el.kimoyoState.className = "status-badge ok";
        let displayPayload = String(ev.payload);
        try {
          const parsed = JSON.parse(displayPayload);
          displayPayload = Object.entries(parsed)
            .map(([k, v]) => `${k.toUpperCase()}: ${v}`)
            .join("\n");
        } catch (_) {
          // keep raw string
        }
        el.t1Payload.textContent = displayPayload;
        el.t1Payload.classList.add("decoded");
        el.t1Packets.textContent = String(ev.packets_used);
        el.t1PctSent.textContent = `${Number(ev.pct_of_sent).toFixed(1)}%`;
        el.t1Time.textContent = `${tMs} ms`;
        tFirstCriticalMs = tMs;
        updateRaceLine();
        addTicker("ok", tMs, `TIER 1 DECODED (${ev.packets_used} pkts)`);
        break;
      }

      case "tier2_progress":
        el.t2Pct.textContent = `${Number(ev.pct).toFixed(1)}%`;
        el.t2Bar.style.width = `${Math.min(100, Number(ev.pct))}%`;
        el.t2Chunks.textContent = `${ev.decoded} / ${ev.total}`;
        if (Array.isArray(ev.pixels) && ev.pixels.length > 0) {
          renderEmblemPixels(ev.pixels);
          el.emblemCaption.textContent = `64×64 GLYPH (${ev.pixels.length} px)`;
        } else {
          el.emblemCaption.textContent = `PROGRESS ONLY (${ev.decoded}/${ev.total})`;
        }
        break;

      case "channel_heatmap":
        if (Array.isArray(ev.weights) && ev.weights.length === 5) {
          channelWeights = ev.weights;
        }
        blacklisted = new Set(Array.isArray(ev.blacklisted) ? ev.blacklisted : []);
        currentBeaconOk = Boolean(ev.beacon_ok);
        if (typeof ev.active_channel === "number") {
          activeChannel = ev.active_channel;
        }
        el.beaconBadge.textContent = currentBeaconOk ? "BCN: OK" : "BCN: LOST";
        el.beaconBadge.className = `status-badge sm ${currentBeaconOk ? "ok" : "warn"}`;
        beaconKilled = !currentBeaconOk;
        el.btnBeacon.textContent = beaconKilled ? "RESTORE BEACON" : "KILL BEACON";
        updateChannelLabels();
        updateJamEvadeBanner();
        break;

      case "baseline_stats": {
        const pct = Number(ev.delivered_pct || 0);
        const elapsedStr = ev.elapsed_s != null ? `${Number(ev.elapsed_s).toFixed(1)}s` : "";
        const doneStr = ev.completion_time_s != null ? `${Number(ev.completion_time_s).toFixed(1)}s` : elapsedStr;
        el.arqPct.textContent = `${pct.toFixed(1)}%`;
        el.arqBar.style.width = `${Math.min(100, pct)}%`;
        el.arqRetrans.textContent = String(ev.retransmits);
        el.arqAcksLost.textContent = String(ev.acks_lost);

        if (ev.stalled) {
          el.arqState.textContent = elapsedStr ? `STALLED @ ${elapsedStr}` : "STALLED";
          el.arqState.className = "status-badge bad";
          lastArqSummary = elapsedStr ? `stalled @ ${elapsedStr}` : "stalled";
          el.arqReason.classList.add("stalled");
          el.arqReason.textContent =
            !currentBeaconOk
              ? "Return beacon lost — ACKs cannot reach sender. Backoff maxed out."
              : `ACKs starved by channel loss (${ev.acks_lost} lost). Retransmitting with exponential backoff.`;
        } else if (pct >= 100) {
          el.arqState.textContent = doneStr ? `DONE @ ${doneStr}` : "COMPLETE";
          el.arqState.className = "status-badge ok";
          lastArqSummary = doneStr ? `finished at ${doneStr}` : "finished";
          el.arqReason.classList.remove("stalled");
          el.arqReason.textContent = `All stop-and-wait ARQ frames acknowledged${doneStr ? ` in ${doneStr}` : ""}.`;
        } else if (Number(ev.retransmits) > 0) {
          el.arqState.textContent = elapsedStr ? `DEGRADED (${elapsedStr})` : "DEGRADED";
          el.arqState.className = "status-badge warn";
          lastArqSummary = `degraded (${pct.toFixed(1)}% @ ${elapsedStr || "live"})`;
          el.arqReason.classList.remove("stalled");
          el.arqReason.textContent = `Experiencing retransmits (${ev.retransmits}) and ACK loss (${ev.acks_lost}).`;
        } else {
          el.arqState.textContent = "ACTIVE";
          el.arqState.className = "status-badge ok";
          lastArqSummary = `active (${pct.toFixed(1)}%)`;
          el.arqReason.classList.remove("stalled");
          el.arqReason.textContent = "Bidirectional stop-and-wait ARQ path healthy.";
        }
        updateRaceLine();

        if (ev.selective_repeat && typeof ev.selective_repeat === "object") {
          const sr = ev.selective_repeat;
          const spct = Number(sr.delivered_pct || 0);
          const sTime = sr.completion_time_s != null
            ? `${Number(sr.completion_time_s).toFixed(1)}s`
            : sr.elapsed_s != null ? `${Number(sr.elapsed_s).toFixed(1)}s` : "";
          el.srPct.textContent = `${spct.toFixed(1)}%`;
          el.srBar.style.width = `${Math.min(100, spct)}%`;
          el.srState.textContent = sr.stalled
            ? `STALLED${sTime ? " " + sTime : ""}`
            : spct >= 100 ? `DONE${sTime ? " " + sTime : ""}` : "ACTIVE";
          el.srState.className = `status-badge sm ${sr.stalled ? "bad" : spct >= 100 ? "ok" : "warn"}`;
        }

        if (ev.repetition && typeof ev.repetition === "object") {
          const rpct = Number(ev.repetition.delivered_pct || 0);
          const rGaps = Number(ev.repetition.gap_count || 0);
          const rTime = ev.repetition.completion_time_s != null ? ` ${Number(ev.repetition.completion_time_s).toFixed(1)}s` : "";
          el.repPct.textContent = `${rpct.toFixed(1)}%`;
          el.repBar.style.width = `${Math.min(100, rpct)}%`;
          el.repState.textContent = ev.repetition.stalled
            ? `GAPS (${rGaps})`
            : rpct >= 100 ? `DONE${rTime}` : "ACTIVE";
          el.repState.className = `status-badge sm ${ev.repetition.stalled ? "bad" : rpct >= 100 ? "ok" : "warn"}`;
        }
        break;
      }

      case "stats":
        el.statSent.textContent = String(ev.sent);
        el.statLost.textContent = String(ev.lost);
        el.statQuarantined.textContent = String(ev.quarantined);
        el.statOverhead.textContent = `${Number(ev.overhead_pct || 0).toFixed(1)}%`;
        el.statTFirst.textContent =
          ev.t_first_critical_ms != null ? `${ev.t_first_critical_ms} ms` : "—";
        if (!tier1Decoded) {
          el.kimoyoState.textContent = "TRANSMITTING";
          el.kimoyoState.className = "status-badge warn";
        }
        break;

      case "threat_classification":
        el.shuriLabel.textContent = String(ev.label);
        el.shuriConf.textContent = `${(Number(ev.confidence || 0) * 100).toFixed(0)}%`;
        el.shuriCm.textContent = `CM: ${ev.countermeasure || "none"}`;
        if (el.shuriState) {
          const isStale = Boolean(ev.stale) || ev.label_state === "STALE";
          el.shuriState.textContent = isStale ? "STALE" : "LIVE";
          el.shuriState.className = `status-badge sm ${isStale ? "warn" : "ok"}`;
        }
        renderShuriProbs(ev.probs || {});
        break;

      case "node_added":
        if (Array.isArray(ev.relay_path)) {
          relayPath = ev.relay_path;
          nodesCount = ev.relay_path.length;
        } else {
          nodesCount += 1;
        }
        el.nodes.textContent = String(nodesCount);
        updateRelayPathBar(false);
        addTicker(
          "epoch",
          tMs,
          `NODE ADDED ${ev.node_id} path=${relayPath.join("->")}`
        );
        break;

      case "retrain_done":
        addTicker(
          "ok",
          tMs,
          `RETRAIN DONE attack=${ev.attack} acc=${(Number(ev.accuracy || 0) * 100).toFixed(1)}% classes=${Array.isArray(ev.classes) ? ev.classes.join(",") : ""}`
        );
        showFeedback(`RETRAINED: ${ev.attack}`);
        break;

      default:
        // Unknown event types ignored safely per contract.
        break;
    }
  }

  function renderShuriProbs(probs) {
    el.shuriProbs.innerHTML = "";
    const entries = Object.entries(probs).sort((a, b) => Number(b[1]) - Number(a[1]));
    for (const [name, p] of entries) {
      const pct = Math.max(0, Math.min(100, Number(p) * 100));
      const row = document.createElement("div");
      row.className = "prob-row";

      const n = document.createElement("span");
      n.className = "prob-name";
      n.textContent = name;

      const tr = document.createElement("div");
      tr.className = "prob-track";
      const fill = document.createElement("div");
      fill.className = "prob-fill";
      fill.style.width = `${pct.toFixed(1)}%`;
      tr.appendChild(fill);

      const pv = document.createElement("span");
      pv.className = "prob-pct";
      pv.textContent = `${pct.toFixed(0)}%`;

      row.appendChild(n);
      row.appendChild(tr);
      row.appendChild(pv);
      el.shuriProbs.appendChild(row);
    }
  }

  // Waterfall rendering loop (real backend events only)
  function pushWaterfallRow() {
    const snap = [];
    for (let ch = 0; ch < 5; ch++) {
      const b = chRowEvents[ch];
      snap.push({
        sent: b.sent,
        loss: b.loss,
        jammed: b.jammed,
        accepted: b.accepted,
        active: ch === activeChannel,
        blacklisted: blacklisted.has(ch),
        weight: channelWeights[ch] || 0,
      });
      b.sent = 0;
      b.loss = 0;
      b.jammed = 0;
      b.accepted = 0;
    }
    wfRows.unshift(snap);
    const maxRows = Math.ceil(el.wfCanvas.height / WF_ROW_H);
    if (wfRows.length > maxRows) wfRows.pop();
  }

  function drawWaterfall(ts) {
    if (connected && ts - lastWfPush >= 90) {
      lastWfPush = ts;
      pushWaterfallRow();
    }

    const w = el.wfCanvas.width;
    const h = el.wfCanvas.height;
    const laneW = w / 5;

    wfCtx.fillStyle = "#09090b";
    wfCtx.fillRect(0, 0, w, h);

    for (let r = 0; r < wfRows.length; r++) {
      const y = r * WF_ROW_H;
      const row = wfRows[r];
      for (let ch = 0; ch < 5; ch++) {
        const cell = row[ch];
        const x = ch * laneW;
        if (cell.jammed > 0) {
          wfCtx.fillStyle = "#ff334b";
          wfCtx.fillRect(x + 2, y, laneW - 4, WF_ROW_H - 1);
        } else if (cell.blacklisted) {
          wfCtx.fillStyle = "#3a1016";
          wfCtx.fillRect(x + 2, y, laneW - 4, WF_ROW_H - 1);
        } else if (cell.accepted > 0) {
          wfCtx.fillStyle = "#00e676";
          wfCtx.fillRect(x + 4, y, laneW - 8, WF_ROW_H - 1);
        } else if (cell.loss > 0) {
          wfCtx.fillStyle = "#52525b";
          wfCtx.fillRect(x + 6, y, laneW - 12, WF_ROW_H - 1);
        }
        if (cell.active) {
          wfCtx.fillStyle = "#e5a93c";
          wfCtx.fillRect(x + laneW * 0.42, y, laneW * 0.16, WF_ROW_H - 1);
        }
      }
    }

    // Lane dividers
    wfCtx.strokeStyle = "#27272a";
    wfCtx.lineWidth = 1;
    for (let ch = 1; ch < 5; ch++) {
      const x = Math.round(ch * laneW) + 0.5;
      wfCtx.beginPath();
      wfCtx.moveTo(x, 0);
      wfCtx.lineTo(x, h);
      wfCtx.stroke();
    }

    rafId = window.requestAnimationFrame(drawWaterfall);
  }

  // WebSocket lifecycle
  function connect() {
    if (reconnectTimer) {
      window.clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    try {
      ws = new WebSocket(WS_URL);
    } catch (_) {
      resetDisplaysForDisconnect();
      scheduleReconnect();
      return;
    }

    ws.onopen = () => {
      connected = true;
      el.wsStatus.textContent = "CONNECTED";
      el.wsStatus.className = "status-badge connected";
      const params = new URLSearchParams(window.location.search);
      if (params.get("demo") === "1" && !demoUrlStarted) {
        demoUrlStarted = true;
        demoActive = true;
        sendControl({ type: "start_demo" });
        setCaption("Starting scripted 90-second auto-demo...");
      }
    };

    ws.onmessage = (msg) => {
      let data;
      try {
        data = JSON.parse(msg.data);
      } catch (_) {
        return;
      }
      if (Array.isArray(data)) {
        for (let i = 0; i < data.length; i++) {
          handleEvent(data[i]);
        }
      } else {
        handleEvent(data);
      }
    };

    ws.onclose = () => {
      connected = false;
      resetDisplaysForDisconnect();
      scheduleReconnect();
    };

    ws.onerror = () => {
      // onclose will trigger reconnect
    };
  }

  function scheduleReconnect() {
    if (reconnectTimer) return;
    reconnectTimer = window.setTimeout(() => {
      reconnectTimer = null;
      connect();
    }, 1500);
  }

  // DOOMSDAY macro (frontend only: 3 real operations)
  async function runDoomsdayMacro() {
    if (!connected) {
      showFeedback("DOOMSDAY FAILED: DISCONNECTED");
      return;
    }
    el.btnDoomsday.disabled = true;
    const sleep = (ms) => new Promise((r) => window.setTimeout(r, ms));
    try {
      setCaption("DOOMSDAY MACRO [1/3]: set_instability -> 0.75");
      if (!sendControl({ type: "set_instability", value: 0.75 })) {
        throw new Error("step 1 send failed");
      }
      el.sliderInstab.value = "0.75";
      el.valInstab.textContent = "0.75";
      await sleep(300);

      setCaption("DOOMSDAY MACRO [2/3]: jam -> camp");
      if (!sendControl({ type: "jam", mode: "camp" })) {
        throw new Error("step 2 send failed");
      }
      await sleep(300);

      setCaption("DOOMSDAY MACRO [3/3]: inject_forged -> 5");
      if (!sendControl({ type: "inject_forged", count: 5 })) {
        throw new Error("step 3 send failed");
      }
      showFeedback("DOOMSDAY MACRO COMPLETE");
      window.setTimeout(() => {
        if (!demoActive) setCaption("");
      }, 3500);
    } catch (err) {
      setCaption(`DOOMSDAY MACRO FAILED: ${err.message}`);
      showFeedback("MACRO FAILED");
    } finally {
      el.btnDoomsday.disabled = false;
    }
  }

  // Bind controls
  el.sliderInstab.addEventListener("pointerdown", () => { draggingInstab = true; });
  el.sliderInstab.addEventListener("pointerup", () => { draggingInstab = false; });
  el.sliderInstab.addEventListener("pointercancel", () => { draggingInstab = false; });
  el.sliderInstab.addEventListener("input", () => {
    const v = Number(el.sliderInstab.value);
    el.valInstab.textContent = v.toFixed(2);
    sendControl({ type: "set_instability", value: v });
  });

  el.sliderBw.addEventListener("pointerdown", () => { draggingBw = true; });
  el.sliderBw.addEventListener("pointerup", () => { draggingBw = false; });
  el.sliderBw.addEventListener("pointercancel", () => { draggingBw = false; });
  el.sliderBw.addEventListener("input", () => {
    const pct = Number(el.sliderBw.value);
    el.valBw.textContent = `${pct}%`;
    sendControl({ type: "set_bandwidth", pct });
  });

  document.querySelectorAll(".btn-jam").forEach((btn) => {
    btn.addEventListener("click", () => {
      const mode = btn.dataset.jam;
      if (sendControl({ type: "jam", mode })) {
        showFeedback(`JAM: ${mode.toUpperCase()}`);
      }
    });
  });

  el.btnForged.addEventListener("click", () => {
    if (sendControl({ type: "inject_forged", count: 5 })) {
      showFeedback("INJECTED 5 FORGED");
    }
  });

  // Two-step confirm for Leak Key
  el.btnLeak.addEventListener("click", () => {
    if (!el.btnLeak.classList.contains("confirming")) {
      el.btnLeak.classList.add("confirming");
      el.btnLeak.textContent = "CONFIRM LEAK?";
      if (leakConfirmTimer) window.clearTimeout(leakConfirmTimer);
      leakConfirmTimer = window.setTimeout(() => {
        el.btnLeak.classList.remove("confirming");
        el.btnLeak.textContent = "LEAK KEY";
      }, 3000);
      return;
    }
    el.btnLeak.classList.remove("confirming");
    el.btnLeak.textContent = "LEAK KEY";
    if (leakConfirmTimer) window.clearTimeout(leakConfirmTimer);
    if (sendControl({ type: "leak_key" })) {
      showFeedback("KEY LEAKED");
    }
  });

  el.btnRotate.addEventListener("click", () => {
    if (sendControl({ type: "rotate_epoch" })) {
      showFeedback("ROTATE EPOCH");
    }
  });

  el.btnBeacon.addEventListener("click", () => {
    const nextKill = !beaconKilled;
    if (sendControl({ type: "kill_beacon", on: nextKill })) {
      showFeedback(nextKill ? "BEACON KILLED" : "BEACON RESTORED");
    }
  });

  el.btnAddNode.addEventListener("click", () => {
    if (sendControl({ type: "add_node" })) {
      showFeedback("NODE ADDED");
    }
  });

  if (el.btnDirectLink) {
    el.btnDirectLink.addEventListener("click", () => {
      const nextDown = !directLinkDown;
      if (sendControl({ type: "set_direct_link", down: nextDown })) {
        showFeedback(nextDown ? "DIRECT LINK CUT" : "DIRECT LINK RESTORED");
      }
    });
  }

  if (el.btnBurst) {
    el.btnBurst.addEventListener("click", () => {
      if (sendControl({ type: "send_burst" })) {
        showFeedback("BURST QUEUED: MEDICAL > LOGISTICS > STATUS");
      }
    });
  }

  if (el.btnBlackout) {
    el.btnBlackout.addEventListener("click", () => {
      sensorBlackoutOn = !sensorBlackoutOn;
      if (sendControl({ type: "set_sensor_blackout", on: sensorBlackoutOn })) {
        el.btnBlackout.textContent = sensorBlackoutOn ? "RESTORE SENSORS" : "SENSOR BLACKOUT";
        showFeedback(sensorBlackoutOn ? "SENSOR BLACKOUT ON" : "SENSORS RESTORED");
      }
    });
  }

  if (el.btnRestoreMl) {
    el.btnRestoreMl.addEventListener("click", () => {
      if (sendControl({ type: "restore_baseline" })) {
        showFeedback("BASELINE MODEL RESTORED");
      }
    });
  }

  el.btnReroll.addEventListener("click", () => {
    demoActive = false;
    setCaption("");
    if (sendControl({ type: "reroll" })) {
      showFeedback("SEED REROLLED");
    }
  });

  el.btnRetrain.addEventListener("click", () => {
    const attack = (el.retrainInput.value || "").trim() || "burst_spoof";
    if (sendControl({ type: "retrain", attack })) {
      showFeedback(`RETRAINING: ${attack}`);
    }
  });

  el.btnReset.addEventListener("click", () => {
    demoActive = false;
    setCaption("");
    el.sliderInstab.value = "0.25";
    el.valInstab.textContent = "0.25";
    el.sliderBw.value = "100";
    el.valBw.textContent = "100%";
    if (sendControl({ type: "reset" })) {
      showFeedback("RESET TO DEFAULTS");
    }
  });

  el.btnClearLog.addEventListener("click", () => {
    el.ticker.innerHTML = "";
  });

  el.btnDemo.addEventListener("click", () => {
    demoActive = true;
    setCaption("Starting scripted 90-second auto-demo...");
    sendControl({ type: "start_demo" });
  });

  el.btnDoomsday.addEventListener("click", runDoomsdayMacro);

  async function loadMeasureResults() {
    try {
      const resp = await fetch("/api/measure");
      if (!resp.ok) {
        el.resultsGrid.textContent = "Run `python -m tests.measure` to generate tests/measure_results.json.";
        return;
      }
      const r = await resp.json();
      const cells = [
        ["AVG LOSS", `${r.avg_channel_loss_pct}%`],
        ["TIER 1 DECODED", `${r.tier1_decoded_seeds}/${r.num_seeds}`],
        ["T1 PKTS (MED/P95)", `${r.tier1_packets_median} / ${r.tier1_packets_p95}`],
        ["T1 FIRST MS (MED)", `${r.t_first_critical_ms_median} ms`],
        ["TIER 2 OVERHEAD", `${r.tier2_overhead_pct_median}%`],
        ["STOP-WAIT ARQ STALL", `${r.arq_stall_rate_pct}%`],
        ["STOP-WAIT ARQ DELIV", `${r.arq_delivered_pct_median}%`],
        ["SEL-REPEAT ARQ STALL", `${r.selective_repeat_stall_rate_pct ?? "—"}%`],
        ["REP x3 GAP RATE", `${r.repetition_x3_gap_rate_pct}%`],
        ["ML ACC (HELD-OUT)", r.ml && r.ml.accuracy != null ? `${(r.ml.accuracy * 100).toFixed(2)}%` : "—"],
      ];
      el.resultsGrid.innerHTML = "";
      for (const [label, val] of cells) {
        const div = document.createElement("div");
        div.className = "res-cell";
        const l = document.createElement("span");
        l.className = "res-label";
        l.textContent = label;
        const v = document.createElement("span");
        v.className = "res-val";
        v.textContent = String(val);
        div.appendChild(l);
        div.appendChild(v);
        el.resultsGrid.appendChild(div);
      }
    } catch (_) {
      el.resultsGrid.textContent = "Could not load /api/measure.";
    }
  }

  if (el.btnRefreshResults) {
    el.btnRefreshResults.addEventListener("click", loadMeasureResults);
  }

  // Boot
  clearEmblem();
  resetDisplaysForDisconnect();
  loadMeasureResults();
  connect();
  rafId = window.requestAnimationFrame(drawWaterfall);

  window.addEventListener("beforeunload", () => {
    if (rafId !== null) window.cancelAnimationFrame(rafId);
    if (ws) ws.close();
  });
})();
