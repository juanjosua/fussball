import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link, useLocation } from "react-router-dom";
import { footFit, getJSON, lastFirst, postForm } from "../api.js";
import { useKept } from "../kept.js";

// Scouting: everyone your scouts have seen, side by side with each other (and with your own players), and a pitch to
// try them in your tactic. Scouted players are only ever shown as the scouts' estimate ranges; the middle of a range is
// used to sort, rate roles and pick the best of a row.

const ATTRS = ["pace", "stamina", "strength", "agility", "technique", "passing", "vision", "aerial", "composure"];
const HELP = {
  overall: "Estimated current ability, weighted for his position.",
  potential: "How good he could become with training and games. The hardest thing to judge: ranges stay wide until he's been watched a lot.",
  pace: "Top speed and acceleration: running past a defender, or getting back to stop one.",
  stamina: "How long he keeps going before tiring. Matters most with high pressing and for full-backs and box-to-box midfielders.",
  strength: "Holding off opponents and winning physical duels.",
  agility: "Balance and quick turns. For a keeper: getting across to reach shots.",
  technique: "First touch, dribbling and clean striking of the ball.",
  passing: "Accuracy and range of passes and crosses.",
  vision: "Seeing the pass others don't: what makes playmakers.",
  aerial: "Jumping and heading: crosses, set pieces, long balls. For a keeper: claiming crosses.",
  composure: "Staying calm under pressure: finishing, penalties, playing out from the back.",
  roles: "The roles he'd play best in his own position, rated like the tactics screen does (out of 99).",
  verdict: "Your scouts' recommendation, judged against your own players in his position: A better than your best, B would start, C squad depth, F one for the future (his potential would start), D not good enough. A rough verdict (one look) can be wrong: watch him again to be sure.",
  looks: "How many times your scouts have watched him (up to 4). Each look narrows the ranges for his overall, potential and attributes; better judges narrow them more. Watch him again from his page.",
  foot: "His stronger foot. Wide players (full-backs, wing-backs, wide midfielders, wingers) lose 8% on the wrong flank: a left-footer belongs on the left. Inverted roles (inverted full-back, inside forward, inverted winger) want the opposite foot to cut inside. Two-footed players play anywhere.",
};
const NEED = { GK: 1, DF: 4, MF: 4, FW: 2 };  // starters per position in a typical shape
const GRADE_ORDER = "ABCFD";
// how a scouted player measures up against the players you already have in his position
function verdicts(players) {
  const own = {};
  for (const p of players) if (p.mine) (own[p.pos] = own[p.pos] || []).push(p.ovr[0]);
  for (const k in own) own[k].sort((a, b) => b - a);
  const out = {};
  for (const p of players) {
    if (p.mine) continue;
    const mine = own[p.pos] || [], need = NEED[p.pos], m = (p.ovr[0] + p.ovr[1]) / 2, pot = (p.pot[0] + p.pot[1]) / 2;
    const best = mine[0] ?? 0, bar = mine[need - 1] ?? 0, last = mine[mine.length - 1] ?? 0;
    const [g, text] = m > best + 3 ? ["A", `Better than your best ${p.pos}`] : m >= bar ? ["B", "Would start"]
      : (m >= last || mine.length < need + 2) ? ["C", "Squad depth"] : pot >= bar + 5 ? ["F", "One for the future"] : ["D", "Not good enough"];
    out[p.id] = { g, text, sure: p.looks >= 3 ? "solid" : p.looks === 2 ? "fair" : "rough" };
  }
  return out;
}
const Verdict = ({ v }) => (v ? <span className={"verdict v-" + v.g} title={`${v.text} (${v.sure} read)`}><b>{v.g}</b>{v.text}{v.sure === "rough" ? " ?" : ""}</span> : <span className="muted">yours</span>);

export const COLOURS = ["#efb226", "#4fa3d9", "#e0533f", "#49c27a", "#b77ee0"];
export const MAX = 5;
const mid = (p, a) => (p.lo[a] + p.hi[a]) / 2;
export const fmt = (r) => (r[0] === r[1] ? String(r[0]) : `${r[0]}–${r[1]}`);
const surname = (n) => n.split(" ").slice(-1)[0];

// each player's best roles in the groups his position plays naturally (scouted: from the middle of each estimate)
export function bestRoles(d) {
  const out = {};
  for (const p of d.players) {
    const m = Object.fromEntries(ATTRS.map((a) => [a, mid(p, a)]));
    const fit = (g) => (d.natural[p.pos].includes(g) ? 1 : d.decent[p.pos].includes(g) ? 0.85 : 0.6);
    const list = [];
    for (const g of d.natural[p.pos]) for (const r in d.roles[g]) {
      const w = d.roles[g][r][1]; let a = 0, t = 0;
      for (const k in w) { a += m[k] * w[k]; t += w[k]; }
      list.push([d.roles[g][r][0], Math.round((a / t) * fit(g))]);
    }
    const seen = new Set();
    out[p.id] = list.sort((a, b) => b[1] - a[1]).filter(([l]) => !seen.has(l) && seen.add(l)).slice(0, 3);
  }
  return out;
}

export default function Scouting() {
  const [d, setD] = useKept("sc.d", null);
  const [err, setErr] = useState(null);
  const loc = useLocation();
  const fromUrl = (new URLSearchParams(loc.search).get("cmp") || "").split(",").filter(Boolean).slice(0, MAX);
  const [cmp, setCmp] = useKept("sc.cmp" + loc.search, fromUrl);
  useEffect(() => { getJSON("/api/scouting").then(setD).catch((e) => setErr(e.status)); }, []);
  useEffect(() => { document.title = "Scouting · Fussball"; }, []);
  const top = useRef(null);
  const planner = useRef(null);
  const tryRef = useRef(null);

  const byId = useMemo(() => Object.fromEntries((d?.players || []).map((p) => [p.id, p])), [d]);
  const fit = (p, g) => (d.natural[p.pos].includes(g) ? 1 : d.decent[p.pos].includes(g) ? 0.85 : 0.6);
  const rate = (p, g, role, attrs, x = 50) => {
    const w = d.roles[g][role][1]; let s = 0, t = 0;
    for (const a in w) { s += attrs[a] * w[a]; t += w[a]; }
    return Math.round((s / t) * fit(p, g) * footFit(p.foot, g, role, x));
  };
  const roles = useMemo(() => (d ? bestRoles(d) : {}), [d]);

  const verdict = useMemo(() => (d ? verdicts(d.players) : {}), [d]);
  if (err) return <div className="tile err-tile"><h3>Scouting</h3><p>{err === 403 ? "Only the club's manager scouts." : "Couldn't load scouting."}</p></div>;
  if (!d) return <div className="loading"><i /><i /><i /></div>;

  const toggle = (id) => {
    setCmp((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id].slice(-MAX)));
    top.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  const tryIt = (id) => { tryRef.current?.(id); planner.current?.scrollIntoView({ behavior: "smooth", block: "start" }); };

  return (
    <div className="scouting">
      <div ref={top} />
      {cmp.length > 0 && <Compare players={cmp.map((id) => byId[id]).filter(Boolean)} roles={roles} verdict={verdict} onRemove={toggle} onClear={() => setCmp([])} seed={d.seed} />}
      <Depth d={d} verdict={verdict} onPick={toggle} />
      <ScoutList d={d} roles={roles} verdict={verdict} cmp={cmp} onToggle={toggle} onTry={tryIt} />
      <div ref={planner} />
      <Planner d={d} byId={byId} fit={fit} rate={rate} tryRef={tryRef} />
    </div>
  );
}

// how deep each position is, and the best candidate your scouts have found for it
function Depth({ d, verdict, onPick }) {
  return (
    <section className="tile">
      <h3>Squad depth<span>starters needed in a usual shape: 1 GK, 4 DF, 4 MF, 2 FW</span></h3>
      <div className="depth">{Object.entries(NEED).map(([pos, need]) => {
        const mine = d.players.filter((p) => p.mine && p.pos === pos).sort((a, b) => b.ovr[0] - a.ovr[0]);
        const fit = mine.filter((p) => !p.inj);
        const starters = fit.slice(0, need);
        const avg = starters.length ? Math.round(starters.reduce((s, p) => s + p.ovr[0], 0) / starters.length) : 0;
        const cands = d.players.filter((p) => !p.mine && p.pos === pos).sort((a, b) => (b.ovr[0] + b.ovr[1]) - (a.ovr[0] + a.ovr[1]));
        const best = cands[0], short = Math.max(0, need + Math.ceil(need / 2) - fit.length);
        return (
          <div key={pos} className={"depth-col" + (fit.length < need ? " thin" : "")}>
            <div className="depth-head"><span className={"pos pos-" + pos}>{pos}</span><b>{mine.length}</b><span className="muted">players{fit.length < mine.length ? `, ${mine.length - fit.length} out` : ""}</span></div>
            <div className="kv"><span>Starters' average</span><b>{avg || "–"}</b><span>Best</span><b>{mine[0] ? `${mine[0].ovr[0]} ${mine[0].name.split(" ").slice(-1)[0]}` : "–"}</b></div>
            {short > 0 && <p className="neg depth-need">{fit.length < need ? `${need - fit.length} short of a full side` : `${short} more for cover`}</p>}
            {best ? <button className="depth-cand" onClick={() => onPick(best.id)}>Top find: <b>{lastFirst(best.name)}</b> {fmt(best.ovr)} {verdict[best.id] && <span className={"verdict v-" + verdict[best.id].g}><b>{verdict[best.id].g}</b></span>}</button>
              : <span className="muted">No {pos} scouted yet.</span>}
          </div>);
      })}</div>
    </section>
  );
}

export function Help({ k }) {
  const [at, setAt] = useState(null);  // fixed position, so scrolling tables can't clip it
  useEffect(() => {
    if (!at) return;
    const close = () => setAt(null);
    window.addEventListener("scroll", close, true);
    window.addEventListener("click", close);
    return () => { window.removeEventListener("scroll", close, true); window.removeEventListener("click", close); };
  }, [at]);
  return (
    <span className="help-wrap">
      <button type="button" className="help" title={HELP[k]} aria-label={`What is ${k}?`} aria-expanded={!!at}
        onClick={(e) => { e.stopPropagation(); const r = e.currentTarget.getBoundingClientRect();
          setAt(at ? null : { left: Math.min(r.left, window.innerWidth - 250), top: r.bottom + 4 }); }}>?</button>
      {at && createPortal(<span className="help-pop" role="tooltip" style={at} onClick={() => setAt(null)}>{HELP[k]}</span>, document.body)}
    </span>
  );
}

export function Compare({ players, roles, verdict = {}, onRemove, onClear, seed }) {
  const [view, setView] = useState("table");
  const rows = [["overall", "Overall", (p) => p.ovr], ["potential", "Potential", (p) => p.pot],
    ...ATTRS.map((a) => [a, a[0].toUpperCase() + a.slice(1), (p) => [p.lo[a], p.hi[a]]])];
  const best = (get) => Math.max(...players.map((p) => get(p)[0] + get(p)[1]));
  return (
    <section className="tile compare-tile">
      <h3>Compare <span>{players.length}/{MAX} · tap + in the list to add or remove</span>
        <span className="cmp-tabs"><button className={view === "table" ? "on" : ""} onClick={() => setView("table")}>Side by side</button>
          <button className={view === "radar" ? "on" : ""} onClick={() => setView("radar")}>Radar</button>
          <button onClick={onClear}>Clear</button></span></h3>
      {view === "radar" ? <Radar players={players} /> : (
        <div className="cmp-scroll"><table className="cmp" style={{ "--n": players.length }}>
          <thead><tr><th />{players.map((p, i) => (
            <th key={p.id} style={{ "--c": COLOURS[i] }}>
              <div className="cmp-card">
                <button className="x" onClick={() => onRemove(p.id)} aria-label={`Remove ${p.name}`}>✕</button>
                <span className={"pos pos-" + p.pos}>{p.pos}</span>
                <Link to={`/w/${seed}/p/${p.id}`} className="cmp-name">{p.name}</Link>
                <span className="cmp-sub">{p.age} · {p.foot} foot · {p.district_name}</span>
                <span className={"cmp-tag" + (p.mine ? " mine" : "")}>{p.mine ? "your player" : `scouted · ${p.looks} look${p.looks === 1 ? "" : "s"}`}</span>
              </div></th>))}</tr></thead>
          <tbody>
            {rows.map(([k, label, get]) => {
              const b = best(get);
              return (
                <tr key={k}><th><span>{label}</span><Help k={k} /></th>
                  {players.map((p) => {
                    const r = get(p), win = players.length > 1 && r[0] + r[1] === b;
                    return (
                      <td key={p.id} className={win ? "win" : ""}>
                        <b>{fmt(r)}</b>
                        <div className="cmp-bar"><i className="band" style={{ left: r[0] + "%", width: Math.max(1, r[1] - r[0]) + "%" }} />
                          <i className="fill" style={{ width: (r[0] + r[1]) / 2 + "%" }} /></div>
                      </td>);
                  })}</tr>);
            })}
            <tr><th><span>Verdict</span><Help k="verdict" /></th>{players.map((p) => <td key={p.id}><Verdict v={verdict[p.id]} /></td>)}</tr>
            <tr><th><span>Best roles</span><Help k="roles" /></th>{players.map((p) => (
              <td key={p.id} className="roles-cell">{roles[p.id].map(([l, v]) => <span key={l} className="role-chip">{l} <b>{v}</b></span>)}</td>))}</tr>
          </tbody>
        </table></div>)}
    </section>
  );
}

function Radar({ players, compact }) {
  const R = 95, pt = (i, v) => { const a = -Math.PI / 2 + (i * 2 * Math.PI) / ATTRS.length; return [Math.cos(a) * R * v / 100, Math.sin(a) * R * v / 100]; };
  const poly = (vals) => vals.map((v, i) => pt(i, v).map((x) => x.toFixed(1)).join(",")).join(" ");
  const ring = (vals) => "M" + poly(vals).split(" ").join(" L") + " Z";
  return (
    <div className="radar-box">
      <svg viewBox="-165 -122 330 244" className="radar-svg" role="img" aria-label="Attribute radar">
        {[20, 40, 60, 80, 100].map((v) => <polygon key={v} points={poly(ATTRS.map(() => v))} fill="none" stroke="#2f4a3a" strokeWidth={v === 100 ? 1 : 0.6} />)}
        {ATTRS.map((a, i) => { const e = pt(i, 100), l = pt(i, 116); return (
          <g key={a}><line x1="0" y1="0" x2={e[0]} y2={e[1]} stroke="#2f4a3a" strokeWidth="0.6" />
            <text x={l[0]} y={l[1] + 3} textAnchor={Math.abs(l[0]) < 5 ? "middle" : l[0] > 0 ? "start" : "end"}>{a[0].toUpperCase() + a.slice(1)}</text></g>); })}
        {players.map((p, n) => {
          const lo = ATTRS.map((a) => p.lo[a]), hi = ATTRS.map((a) => p.hi[a]), m = ATTRS.map((a) => mid(p, a));
          return (<g key={p.id}>
            {!p.mine && <path d={ring(hi) + " " + ring(lo)} fill={COLOURS[n]} fillOpacity="0.16" fillRule="evenodd" />}
            <polygon points={poly(m)} fill={COLOURS[n]} fillOpacity={p.mine ? 0.15 : 0} stroke={COLOURS[n]} strokeWidth="2" strokeDasharray={p.mine ? "" : "5 3"} strokeLinejoin="round" />
          </g>);
        })}
      </svg>
      {!compact && <ul className="radar-legend">{players.map((p, n) => <li key={p.id}><i style={{ background: COLOURS[n] }} />{p.name} <span className="muted">{p.pos} · {fmt(p.ovr)}</span></li>)}</ul>}
      {!compact && <p className="muted">Scouted players: dashed line at the middle of the estimate, shaded band from low to high.</p>}
    </div>
  );
}

// a player's card, opened under his row in the list: everything the scouts know, without scrolling away
export function Details({ p, roles, verdict = {}, seed, inCmp, onToggle, onTry }) {
  return (
    <div className="details">
      <div className="details-radar"><Radar players={[p]} compact /></div>
      <div className="details-stats">
        {[["Ability", [["overall", p.ovr], ["potential", p.pot]]],
          ["Physical", ["pace", "stamina", "strength", "agility", "aerial"].map((a) => [a, [p.lo[a], p.hi[a]]])],
          ["Technical & mental", ["technique", "passing", "vision", "composure"].map((a) => [a, [p.lo[a], p.hi[a]]])]].map(([title, rows]) => (
          <div key={title} className="dgroup"><h5>{title}</h5>
            {rows.map(([k, r]) => (
              <div key={k} className="dstat"><span>{k[0].toUpperCase() + k.slice(1)}<Help k={k} /></span><b>{fmt(r)}</b>
                <div className="cmp-bar"><i className="band" style={{ left: r[0] + "%", width: Math.max(1, r[1] - r[0]) + "%" }} /><i className="fill" style={{ width: (r[0] + r[1]) / 2 + "%" }} /></div></div>))}
          </div>))}
      </div>
      <div className="details-side">
        <p><b>{p.name}</b> · {p.pos} · {p.age} · {p.foot} foot · {p.district_name}{p.mine ? " · your player" : ` · ${p.looks} look${p.looks === 1 ? "" : "s"}`}{!p.mine && (p.club ? ` · plays for ${p.club.name}${p.club.listed ? " (transfer listed)" : ""}` : " · free agent")}</p>
        {!p.mine && <p><Verdict v={verdict[p.id]} /></p>}
        <p className="muted" style={{ margin: "4px 0 2px" }}>Best roles <Help k="roles" /></p>
        <div>{roles[p.id].map(([l, v]) => <span key={l} className="role-chip">{l} <b>{v}</b></span>)}</div>
        <div className="details-actions">
          <button className="ghost mini" onClick={() => onToggle(p.id)}>{inCmp ? "✓ In compare" : "+ Compare"}</button>
          {onTry && <button className="ghost mini" onClick={() => onTry(p.id)}>Try in XI</button>}
          <Link to={`/w/${seed}/p/${p.id}`} className="btn">Profile ›</Link>
        </div>
      </div>
    </div>
  );
}

function ScoutList({ d, roles, verdict, cmp, onToggle, onTry }) {
  const [open, setOpen] = useKept("sc.open", null);  // the player whose card is open under his row
  const [f, setF] = useKept("sc.f", { name: "", pos: "", district: "", amin: "", amax: "", omin: "", pmin: "", foot: "", status: "", mine: false });
  const [sort, setSort] = useKept("sc.sort", ["ovr", -1]);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const districts = [...new Map(d.players.filter((p) => !p.mine).map((p) => [p.district, p.district_name])).entries()].sort((a, b) => a[1].localeCompare(b[1]));
  const key = { name: (p) => lastFirst(p.name), pos: (p) => "GDMF".indexOf(p.pos[0]), age: (p) => p.age, district: (p) => p.district_name, club: (p) => (p.mine ? "~" : p.club ? p.club.name : " free"),
    ovr: (p) => p.ovr[0] + p.ovr[1], pot: (p) => p.pot[0] + p.pot[1], looks: (p) => p.looks, foot: (p) => p.foot, role: (p) => roles[p.id][0]?.[1] || 0,
    verdict: (p) => -(verdict[p.id] ? GRADE_ORDER.indexOf(verdict[p.id].g) : 9) };
  const rows = d.players.filter((p) => (f.mine || !p.mine) && p.name.toLowerCase().includes(f.name.toLowerCase()) && (!f.pos || p.pos === f.pos)
    && (!f.district || p.district === f.district) && (!f.foot || p.foot === f.foot)
    && (!f.status || p.mine || (f.status === "free" ? !p.club : f.status === "club" ? !!p.club : !!p.club?.listed)) && p.age >= (+f.amin || 0) && p.age <= (+f.amax || 99)
    && (p.ovr[0] + p.ovr[1]) / 2 >= (+f.omin || 0) && (p.pot[0] + p.pot[1]) / 2 >= (+f.pmin || 0))
    .sort((a, b) => { const x = key[sort[0]](a), y = key[sort[0]](b); return (x < y ? -1 : x > y ? 1 : 0) * sort[1]; });
  const Th = ({ k, children, n }) => (
    <th className={(n ? "n " : "") + "sortable" + (sort[0] === k ? (sort[1] > 0 ? " asc" : " desc") : "")}
      onClick={() => setSort([k, sort[0] === k ? -sort[1] : (k === "name" || k === "district" ? 1 : -1)])}>{children}</th>);
  const scouted = d.players.filter((p) => !p.mine).length;
  return (
    <section className="tile">
      <h3>Scouted footballers<span>{rows.length} shown · {scouted} scouted · your days left: {d.scout_days}</span></h3>
      <div className="filters-row">
        <input placeholder="Name" value={f.name} onChange={set("name")} aria-label="Name" size="10" />
        <select value={f.pos} onChange={set("pos")} aria-label="Position"><option value="">All positions</option>{["GK", "DF", "MF", "FW"].map((x) => <option key={x}>{x}</option>)}</select>
        <select value={f.district} onChange={set("district")} aria-label="District"><option value="">All districts</option>{districts.map(([id, n]) => <option key={id} value={id}>{n}</option>)}</select>
        <select value={f.foot} onChange={set("foot")} aria-label="Foot"><option value="">Any foot</option><option>right</option><option>left</option><option>both</option></select>
        <select value={f.status || ""} onChange={set("status")} aria-label="Club status"><option value="">Free or at a club</option>
          <option value="free">Free agents</option><option value="club">At a club</option><option value="listed">Transfer listed</option></select>
        <label>Age <input value={f.amin} onChange={set("amin")} inputMode="numeric" size="2" aria-label="Minimum age" />–<input value={f.amax} onChange={set("amax")} inputMode="numeric" size="2" aria-label="Maximum age" /></label>
        <label>Ovr ≥ <input value={f.omin} onChange={set("omin")} inputMode="numeric" size="2" aria-label="Minimum overall" /></label>
        <label>Pot ≥ <input value={f.pmin} onChange={set("pmin")} inputMode="numeric" size="2" aria-label="Minimum potential" /></label>
        <label className="chk"><input type="checkbox" checked={f.mine} onChange={set("mine")} /> include my squad</label>
        <Link to={`/w/${d.seed}/${d.home}`} className="btn">Send scouts ›</Link>
      </div>
      {scouted === 0 && <p className="muted">No one scouted yet. Open your district and send a scout: <Link to={`/w/${d.seed}/${d.home}`}>go scouting</Link>.</p>}
      <div className={"tscroll list-scroll" + (open ? " has-open" : "")}><table className="t scout-t">
        <thead><tr><th /><Th k="name">Name</Th><Th k="pos">Pos</Th><Th k="foot">Foot</Th><Th k="age" n>Age</Th><Th k="district">District</Th><Th k="club">Club</Th>
          <Th k="ovr">Overall</Th><Th k="pot">Potential</Th><Th k="verdict">Verdict</Th><Th k="role">Best role</Th><Th k="looks" n>Looks <Help k="looks" /></Th><th /></tr></thead>
        <tbody>{rows.map((p) => {
          const at = cmp.indexOf(p.id);
          return (
            <React.Fragment key={p.id}>
            <tr className={(at >= 0 ? "in-cmp" : "") + (p.mine ? " mine-row" : "") + (open === p.id ? " open" : "")} onClick={() => setOpen(open === p.id ? null : p.id)}
              style={at >= 0 ? { "--c": COLOURS[at] } : null} aria-expanded={open === p.id}>
              <td><button className="cmp-dot" onClick={(e) => { e.stopPropagation(); onToggle(p.id); }}
                aria-label={at >= 0 ? `Remove ${p.name} from compare` : `Add ${p.name} to compare`} title="Compare at the top">{at >= 0 ? "✓" : "+"}</button></td>
              <td><b className="nm">{lastFirst(p.name)}</b>{p.mine && <span className="tag-mini">yours</span>}</td>
              <td><span className={"pos pos-" + p.pos}>{p.pos}</span></td>
              <td>{p.foot[0].toUpperCase()}</td><td className="n">{p.age}</td><td>{p.district_name}</td>
              <td>{p.mine ? <span className="muted">yours</span> : p.club ? <Link to={`/w/${d.seed}/club/${p.club.id}`} onClick={(e) => e.stopPropagation()}>{p.club.name}</Link> : <span className="free-tag">free agent</span>}
                {p.club?.listed && <span className="tag-mini">listed</span>}</td>
              <td><Range r={p.ovr} /></td><td><Range r={p.pot} /></td>
              <td><Verdict v={verdict[p.id]} /></td>
              <td>{roles[p.id][0] && <span className="role-chip">{roles[p.id][0][0]} <b>{roles[p.id][0][1]}</b></span>}</td>
              <td className="n">{p.mine ? "–" : p.looks}</td>
              <td><button className="ghost mini" onClick={(e) => { e.stopPropagation(); onTry(p.id); }}>Try in XI</button></td>
            </tr>
            {open === p.id && <tr className="details-row"><td colSpan={13}>
              <Details p={p} roles={roles} verdict={verdict} seed={d.seed} inCmp={at >= 0} onToggle={onToggle} onTry={onTry} /></td></tr>}
            </React.Fragment>);
        })}</tbody>
      </table></div>
      <p className="muted">Tap a player to open his stats, radar and roles under his row; tap + to add him to the compare panel at the top (up to {MAX}). Estimates narrow with more looks and better scouts.</p>
    </section>
  );
}

const Range = ({ r }) => (
  <span className="rng"><b>{fmt(r)}</b><i><em style={{ left: r[0] + "%", width: Math.max(1, r[1] - r[0]) + "%" }} /></i></span>);

function Planner({ d, byId, fit, rate, tryRef }) {
  // a saved plan opens where you left it; otherwise the real XI
  const sv = d.saved;
  const [formation, setFormation] = useKept("pl.formation", sv ? sv.formation : d.formation);
  const [roles, setRoles] = useKept("pl.roles", () => (sv ? sv.roles : Object.fromEntries(Object.entries(d.tactic_roles).map(([k, v]) => [k, v[0]]))));
  const [lineup, setLineup] = useKept("pl.lineup", () => Object.fromEntries(Object.entries(sv ? sv.lineup : d.lineup).filter(([, v]) => byId[v])));
  const [focus, setFocus] = useState(null);  // the position whose role you're setting
  const [saved, setSaved] = useState(sv ? JSON.stringify({ formation: sv.formation, roles: sv.roles, lineup: sv.lineup }) : null);
  const [msg, setMsg] = useState(null);
  const [sel, setSel] = useState(null);  // {id, from}
  const [who, setWho] = useKept("pl.who", "");
  const [pos, setPos] = useKept("pl.pos", "");
  const current = JSON.stringify({ formation, roles, lineup });
  const save = async () => {
    const r = await postForm("/api/planner", { data: current });
    setMsg(r.ok ? "Plan saved: it opens here next time." : "Couldn't save that plan.");
    if (r.ok) setSaved(current);
    setTimeout(() => setMsg(null), 2500);
  };
  // the plan can become the real team only when every planned player is already at the club
  const planned = Object.values(lineup).map((id) => byId[id]).filter(Boolean);
  const missing = planned.filter((p) => !p.mine);
  const applyPlan = async () => {
    const note = formation !== d.formation ? ` The formation changes to ${formation}, which keeps only ${Math.round(d.keeps * 100)}% of the tactic's familiarity.` : "";
    if (!confirm(`Make this XI your main tactic?${note} Instructions and set pieces stay as they are.`)) return;
    const r = await postForm("/api/planner/apply", { data: current });
    const body = await r.json().catch(() => ({}));
    setMsg(r.ok ? `Done: it's now your main tactic (${body.tactic}).` : body.detail || "Couldn't apply that plan.");
    setTimeout(() => setMsg(null), 4000);
  };
  const loadSaved = () => { const x = JSON.parse(saved); setFormation(x.formation); setRoles(x.roles);
    setLineup(Object.fromEntries(Object.entries(x.lineup).filter(([, v]) => byId[v]))); setSel(null); };
  const slots = d.formations[formation];
  // a role rating: exact for your players; for scouted ones, from the middle of each attribute estimate, give or take as
  // much as the scouts are unsure of his overall (rating every attribute at its low or high end at once exaggerates it)
  const slotR = (s, p) => {
    if (p.mine) { const v = rate(p, s[1], roles[s[0]], p.lo, s[2]); return [v, v]; }
    const m = rate(p, s[1], roles[s[0]], Object.fromEntries(Object.keys(p.lo).map((a) => [a, (p.lo[a] + p.hi[a]) / 2])), s[2]);
    const half = (p.ovr[1] - p.ovr[0]) / 2;
    return [Math.max(1, Math.round(m - half)), Math.min(99, Math.round(m + half))];
  };
  const defaults = (f) => Object.fromEntries(d.formations[f].map((s) => [s[0], f === d.formation ? d.tactic_roles[s[0]][0] : Object.keys(d.roles[s[1]])[0]]));
  const assign = (pool, f, rs) => {
    const pairs = [];
    d.formations[f].forEach((s) => pool.forEach((p) => { const w = d.roles[s[1]][rs[s[0]]][1]; let a = 0, b = 0, t = 0;
      for (const k in w) { a += p.lo[k] * w[k]; b += p.hi[k] * w[k]; t += w[k]; }
      pairs.push([((a + b) / 2 / t) * fit(p, s[1]) * footFit(p.foot, s[1], rs[s[0]], s[2]), s[0], p.id]); }));
    pairs.sort((x, y) => y[0] - x[0]);
    const used = new Set(), out = {};
    for (const [, k, id] of pairs) if (!out[k] && !used.has(id)) { out[k] = id; used.add(id); }
    return out;
  };
  const place = (s, key) => {
    setLineup((l) => {
      const x = { ...l }, there = x[key];
      for (const k in x) if (x[k] === s.id) delete x[k];
      if (s.from && there && s.from !== key) x[s.from] = there;
      x[key] = s.id; return x;
    });
    setSel(null);
  };
  // "Try in XI": put him where he lifts the team most (or fills a gap)
  tryRef.current = (id) => {
    const p = byId[id];
    let best = null, gain = -1e9;
    for (const s of slots) {
      const cur = byId[lineup[s[0]]], mine = slotR(s, p), now = cur ? slotR(s, cur) : [0, 0];
      const g = (mine[0] + mine[1] - now[0] - now[1]) / 2;
      if (cur?.id !== id && g > gain) { gain = g; best = s[0]; }
    }
    if (best) place({ id, from: Object.keys(lineup).find((k) => lineup[k] === id) || null }, best);
  };
  let lo = 0, hi = 0;
  slots.forEach((s) => { const p = byId[lineup[s[0]]]; if (p) { const r = slotR(s, p); lo += r[0]; hi += r[1]; } });
  const st = [Math.round(lo / slots.length), Math.round(hi / slots.length)];
  const fam = formation === d.formation ? d.familiarity : d.familiarity * d.keeps;
  const eff = st.map((x) => Math.round(x * (0.85 + 0.15 * fam)));
  const placed = new Set(Object.values(lineup));
  const dropTo = (key) => (e) => { e.preventDefault(); const s = JSON.parse(e.dataTransfer.getData("text/plain") || "null"); if (s) place(s, key); };
  return (
    <section className="tile planner-tile">
      <h3>Squad planner<span>Try anyone you know in your tactic. Nothing here changes your real team.</span></h3>
      <p className="muted" style={{ margin: "0 0 6px" }}>Numbers on the pitch are <b>role ratings</b>: how well he'd play that role in
        that spot (his position, foot and the role's key attributes). They differ from his overall, which rates him for his own
        position in general. The list on the right shows overall.</p>
      <div className="pl-grid">
        <div>
          <div className="pl-bar2">
            <select value={formation} onChange={(e) => { const f = e.target.value, rs = defaults(f); setRoles(rs); setLineup(assign(Object.values(lineup).map((id) => byId[id]), f, rs)); setFormation(f); }} aria-label="Formation">
              {Object.keys(d.formations).map((f) => <option key={f}>{f}</option>)}</select>
            <button className="ghost mini" onClick={() => { setFormation(d.formation); setRoles(defaults(d.formation)); setLineup(Object.fromEntries(Object.entries(d.lineup).filter(([, v]) => byId[v]))); }}>Current XI</button>
            <button className="ghost mini" onClick={() => setLineup(assign(d.players.filter((p) => !p.inj), formation, roles))}>Best XI</button>
            <button className="ghost mini" onClick={() => setLineup({})}>Clear</button>
            {sel?.from && <button className="ghost mini" onClick={() => { setLineup((l) => { const x = { ...l }; delete x[sel.from]; return x; }); setSel(null); }}>Remove</button>}
            <button className={"ghost mini" + (saved !== current ? " on" : "")} onClick={save}>{saved === current ? "Saved" : "Save plan"}</button>
            {saved && saved !== current && <button className="ghost mini" onClick={loadSaved}>Saved plan</button>}
            <button className="ghost mini" onClick={applyPlan} disabled={!planned.length || missing.length > 0}
              title={missing.length ? `Sign ${missing.map((p) => lastFirst(p.name)).join("; ")} first` : planned.length ? "Make this XI your main tactic" : "Put some players in first"}>
              Use as my tactic{missing.length ? ` (${missing.length} to sign)` : ""}</button>
            {msg && <span className="muted">{msg}</span>}
          </div>
          {(() => { const fs = focus && slots.find((x) => x[0] === focus); return fs ? (
            <div className="pl-bar2"><label className="muted">Role at <b>{fs[0]}</b> <select value={roles[fs[0]]} onChange={(e) => setRoles({ ...roles, [fs[0]]: e.target.value })} aria-label={`Role at ${fs[0]}`}>
              {Object.entries(d.roles[fs[1]]).map(([k, v]) => <option key={k} value={k}>{v[0]}</option>)}</select></label>
              <span className="muted">Best XI picks the best player for each role.</span></div>) : <p className="muted" style={{ margin: "0 0 4px" }}>Tap a position to change its role.</p>; })()}
          <div className="tac-pitch pl2-pitch" onDragOver={(e) => e.preventDefault()}>
            <div className="tp-lines"><i className="box b1" /><i className="box b2" /><i className="half" /><i className="circle" /></div>
            {slots.map((s) => {
              const p = byId[lineup[s[0]]], r = p ? slotR(s, p) : null;
              return (
                <div key={s[0]} className={"tp-slot " + ({ GK: "gk", CB: "def", FB: "def", WB: "def", DM: "mid", CM: "mid", WM: "mid", AM: "att", W: "att", ST: "att" }[s[1]]) + (p ? " filled" : "") + (p && !p.mine ? " est" : "") + (sel?.from === s[0] ? " sel" : "")}
                  style={{ left: s[2] + "%", top: (100 - s[3]) * 0.9 + 3 + "%" }} draggable={!!p}
                  onDragStart={p ? (e) => e.dataTransfer.setData("text/plain", JSON.stringify({ id: p.id, from: s[0] })) : undefined}
                  onDragOver={(e) => e.preventDefault()} onDrop={dropTo(s[0])}
                  onClick={() => { setFocus(s[0]); if (sel) place(sel, s[0]); else if (p) setSel({ id: p.id, from: s[0] }); }}
                  title={p ? `${p.name}: overall ${fmt(p.ovr)} as a ${p.pos}; ${fmt(r)} in this role here` : s[0]}>
                  <span className="tp-role">{d.roles[s[1]][roles[s[0]]][0].split(/[\s-]+/).map((w) => w[0]).join("").slice(0, 3).toUpperCase()}</span>
                  <span className="tp-rate">{r ? fmt(r) : "–"}</span>
                  <span className="tp-name">{p ? surname(p.name) : s[0]}</span>
                  {p && fit(p, s[1]) < 1 && <span className="tp-fit">{Math.round(fit(p, s[1]) * 100)}%</span>}
                  {p && footFit(p.foot, s[1], roles[s[0]], s[2]) < 1 && <span className="tp-foot" title={`${p.foot}-footed: wrong side for this role`}>foot</span>}
                </div>);
            })}
          </div>
          <div className="pl-score2">
            <div><span>XI strength</span><b>{fmt(st)}</b></div><div><span>With familiarity</span><b>{fmt(eff)}</b></div>
            <div><span>Your current XI</span><b>{d.xi_now}</b></div>
            <div><span>Change</span><b className={(st[0] + st[1]) / 2 >= d.xi_now ? "pos" : "neg"}>{((st[0] + st[1]) / 2 - d.xi_now >= 0 ? "+" : "") + Math.round((st[0] + st[1]) / 2 - d.xi_now)}</b></div>
          </div>
        </div>
        <div className="pl-pool2" onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => { e.preventDefault(); const s = JSON.parse(e.dataTransfer.getData("text/plain") || "null"); if (s?.from) setLineup((l) => { const x = { ...l }; delete x[s.from]; return x; }); }}>
          <div className="pl-bar2">
            <select value={who} onChange={(e) => setWho(e.target.value)} aria-label="Which players"><option value="">Everyone</option><option value="mine">Squad</option><option value="scouted">Scouted</option></select>
            <select value={pos} onChange={(e) => setPos(e.target.value)} aria-label="Position"><option value="">All positions</option>{["GK", "DF", "MF", "FW"].map((x) => <option key={x}>{x}</option>)}</select>
            <span className="muted">drop here to take off</span>
          </div>
          <div className="chips-list">
            {d.players.filter((p) => (!who || (who === "mine") === p.mine) && (!pos || p.pos === pos)).map((p) => (
              <div key={p.id} className={"pl-chip2" + (placed.has(p.id) ? " used" : "") + (sel?.id === p.id && !sel.from ? " sel" : "")} draggable
                onDragStart={(e) => e.dataTransfer.setData("text/plain", JSON.stringify({ id: p.id, from: null }))}
                onClick={() => setSel(sel?.id === p.id && !sel.from ? null : { id: p.id, from: null })}>
                <span className={"pos pos-" + p.pos}>{p.pos}</span><span className="nm">{lastFirst(p.name)}{!p.mine && <em> scouted</em>}{p.inj && <em className="neg"> injured</em>}</span>
                <span className="muted">{p.age}</span><b>{fmt(p.ovr)}</b>
              </div>))}
          </div>
        </div>
      </div>
      {(() => { const buy = slots.map((x) => [x, byId[lineup[x[0]]]]).filter(([, p]) => p && !p.mine); return buy.length > 0 && (
        <div className="shopping"><h4>To sign for this plan</h4>
          <ul className="list">{buy.map(([x, p]) => (
            <li key={p.id}><Link to={`/w/${d.seed}/p/${p.id}`}><span className={"pos pos-" + p.pos}>{p.pos}</span><span className="grow">{lastFirst(p.name)}</span>
              <span className="muted">{x[0]} · {d.roles[x[1]][roles[x[0]]][0]} {fmt(slotR(x, p))}</span><b>{fmt(p.ovr)}</b></Link></li>))}</ul>
          <p className="muted">Save the plan to keep this list. Open a player to watch him again or make an offer.</p></div>); })()}
      <p className="muted">Drag a player onto a position, or tap him and then the position. Scouted players count as their estimate range, so the score is a range too.</p>
    </section>
  );
}
