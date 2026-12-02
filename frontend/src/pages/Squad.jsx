import React, { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { getJSON, lastFirst, money } from "../api.js";
import { useKept } from "../kept.js";
import { bestRoles, COLOURS, Compare, Details, fmt, MAX } from "./Scouting.jsx";

// Squad › Players: your players exactly as they are. Tap a player for his card (radar, stats, roles) under his row;
// + puts him in the compare panel at the top, like on the scouting screen.
const COLS = [
  ["name", "Name", (p) => lastFirst(p.name)], ["pos", "Pos", (p) => "GDMF".indexOf(p.pos[0])], ["foot", "Foot", (p) => p.foot],
  ["age", "Age", (p) => p.age, true], ["ovr", "Overall", (p) => p.ovr[0], true], ["pot", "Potential", (p) => p.pot[0] + p.pot[1], true],
  ["contract", "Contract", (p) => p.contract], ["wage", "Wage/wk", (p) => p.wage, true], ["ends", "Ends", (p) => p.ends],
  ["morale", "Morale", (p) => p.morale ?? 0, true], ["happiness", "Happy", (p) => p.happiness ?? 0, true],
  ["fitness", "Fit", (p) => p.fitness ?? 0, true], ["injury", "Out", (p) => (p.injury_weeks || 0) + (p.banned || 0) / 10, true],
  ["apps", "Apps", (p) => p.apps, true], ["goals", "Goals", (p) => p.goals, true], ["rating", "Avg", (p) => p.rating ?? 0, true],
];

export default function Squad() {
  const [d, setD] = useKept("sq.d", null);
  const [err, setErr] = useState(null);
  const [cmp, setCmp] = useKept("sq.cmp", []);
  const [open, setOpen] = useKept("sq.open", null);
  const [sort, setSort] = useKept("sq.sort", ["pos", 1]);
  const BLANK = { name: "", pos: "", foot: "", contract: "", amin: "", amax: "", omin: "", state: "" };
  const [f, setF] = useKept("sq.f", BLANK);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const top = useRef(null);
  useEffect(() => { getJSON("/api/squad").then(setD).catch((e) => setErr(e.status)); }, []);
  useEffect(() => { document.title = "Squad · Fussball"; }, []);
  const roles = useMemo(() => (d ? bestRoles(d) : {}), [d]);
  if (err) return <div className="tile err-tile"><h3>Squad</h3><p>{err === 403 ? "Only the club's manager runs the squad." : "Couldn't load the squad."}</p></div>;
  if (!d) return <div className="loading"><i /><i /><i /></div>;

  const byId = Object.fromEntries(d.players.map((p) => [p.id, p]));
  const toggle = (id) => {
    setCmp((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id].slice(-MAX)));
    top.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  const [k, dir] = sort, get = COLS.find((c) => c[0] === k)[2];
  const out = (p) => p.injury_weeks > 0 || p.banned > 0;
  const rows = d.players.filter((p) => p.name.toLowerCase().includes(f.name.toLowerCase()) && (!f.pos || p.pos === f.pos)
    && (!f.foot || p.foot === f.foot) && (!f.contract || p.contract === f.contract) && p.age >= (+f.amin || 0) && p.age <= (+f.amax || 99)
    && p.ovr[0] >= (+f.omin || 0)
    && (!f.state || (f.state === "fit" ? !out(p) : f.state === "out" ? out(p) : f.state === "unhappy" ? (p.happiness ?? 20) <= 8
      : f.state === "tired" ? (p.fitness ?? 100) < 70 : f.state === "ending" ? p.ends <= d.week + 8 : true)))
    .sort((a, b) => { const x = get(a), y = get(b); return (x < y ? -1 : x > y ? 1 : b.ovr[0] - a.ovr[0]) * dir; });
  const wagesLeft = d.wage_budget - d.wage_bill;

  return (
    <div className="scouting">
      <div ref={top} />
      <section className="facts squad-facts">
        <div className="fact"><span className="fact-label">Squad</span><div className="fact-body"><b>{d.players.length} / {d.squad_max}</b></div></div>
        <div className="fact"><span className="fact-label">Wages / week</span><div className="fact-body"><b>{money(d.wage_bill)}</b><span>players and staff</span></div></div>
        <div className="fact"><span className="fact-label">Wage budget</span><div className="fact-body"><b className={wagesLeft < 0 ? "neg" : ""}>{money(d.wage_budget)}</b><span>{money(wagesLeft)} left</span></div></div>
        <div className="fact"><span className="fact-label">Your scouting days</span><div className="fact-body"><b>{d.scout_days} / {d.scout_days_max}</b></div></div>
        <div className="fact"><span className="fact-label">Staff</span><div className="fact-body"><b>{d.staff_count} / {d.staff_limit}</b><Link to="/club/team/staff">Staff ›</Link></div></div>
      </section>
      {cmp.length > 0 && <Compare players={cmp.map((id) => byId[id]).filter(Boolean)} roles={roles} onRemove={toggle} onClear={() => setCmp([])} seed={d.seed} />}
      <section className="tile">
        <h3>Players<span>{rows.length} of {d.players.length} shown · tap a player for his card; + compares him at the top · <Link to="/club/scouting">find more in Scouting ›</Link></span></h3>
        <div className="filters-row">
          <input placeholder="Name" value={f.name} onChange={set("name")} aria-label="Name" size="10" />
          <select value={f.pos} onChange={set("pos")} aria-label="Position"><option value="">All positions</option>{["GK", "DF", "MF", "FW"].map((x) => <option key={x}>{x}</option>)}</select>
          <select value={f.foot} onChange={set("foot")} aria-label="Foot"><option value="">Any foot</option><option>right</option><option>left</option><option>both</option></select>
          <select value={f.contract} onChange={set("contract")} aria-label="Contract"><option value="">Any contract</option><option>amateur</option><option>semi-pro</option><option>pro</option></select>
          <select value={f.state} onChange={set("state")} aria-label="Availability"><option value="">Everyone</option><option value="fit">Available</option>
            <option value="out">Injured or banned</option><option value="tired">Below 70% fitness</option><option value="unhappy">Unhappy</option><option value="ending">Contract ending (8 wk)</option></select>
          <label>Age <input value={f.amin} onChange={set("amin")} inputMode="numeric" size="2" aria-label="Minimum age" />–<input value={f.amax} onChange={set("amax")} inputMode="numeric" size="2" aria-label="Maximum age" /></label>
          <label>Ovr ≥ <input value={f.omin} onChange={set("omin")} inputMode="numeric" size="2" aria-label="Minimum overall" /></label>
          {JSON.stringify(f) !== JSON.stringify(BLANK) && <button className="ghost mini" onClick={() => setF(BLANK)}>Clear filters</button>}
        </div>
        {d.players.length ? (
          <div className="tscroll list-scroll has-open"><table className="t scout-t">
            <thead><tr><th />{COLS.map(([key, label, , num]) => (
              <th key={key} className={(num ? "n " : "") + "sortable" + (k === key ? (dir > 0 ? " asc" : " desc") : "")}
                onClick={() => setSort([key, k === key ? -dir : num ? -1 : 1])}>{label}</th>))}</tr></thead>
            <tbody>{rows.map((p) => {
              const at = cmp.indexOf(p.id), out = p.injury_weeks > 0 || p.banned > 0;
              return (
                <React.Fragment key={p.id}>
                  <tr className={(at >= 0 ? "in-cmp" : "") + (open === p.id ? " open" : "")} onClick={() => setOpen(open === p.id ? null : p.id)}
                    style={at >= 0 ? { "--c": COLOURS[at] } : null} aria-expanded={open === p.id}>
                    <td><button className="cmp-dot" onClick={(e) => { e.stopPropagation(); toggle(p.id); }}
                      aria-label={at >= 0 ? `Remove ${p.name} from compare` : `Add ${p.name} to compare`}>{at >= 0 ? "✓" : "+"}</button></td>
                    <td><b className="nm">{lastFirst(p.name)}</b></td><td><span className={"pos pos-" + p.pos}>{p.pos}</span></td>
                    <td>{p.foot[0].toUpperCase()}</td><td className="n">{p.age}</td><td className="n"><span className="rating">{p.ovr[0]}</span></td>
                    <td className="n">{fmt(p.pot)}</td><td>{p.contract}</td><td className="n">{money(p.wage)}</td><td>{p.ends_when}</td>
                    <td className="n">{p.morale ?? "–"}</td><td className={"n" + ((p.happiness ?? 20) <= 5 ? " neg" : "")}>{p.happiness ?? "–"}</td>
                    <td className="n">{p.fitness ?? "–"}%</td>
                    <td className={out ? "neg" : ""}>{p.injury_weeks > 0 ? `${p.injury}, ${p.injury_weeks} wk` : p.banned > 0 ? `banned ${p.banned}` : ""}</td>
                    <td className="n">{p.apps}</td><td className="n">{p.goals}</td><td className="n">{p.rating ?? ""}</td>
                  </tr>
                  {open === p.id && <tr className="details-row"><td colSpan={COLS.length + 1}>
                    <Details p={p} roles={roles} seed={d.seed} inCmp={at >= 0} onToggle={toggle} /></td></tr>}
                </React.Fragment>);
            })}</tbody>
          </table></div>
        ) : <p className="muted">No players yet. Find some in <Link to="/club/scouting">Scouting</Link> and offer them a contract; weak amateurs often play for free.</p>}
      </section>
    </div>
  );
}
