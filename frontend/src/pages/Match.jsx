import React, { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { getJSON, lastFirst } from "../api.js";

// The match viewer: replays a stored match on a 2D pitch. The engine keeps events by minute (chances, shots, cards,
// corners...), not positions, so the movement between them is made up here: the side with the ball works it
// forward, the shape follows the ball, and each event gets its own little scene (a shot flies at goal, a corner is
// swung in). Same match id, same pictures: the made-up parts come from a generator seeded with the id.

const W = 105, H = 68;
const SHOTS = new Set(["goal", "save", "miss", "block", "post", "pen_miss"]);
const ICON = { goal: "⚽", yellow: "🟨", red: "🟥", second_yellow: "🟥", sub: "⇄", injury: "✚", penalty: "!", pen_miss: "✗", save: "🧤", post: "┃", chance: "»", corner: "⚑", offside: "⚐", foul: "✋", miss: "↗", block: "⛔" };

function rng(seed) {
  let a = seed >>> 0;
  return () => { a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const surname = (n) => n.split(" ").slice(-1)[0];

function hexDist(a, b) {
  const p = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const [x, y] = [p(a), p(b)];
  return Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2]);
}

// a side's own view: attacking left to right on x (0 own goal line .. 105), y across
function toPitch(side, x, y) { return side === 0 ? [x, y] : [W - x, H - y]; }

function buildTimeline(m) {
  const r = rng(m.id * 7919 + 13);
  const poss = (m.home.stats.possession || 50) / 100;
  const spots = [m.home.spots, m.away.spots];
  const byId = {};
  spots.forEach((ss, side) => ss.forEach((s) => { byId[s.id] = { side, s }; }));
  const beats = [];
  const evAt = {};
  m.events.forEach((e, i) => { (evAt[e.minute] = evAt[e.minute] || []).push({ ...e, i }); });
  const end = m.minutes || 90;
  const push = (b) => beats.push({ dur: 700, ...b });
  // ball spot in a side's attacking view -> pitch
  const ballAt = (side, x, y) => toPitch(side, x, y);
  const nearest = (side, bx, by) => {  // in pitch coords
    let best = null, d = 1e9;
    spots[side].forEach((s) => {
      if (s.group === "GK") return;
      const [px, py] = basePos(side, s, bx, by, true);
      const dd = Math.hypot(px - bx, py - by);
      if (dd < d) { d = dd; best = s.id; }
    });
    return best;
  };
  let lastSide = 0;
  push({ minute: 0, side: 0, ball: [W / 2, H / 2], carrier: null, text: "Kick off", banner: "Kick off", dur: 1400 });
  for (let min = 1; min <= end; min++) {
    if (min === 46) push({ minute: 45, side: 1, ball: [W / 2, H / 2], carrier: null, banner: "Half time", text: "Half time", dur: 2200, ht: true });
    const evs = evAt[min] || [];
    if (!evs.length) {
      for (let k = 0; k < 2; k++) {
        const side = r() < (side0Bias(lastSide, poss, r)) ? 0 : 1;
        lastSide = side;
        const [bx, by] = ballAt(side, 25 + r() * 55, 8 + r() * 52);
        push({ minute: min, side, ball: [bx, by], carrier: nearest(side, bx, by) });
      }
      continue;
    }
    for (const e of evs) {
      const side = e.side ?? 0, who = byId[e.player]?.s?.id;
      lastSide = side;
      const yLane = 14 + r() * 40;
      const build = (x, y, extra) => { const [bx, by] = ballAt(side, x, y); push({ minute: min, side, ball: [bx, by], carrier: extra?.carrier ?? nearest(side, bx, by), ...extra }); };
      if (SHOTS.has(e.type) || e.type === "chance") {
        if (!beats.length || beats[beats.length - 1].minute !== min || e.type === "chance") build(68, yLane);
        if (e.type === "chance") { build(86, 26 + r() * 16, { carrier: who, text: e.text, reveal: e.i, dur: 900 }); continue; }
        const sy = 24 + r() * 20;
        build(87 + r() * 4, sy, { carrier: who, dur: 650 });
        const gy = 31 + r() * 6;
        if (e.type === "goal") {
          const [bx, by] = ballAt(side, 104.2, gy);
          push({ minute: min, side, ball: [bx, by], carrier: null, flash: "GOAL", banner: e.text, text: e.text, reveal: e.i, goal: side, dur: 2800, fast: true });
          push({ minute: min, side: 1 - side, ball: [W / 2, H / 2], carrier: null, dur: 900 });
        } else if (e.type === "save" || e.type === "pen_miss") {
          const [bx, by] = ballAt(side, 102.5, gy);
          push({ minute: min, side, ball: [bx, by], carrier: null, keeper: 1 - side, text: e.text, banner: e.text, reveal: e.i, dur: 1200, fast: true });
        } else if (e.type === "post") {
          const [bx, by] = ballAt(side, 104.5, r() < 0.5 ? 30.3 : 37.7);
          push({ minute: min, side, ball: [bx, by], carrier: null, text: e.text, banner: e.text, reveal: e.i, dur: 1200, fast: true });
        } else if (e.type === "block") {
          const [bx, by] = ballAt(side, 93, sy + (r() - 0.5) * 4);
          push({ minute: min, side: 1 - side, ball: [bx, by], carrier: nearest(1 - side, bx, by), text: e.text, reveal: e.i, dur: 1000, fast: true });
        } else {  // miss
          const [bx, by] = ballAt(side, 107, r() < 0.5 ? 26 - r() * 6 : 42 + r() * 6);
          push({ minute: min, side, ball: [bx, by], carrier: null, text: e.text, banner: e.text, reveal: e.i, dur: 1200, fast: true });
        }
      } else if (e.type === "corner") {
        const top = r() < 0.5;
        const [cx, cy] = ballAt(side, 104.5, top ? 0.5 : 67.5);
        push({ minute: min, side, ball: [cx, cy], carrier: nearest(side, cx, cy), text: e.text, reveal: e.i, dur: 1000, corner: true });
        build(95, 30 + r() * 8, { dur: 800, fast: true, corner: true });
      } else if (e.type === "penalty") {
        build(88, 34, { carrier: who, text: e.text, banner: e.text, reveal: e.i, dur: 1600, flash: "PENALTY" });
        const [px, py] = ballAt(side, 94, 34);
        push({ minute: min, side, ball: [px, py], carrier: who, dur: 1000, setpiece: true });
      } else if (e.type === "offside") {
        build(84, yLane, { carrier: who, text: e.text, reveal: e.i, dur: 1000, flag: true });
      } else if (["foul", "yellow", "red", "second_yellow"].includes(e.type)) {
        // the fouling player's side is e.side; the ball sits where it happened, in the fouler's half or midfield
        const spot = byId[e.player];
        const [bx, by] = ballAt(side, 30 + r() * 35, 8 + r() * 52);
        push({ minute: min, side: 1 - side, ball: [bx, by], carrier: nearest(1 - side, bx, by), text: e.text, reveal: e.i,
          card: e.type === "foul" ? null : (e.type === "yellow" ? "yellow" : "red"), cardFor: spot?.s?.id, dur: e.type === "foul" ? 900 : 1600,
          banner: e.type === "foul" ? null : e.text });
      } else {  // sub, injury, anything else: a pause with the news
        push({ minute: min, side, ball: beats[beats.length - 1].ball, carrier: null, text: e.text, banner: e.text, reveal: e.i, dur: 1400 });
      }
    }
  }
  push({ minute: end, side: 0, ball: [W / 2, H / 2], carrier: null, banner: "Full time", text: "Full time", dur: 1500, ft: true });
  return beats;
}

function side0Bias(last, poss, r) {
  // possession comes in spells: keep the ball more often than not, weighted by the match possession
  const keep = 0.62;
  return last === 0 ? 1 - (1 - keep) * 2 * (1 - poss) : (1 - keep) * 2 * poss;
}

// where a player stands: his formation spot, the whole shape pushed toward the ball and squeezed across to it
function basePos(side, s, bx, by, inPoss) {
  const [obx, oby] = side === 0 ? [bx, by] : [W - bx, H - by];  // ball in this side's view
  const gk = s.group === "GK";
  const homeX = gk ? 4 : 10 + s.y * 0.42;
  const shift = gk ? clamp((obx - 52) * 0.08, -2, 9) : clamp((obx - 45) * 0.55, -10, 38) + (inPoss ? 5 : -4);
  let x = clamp(homeX + shift, gk ? 1.5 : 4, gk ? 16 : W - 6);
  let y = (s.x / 100) * (H - 8) + 4;
  y = gk ? H / 2 + (oby - H / 2) * 0.12 : y + (oby - y) * (inPoss ? 0.12 : 0.22);
  return toPitch(side, x, y);
}

function useTimeline(m) {
  return useMemo(() => (m ? buildTimeline(m) : []), [m]);
}

export default function Match({ id }) {
  const [m, setM] = useState(null);
  const [err, setErr] = useState(null);
  const [idx, setIdx] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(() => +(localStorageGet("matchSpeed") || 1));
  const [key, setKey] = useState(false);  // key moments only
  const [tab, setTab] = useState("events");
  const [started, setStarted] = useState(false);
  useEffect(() => { getJSON(`/api/match/${id}`).then(setM).catch((e) => setErr(e.status || String(e))); }, [id]);
  useEffect(() => { if (m) document.title = `${m.home.name} v ${m.away.name} · Fussball`; }, [m]);
  useEffect(() => {  // remember it was seen, so the portal stops offering it
    if (!started || !m) return;
    try { const w = JSON.parse(localStorage.getItem("watched") || "[]"); if (!w.includes(m.id)) localStorage.setItem("watched", JSON.stringify([...w, m.id].slice(-50))); } catch (e) { /* private mode */ }
  }, [started, m]);
  const all = useTimeline(m);
  const beats = useMemo(() => (key ? all.filter((b, i) => b.reveal != null || b.banner || b.flash || b.ht || b.ft || i === 0 || (all[i + 1] && all[i + 1].reveal != null && all[i + 1].minute === b.minute)) : all), [all, key]);
  const at = Math.min(idx, Math.max(0, beats.length - 1));
  const beat = beats[at];

  useEffect(() => {
    if (!playing || !beat) return;
    if (at >= beats.length - 1) { setPlaying(false); return; }
    const t = setTimeout(() => setIdx((i) => i + 1), beat.dur / speed);
    return () => clearTimeout(t);
  }, [playing, at, beats, speed]);
  useEffect(() => { localStorageSet("matchSpeed", speed); }, [speed]);

  const revealed = useMemo(() => {
    if (!m || !beat) return { upto: -1, score: [0, 0] };
    let upto = -1;
    for (let i = 0; i <= at; i++) if (beats[i].reveal != null) upto = Math.max(upto, beats[i].reveal);
    if (beat.ft) upto = m.events.length - 1;
    const score = [0, 0];
    m.events.forEach((e, i) => { if (i <= upto && e.type === "goal") score[e.side]++; });
    return { upto, score };
  }, [m, beats, at, beat]);

  // who is on the pitch now: substitutes take the place of the man they replace, a sent-off player leaves it
  const onPitch = useMemo(() => {
    if (!m) return [[], []];
    const sides = [m.home.spots.map((s) => ({ ...s })), m.away.spots.map((s) => ({ ...s }))];
    const byPid = Object.fromEntries([...m.home.players, ...m.away.players].map((p) => [p.id, p]));
    m.events.forEach((e, i) => {
      if (i > revealed.upto) return;
      const side = sides[e.side] || [];
      if (e.type === "sub") { const s = side.find((x) => x.id === e.off); if (s) { s.id = e.player; s.name = byPid[e.player]?.name || s.name; s.foot = byPid[e.player]?.foot; } }
      if (e.type === "red") { const j = side.findIndex((x) => x.id === e.player); if (j >= 0) side.splice(j, 1); }
    });
    return sides;
  }, [m, revealed.upto]);

  if (err) return <div className="tile"><h3>Match not found</h3><p className="muted">{String(err)}</p></div>;
  if (!m || !beat) return <div className="loading"><i /><i /><i /></div>;
  if (m.forfeit) return (  // nobody played: there is nothing to replay
    <div className="match"><div className="scorebar">
      <Link to={`/w/${m.seed}/club/${m.home.id}`} className="sb-team home">{m.home.name}</Link>
      <div className="sb-score"><b>{m.home.goals}</b><span>-</span><b>{m.away.goals}</b></div>
      <Link to={`/w/${m.seed}/club/${m.away.id}`} className="sb-team away">{m.away.name}</Link>
      <div className="sb-clock">FT</div></div>
      <div className="tile"><h3>Match awarded</h3><p>{m.events[0]?.text}</p><p className="muted">{m.kind} · {m.when}</p></div></div>);
  const done = at >= beats.length - 1;
  const ratingOf = Object.fromEntries([...m.home.players, ...m.away.players].map((p) => [p.id, p.rating]));
  const homeKit = m.home.colours[0];
  const awayKit = hexDist(m.home.colours[0], m.away.colours[0]) < 90 ? m.away.colours[1] : m.away.colours[0];
  const kits = [{ fill: homeKit, ring: m.home.colours[1] }, { fill: awayKit, ring: awayKit === m.away.colours[0] ? m.away.colours[1] : m.away.colours[0] }];
  const dur = (beat.fast ? beat.dur * 0.55 : beat.dur) / speed;
  const shown = m.events.map((e, i) => ({ ...e, i })).filter((e) => e.i <= revealed.upto);
  const live = liveStats(m, shown, beats.slice(0, at + 1), done);
  const clock = beat.ft ? "FT" : beat.ht ? "HT" : `${beat.minute}'`;

  return (
    <div className="match">
      <div className="scorebar">
        <Link to={`/w/${m.seed}/club/${m.home.id}`} className="sb-team home"><span className="sb-kit" style={{ background: kits[0].fill, borderColor: kits[0].ring }} />{m.home.name}</Link>
        <div className="sb-score"><b>{revealed.score[0]}</b><span>-</span><b>{revealed.score[1]}</b></div>
        <Link to={`/w/${m.seed}/club/${m.away.id}`} className="sb-team away">{m.away.name}<span className="sb-kit" style={{ background: kits[1].fill, borderColor: kits[1].ring }} /></Link>
        <div className="sb-clock">{clock}</div>
        <div className="sb-ctrl">
          <button className="ghost sq" onClick={() => { setStarted(true); if (done) setIdx(0); setPlaying(!playing || done); }} aria-label={playing ? "Pause" : "Play"}>{playing ? "❚❚" : "▶"}</button>
          <select value={speed} onChange={(e) => setSpeed(+e.target.value)} aria-label="Speed">
            {[0.5, 1, 2, 4, 8].map((s) => <option key={s} value={s}>{s}x</option>)}</select>
          <label className="chk"><input type="checkbox" checked={key} onChange={(e) => { setKey(e.target.checked); setIdx(0); }} /> Key moments</label>
          <button className="ghost" onClick={() => { setStarted(true); setPlaying(false); setIdx(beats.length - 1); }}>End</button>
        </div>
      </div>
      <div className="match-grid">
        <aside className="m-side m-left tile">
          <h4>{m.home.name} <span className="muted">{m.home.formation}</span></h4>
          <MiniShape spots={m.home.spots} kit={kits[0]} />
          <h4>{m.away.name} <span className="muted">{m.away.formation}</span></h4>
          <MiniShape spots={m.away.spots} kit={kits[1]} />
        </aside>

        <section className="pitch-wrap tile">
          <div className="pitch-meta"><span>{m.kind} · {m.when}{m.derby ? " · derby" : ""}</span><span>{m.weather === "rain" ? "🌧 rain" : "☀ dry"}{m.attendance ? ` · ${m.attendance.toLocaleString()} watching` : ""}</span></div>
          <div className="pitch-box">
            <svg viewBox={`-3 -3 ${W + 6} ${H + 6}`} className={"pitch" + (m.weather === "rain" ? " rain" : "")}>
              <defs>
                <pattern id="mow" width="10.5" height={H} patternUnits="userSpaceOnUse"><rect width="5.25" height={H} fill="#2b7a47" /><rect x="5.25" width="5.25" height={H} fill="#277143" /></pattern>
              </defs>
              <rect x="-3" y="-3" width={W + 6} height={H + 6} fill="#22663b" />
              <rect x="0" y="0" width={W} height={H} fill="url(#mow)" />
              <g fill="none" stroke="#e9f3e8" strokeWidth="0.35" opacity="0.85">
                <rect x="0" y="0" width={W} height={H} /><line x1={W / 2} y1="0" x2={W / 2} y2={H} /><circle cx={W / 2} cy={H / 2} r="9.15" />
                <rect x="0" y={H / 2 - 20.16} width="16.5" height="40.32" /><rect x={W - 16.5} y={H / 2 - 20.16} width="16.5" height="40.32" />
                <rect x="0" y={H / 2 - 9.16} width="5.5" height="18.32" /><rect x={W - 5.5} y={H / 2 - 9.16} width="5.5" height="18.32" />
                <path d={`M16.5 ${H / 2 - 7.3} A9.15 9.15 0 0 1 16.5 ${H / 2 + 7.3}`} /><path d={`M${W - 16.5} ${H / 2 - 7.3} A9.15 9.15 0 0 0 ${W - 16.5} ${H / 2 + 7.3}`} />
                <rect x="-1.6" y={H / 2 - 3.66} width="1.6" height="7.32" /><rect x={W} y={H / 2 - 3.66} width="1.6" height="7.32" />
              </g>
              <circle cx={W / 2} cy={H / 2} r="0.4" fill="#e9f3e8" /><circle cx="11" cy={H / 2} r="0.35" fill="#e9f3e8" /><circle cx={W - 11} cy={H / 2} r="0.35" fill="#e9f3e8" />
              {[0, 1].map((side) => onPitch[side].map((s) => {
                const inPoss = beat.side === side;
                let [x, y] = basePos(side, s, beat.ball[0], beat.ball[1], inPoss);
                const j = rng(at * 131 + s.num * 17 + side * 7);
                x += (j() - 0.5) * 2; y += (j() - 0.5) * 2;
                if (beat.carrier === s.id) { x = beat.ball[0] - (side === 0 ? 1.2 : -1.2); y = beat.ball[1] + 0.6; }
                if (beat.keeper === side && s.group === "GK") { x = beat.ball[0] + (side === 0 ? 0.8 : -0.8); y = beat.ball[1]; }
                const gk = s.group === "GK";
                const fill = gk ? (side === 0 ? "#e8d33f" : "#58c7e0") : kits[side].fill;
                return (
                  <g key={side + "-" + s.key} className="pl" style={{ transform: `translate(${x}px, ${y}px)`, transitionDuration: dur + "ms" }}>
                    <circle r="2.2" fill={fill} stroke={gk ? "#111" : kits[side].ring} strokeWidth="0.45" />
                    <text y="0.75" className="num" fill={textOn(fill)}>{s.num}</text>
                    <text y="4.6" className="nm">{surname(s.name)}{s.foot && s.foot !== "right" ? <tspan className="ft"> {s.foot[0].toUpperCase()}</tspan> : null}</text>
                    {done && ratingOf[s.id] != null && <g className="ft-rate"><rect x="-2.3" y="-6" width="4.6" height="2.4" rx="0.6"
                      fill={s.id === m.motm ? "#efb226" : ratingOf[s.id] >= 7 ? "#2f9e5b" : ratingOf[s.id] < 6 ? "#a8342a" : "#0b1410cc"} />
                      <text y="-4.2" fill={s.id === m.motm ? "#13200f" : "#fff"}>{s.id === m.motm ? "★" : ""}{ratingOf[s.id].toFixed(1)}</text></g>}
                    {beat.cardFor === s.id && beat.card && <rect x="1.4" y="-4.2" width="1.6" height="2.2" rx="0.2" fill={beat.card === "yellow" ? "#f4d03f" : "#e0533f"} className="card" />}
                  </g>);
              }))}
              <g className="ball" style={{ transform: `translate(${beat.ball[0]}px, ${beat.ball[1]}px)`, transitionDuration: dur * (beat.fast ? 0.9 : 1) + "ms" }}>
                <circle r="0.95" fill="#fff" stroke="#111" strokeWidth="0.25" /><circle r="0.35" fill="#111" />
              </g>
              {beat.flag && <text x={beat.ball[0]} y={beat.ball[1] - 3} className="flagtxt">⚐ offside</text>}
            </svg>
            {beat.flash && <div key={at} className={"flash" + (beat.flash === "GOAL" ? " goal" : "")}>{beat.flash}</div>}
            {!started && <button className="kickoff" onClick={() => { setStarted(true); setIdx(0); setPlaying(true); }}>▶ Watch the match</button>}
            <div className={"ticker" + (beat.banner ? " on" : "")}>{beat.banner || beat.text || (beat.side === 0 ? m.home.name : m.away.name) + " on the ball"}</div>
          </div>
          <input type="range" className="scrub" min="0" max={beats.length - 1} value={at} onChange={(e) => { setStarted(true); setIdx(+e.target.value); }} aria-label="Match time" />
        </section>

        <aside className="m-side m-right tile">
          <div className="tabs-mini">
            {["events", "stats", "line-ups", ...(m.scores.length ? ["scores"] : []), ...(m.table.length ? ["table"] : [])].map((t) => <button key={t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>{t}</button>)}
          </div>
          {tab === "events" && <ul className="feed">{shown.filter((e) => e.type !== "foul" || shown.length < 12).slice().reverse().map((e) => (
            <li key={e.i} className={"ev ev-" + e.type + (e.side === 0 ? " h" : " a")}>
              <span className="min">{e.minute}'</span><span className="ico">{ICON[e.type] || "·"}</span><span>{e.text}{e.score ? ` (${e.score[0]}-${e.score[1]})` : ""}</span></li>))}
            {!shown.length && <li className="muted">Nothing yet.</li>}</ul>}
          {tab === "stats" && <div className="mstats">{live.map(([label, h, a]) => (
            <div key={label} className="ms-row"><b>{h}</b><span>{label}</span><b>{a}</b>
              <div className="ms-bar"><i style={{ width: pct(h, a) + "%", background: kits[0].fill }} /><i style={{ width: 100 - pct(h, a) + "%", background: kits[1].fill }} /></div></div>))}</div>}
          {tab === "scores" && <ul className="feed">{m.scores.map((s, i) => (
            <li key={i}>{s.id ? <Link to={`/w/${m.seed}/match/${s.id}`} className="score-row"><span>{s.home}</span><b>{s.hg ?? "–"}-{s.ag ?? "–"}</b><span>{s.away}</span></Link>
              : <span className="score-row"><span>{s.home}</span><b>v</b><span>{s.away}</span></span>}</li>))}</ul>}
          {tab === "table" && <table className="t"><thead><tr><th className="n">#</th><th>Club</th><th className="n">P</th><th className="n">GD</th><th className="n">Pts</th></tr></thead>
            <tbody>{m.table.map((t) => <tr key={t.id} className={t.id === m.home.id || t.id === m.away.id ? "me" : ""}><td className="n">{t.pos}</td><td>{t.name}</td>
              <td className="n">{t.p}</td><td className="n">{t.gd > 0 ? "+" + t.gd : t.gd}</td><td className="n"><b>{t.pts}</b></td></tr>)}</tbody></table>}
          {tab === "line-ups" && <div className="lineups">{[m.home, m.away].map((s, side) => (
            <div key={side}><h4>{s.name}</h4><ol>{s.players.map((p) => (
              <li key={p.id} className={p.started ? "" : "sub"}><span className="pos">{p.position}</span><Link to={`/w/${m.seed}/p/${p.id}`}>{lastFirst(p.name)}</Link><span className="foot-mini" title={`${p.foot} foot`}>{p.foot[0].toUpperCase()}</span>
                {done && <b className={"rt" + (p.id === m.motm ? " motm" : "")}>{p.rating}</b>}
                {done && <span className="ic">{"⚽".repeat(p.goals)}{p.yellow ? "🟨" : ""}{p.red ? "🟥" : ""}{p.injured ? "✚" : ""}</span>}</li>))}</ol></div>))}
            {!done && <p className="muted">Ratings appear at full time.</p>}</div>}
        </aside>
      </div>
    </div>
  );
}

function liveStats(m, shown, played, done) {
  const c = (types, side) => shown.filter((e) => types.includes(e.type) && e.side === side).length;
  const pos = [0, 0];
  played.forEach((b) => { if (b.reveal == null && !b.banner) pos[b.side]++; });
  const possH = done ? m.home.stats.possession : Math.round(100 * pos[0] / Math.max(1, pos[0] + pos[1]));
  const rows = [
    ["Possession %", possH, 100 - possH],
    ["Shots", c([...SHOTS], 0), c([...SHOTS], 1)],
    ["On target", c(["goal", "save"], 0), c(["goal", "save"], 1)],
    ["Corners", c(["corner"], 0), c(["corner"], 1)],
    ["Fouls", c(["foul", "yellow", "red", "second_yellow"], 0), c(["foul", "yellow", "red", "second_yellow"], 1)],
    ["Yellow cards", c(["yellow"], 0), c(["yellow"], 1)],
    ["Offsides", c(["offside"], 0), c(["offside"], 1)],
  ];
  if (done) rows.splice(3, 0, ["Expected goals", m.home.stats.xg, m.away.stats.xg]);
  return rows;
}
const pct = (h, a) => (h + a ? (100 * h) / (h + a) : 50);
function textOn(hex) {
  const n = parseInt(hex.slice(1), 16), l = 0.299 * (n >> 16) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255);
  return l > 150 ? "#111" : "#fff";
}
function localStorageGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
function localStorageSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } }

function MiniShape({ spots, kit }) {
  return (
    <svg viewBox="0 0 100 70" className="mini">
      <rect width="100" height="70" rx="2" fill="#1f5c36" />
      <g stroke="#e9f3e8" strokeWidth="0.5" fill="none" opacity="0.6"><rect x="1" y="1" width="98" height="68" /><line x1="1" y1="35" x2="99" y2="35" /></g>
      {spots.map((s) => (
        <g key={s.id} transform={`translate(${4 + s.x * 0.92} ${67 - s.y * 0.64})`}>
          <circle r="3" fill={s.group === "GK" ? "#e8d33f" : kit.fill} stroke={kit.ring} strokeWidth="0.6" />
          <text y="7" fontSize="3.6" textAnchor="middle" fill="#e8f0ea">{surname(s.name).slice(0, 10)}</text>
        </g>))}
    </svg>
  );
}
