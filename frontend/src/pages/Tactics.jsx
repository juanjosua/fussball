import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { footFit, getJSON, lastFirst, postForm } from "../api.js";
import { useApp } from "../App.jsx";

// The tactics screen: a pitch to drag players onto (or tap a player, then a position), roles and duties per position,
// team instructions and set pieces. Changes stay a draft until Save; ratings update as you go, using the same rule
// as the server (a role's attribute weights, reduced out of position).

const LINE = { GK: "gk", CB: "def", FB: "def", WB: "def", DM: "mid", CM: "mid", WM: "mid", AM: "att", W: "att", ST: "att" };
const SP = [["captain", "Captain"], ["vice_captain", "Vice-captain"], ["penalties", "Penalties"], ["free_kicks", "Free kicks"],
  ["corners_left", "Corners (left)"], ["corners_right", "Corners (right)"]];
const short = (label) => label.split(/[\s-]+/).map((w) => w[0]).join("").toUpperCase().slice(0, 3);
const surname = (n) => n.split(" ").slice(-1)[0];

export default function Tactics() {
  const loc = useLocation();
  const nav = useNavigate();
  const { refresh } = useApp();
  const tid = new URLSearchParams(loc.search).get("t");
  const [d, setD] = useState(null);
  const [draft, setDraft] = useState(null);
  const [dirty, setDirty] = useState(false);
  const [sel, setSel] = useState(null);  // {pid} picked from the list, or {slot} picked on the pitch
  const [tab, setTab] = useState("squad");
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback((id) => getJSON("/api/tactics" + (id ? `?t=${id}` : "")).then((x) => {
    setD(x);
    setDraft({ name: x.t.name, formation: x.t.formation, roles: { ...x.t.roles }, lineup: { ...x.t.lineup }, bench: [...x.t.bench],
      instructions: { ...x.t.instructions }, setpieces: { ...x.t.setpieces } });
    setDirty(false); setSel(null);
  }).catch((e) => setMsg({ err: true, text: e.status === 403 ? "Only the club's manager picks the team." : "Couldn't load the tactics." })), []);
  useEffect(() => { load(tid); }, [tid, load]);
  useEffect(() => { document.title = "Tactics · Fussball"; }, []);
  useEffect(() => { if (msg && !msg.err) { const t = setTimeout(() => setMsg(null), 2500); return () => clearTimeout(t); } }, [msg]);

  const byId = useMemo(() => Object.fromEntries((d?.squad || []).map((p) => [p.id, p])), [d]);
  const slots = d && draft ? d.formations[draft.formation] : [];

  const fit = (p, g) => (d.natural[p.position].includes(g) ? 1 : d.decent[p.position].includes(g) ? 0.85 : 0.6);
  const rate = (p, g, role, x = 50) => {
    const w = d.roles[g][role].weights; let s = 0, t = 0;
    for (const a in w) { s += p.attrs[a] * w[a]; t += w[a]; }
    return Math.round((s / t) * fit(p, g) * footFit(p.foot, g, role, x));
  };
  const unavailable = (p) => p.injury_weeks > 0 || p.banned > 0;

  if (msg?.err && !d) return <div className="tile err-tile"><h3>Tactics</h3><p>{msg.text}</p></div>;
  if (!d || !draft) return <div className="loading"><i /><i /><i /></div>;

  const change = (f) => { setDraft((x) => f({ ...x, roles: { ...x.roles }, lineup: { ...x.lineup }, bench: [...x.bench] })); setDirty(true); setMsg(null); };
  const where = (pid) => {
    for (const k in draft.lineup) if (draft.lineup[k] === pid) return k;
    const b = draft.bench.indexOf(pid); return b >= 0 ? "#" + (b + 1) : null;
  };
  const removeEverywhere = (x, pid) => {
    for (const k in x.lineup) if (x.lineup[k] === pid) delete x.lineup[k];
    x.bench = x.bench.map((b) => (b === pid ? "" : b));
  };
  // put a player in a position (slot key) or on the bench ("S3"); swaps with whoever is there
  const place = (pid, target) => change((x) => {
    const from = where(pid);
    const there = target.startsWith("#") ? x.bench[+target.slice(1) - 1] : x.lineup[target];
    removeEverywhere(x, pid);
    if (target.startsWith("#")) { const i = +target.slice(1) - 1; while (x.bench.length < i) x.bench.push(""); x.bench[i] = pid; }
    else x.lineup[target] = pid;
    if (there && there !== pid && from) {
      if (from.startsWith("#")) { const i = +from.slice(1) - 1; x.bench[i] = there; } else x.lineup[from] = there;
    }
    x.bench = x.bench.filter(Boolean);
    return x;
  });
  const takeOff = (pid) => change((x) => { removeEverywhere(x, pid); x.bench = x.bench.filter(Boolean); return x; });

  const tap = (target) => {
    if (sel?.pid) { place(sel.pid, target); setSel(null); return; }
    const pid = target.startsWith("#") ? draft.bench[+target.slice(1) - 1] : draft.lineup[target];
    if (sel?.slot && sel.slot !== target) {
      const other = sel.slot.startsWith("#") ? draft.bench[+sel.slot.slice(1) - 1] : draft.lineup[sel.slot];
      if (other) { place(other, target); setSel(null); return; }
    }
    setSel(sel?.slot === target ? null : { slot: target, pid: null });
    if (!target.startsWith("#")) setTab("role");
    void pid;
  };
  const drag = (pid) => (e) => { e.dataTransfer.setData("text/plain", pid); e.dataTransfer.effectAllowed = "move"; };
  const drop = (target) => (e) => { e.preventDefault(); const pid = e.dataTransfer.getData("text/plain"); if (pid) place(pid, target); };

  const bestXI = () => change((x) => {
    const pool = d.squad.filter((p) => !unavailable(p));
    const pairs = [];
    d.formations[x.formation].forEach(([key, g, sx]) => pool.forEach((p) => pairs.push([rate(p, g, x.roles[key][0], sx), key, p.id])));
    pairs.sort((a, b) => b[0] - a[0]);
    const used = new Set(); x.lineup = {};
    for (const [, key, pid] of pairs) if (!x.lineup[key] && !used.has(pid)) { x.lineup[key] = pid; used.add(pid); }
    x.bench = pool.filter((p) => !used.has(p.id)).sort((a, b) => b.overall - a.overall).slice(0, d.bench).map((p) => p.id);
    return x;
  });
  const setFormation = (f) => change((x) => {
    const old = d.formations[x.formation], next = d.formations[f];
    const players = old.map(([k]) => x.lineup[k]).filter(Boolean);
    x.formation = f;
    x.roles = Object.fromEntries(next.map(([k, g]) => {
      const keep = f === d.t.formation ? d.t.roles[k] : null;
      const r = Object.keys(d.roles[g])[0];
      return [k, keep || [r, d.roles[g][r].duties[0]]];
    }));
    // the same players, each moved to the new position that suits him best
    const pairs = [];
    next.forEach(([k, g, sx]) => players.forEach((pid) => pairs.push([rate(byId[pid], g, x.roles[k][0], sx), k, pid])));
    pairs.sort((a, b) => b[0] - a[0]);
    const used = new Set(); x.lineup = {};
    for (const [, k, pid] of pairs) if (!x.lineup[k] && !used.has(pid)) { x.lineup[k] = pid; used.add(pid); }
    return x;
  });

  const ratings = slots.map(([k, g, sx]) => (draft.lineup[k] && byId[draft.lineup[k]] ? rate(byId[draft.lineup[k]], g, draft.roles[k][0], sx) : 0));
  const strength = slots.length ? Math.round(ratings.reduce((a, b) => a + b, 0) / slots.length) : 0;
  const fam = draft.formation === d.t.formation ? d.t.familiarity : d.t.familiarity * d.keeps;
  const effective = Math.round(strength * (0.85 + 0.15 * fam));

  const post = async (url, data) => {
    setBusy(true);
    try {
      const r = await postForm(url, data);
      const html = await r.text();
      if (!r.redirected) {
        const m = html.match(/class="panel err">([\s\S]*?)<\/div>/);
        setMsg({ err: true, text: m ? m[1].replace(/<[^>]+>/g, "").trim() : "That didn't work." });
        return null;
      }
      refresh();
      return new URL(r.url);
    } finally { setBusy(false); }
  };
  const save = async () => {
    const f = { tid: d.t.id, name: draft.name, formation: draft.formation, marking: draft.setpieces.marking || "zonal" };
    slots.forEach(([k]) => { f["role_" + k] = draft.roles[k][0]; f["duty_" + k] = draft.roles[k][1]; f["player_" + k] = draft.lineup[k] || ""; });
    for (let i = 0; i < d.bench; i++) f["bench_" + i] = draft.bench[i] || "";
    Object.keys(d.instructions).forEach((k) => { f[k] = draft.instructions[k]; });
    SP.forEach(([k]) => { f[k] = draft.setpieces[k] || ""; });
    if (await post("/club/tactics/save", f)) { setMsg({ text: "Tactic saved." }); load(d.t.id); }
  };
  const goTo = (id) => { if (dirty && !confirm("Leave without saving your changes?")) return; nav(`/club/team/tactics?t=${id}`); };
  const action = async (name, extra) => {
    const u = await post(`/club/tactics/${name}`, { tid: d.t.id, ...extra });
    if (!u) return;
    const id = u.searchParams.get("t");
    if (id && id !== String(d.t.id)) nav(`/club/team/tactics?t=${id}`); else load(d.t.id);
  };

  const selSlot = sel?.slot && !sel.slot.startsWith("#") ? slots.find(([k]) => k === sel.slot) : null;
  const sorted = [...d.squad].sort((a, b) => {
    const wa = where(a.id), wb = where(b.id);
    const order = (w) => (w == null ? 2000 : w.startsWith("#") ? 1000 + +w.slice(1) : slots.findIndex(([k]) => k === w));
    return order(wa) - order(wb) || b.overall - a.overall;
  });

  return (
    <div className="tactics">
      <div className="tac-bar tile">
        <select value={d.t.id} onChange={(e) => goTo(e.target.value)} aria-label="Tactic">
          {d.tactics.map((x) => <option key={x.id} value={x.id}>{x.active ? "★ " : ""}{x.name}</option>)}
        </select>
        <select value={draft.formation} onChange={(e) => setFormation(e.target.value)} aria-label="Formation">
          {Object.keys(d.formations).map((f) => <option key={f}>{f}</option>)}
        </select>
        <div className="tac-nums">
          <span>XI <b>{strength}</b></span><span>Fam. <b>{Math.round(fam * 100)}%</b></span><span>Eff. <b>{effective}</b></span>
          <span className="was">was {d.effective}</span>
        </div>
        <button className="ghost" onClick={bestXI}>Best XI</button>
        {!d.t.active && <button className="ghost" onClick={() => action("activate")} disabled={busy || dirty} title={dirty ? "Save first" : ""}>Make main</button>}
        <details className="more">
          <summary className="ghost">⋯</summary>
          <div className="menu">
            <button onClick={() => action("duplicate")} disabled={busy}>Duplicate</button>
            <button onClick={() => { const n = prompt("Name for the new tactic", "New tactic"); if (n) action("new", { name: n, formation: draft.formation }); }} disabled={busy}>New tactic</button>
            {!d.t.active && <button onClick={() => confirm("Delete this tactic?") && action("delete")} disabled={busy}>Delete</button>}
            <label>Name <input value={draft.name} onChange={(e) => change((x) => ({ ...x, name: e.target.value }))} maxLength={40} /></label>
          </div>
        </details>
        <button className={"save" + (dirty ? " on" : "")} onClick={save} disabled={busy || !dirty}>{dirty ? "Save" : "Saved"}</button>
      </div>
      {msg && <div className={"tac-msg" + (msg.err ? " err" : "")}>{msg.text}</div>}

      <div className="tac-grid">
        <section className="tile tac-pitch-tile">
          <div className="tac-pitch" onDragOver={(e) => e.preventDefault()}>
            <div className="tp-lines"><i className="box b1" /><i className="box b2" /><i className="half" /><i className="circle" /></div>
            {slots.map(([k, g, x, y], i) => {
              const p = byId[draft.lineup[k]];
              const role = d.roles[g][draft.roles[k][0]];
              return (
                <div key={k} className={"tp-slot " + LINE[g] + (p ? " filled" : "") + (sel?.slot === k ? " sel" : "") + (p && unavailable(p) ? " out" : "")}
                  style={{ left: x + "%", top: (100 - y) * 0.9 + 3 + "%" }} draggable={!!p} onDragStart={p ? drag(p.id) : undefined}
                  onDragOver={(e) => e.preventDefault()} onDrop={drop(k)} onClick={() => tap(k)} title={`${k}: ${role.label} (${draft.roles[k][1]})`}>
                  <span className="tp-role">{short(role.label)}<em>{draft.roles[k][1][0].toUpperCase()}</em></span>
                  <span className="tp-rate">{p ? ratings[i] : "–"}</span>
                  <span className="tp-name">{p ? surname(p.name) : k}</span>
                  {p && fit(p, g) < 1 && <span className="tp-fit">{Math.round(fit(p, g) * 100)}%</span>}
                  {p && footFit(p.foot, g, draft.roles[k][0], x) < 1 && <span className="tp-foot" title={`${p.foot}-footed: wrong side for this role`}>foot</span>}
                </div>);
            })}
          </div>
          <div className="tp-bench">
            {Array.from({ length: d.bench }, (_, i) => {
              const key = "#" + (i + 1), p = byId[draft.bench[i]];
              return (
                <div key={key} className={"tp-sub" + (p ? " filled" : "") + (sel?.slot === key ? " sel" : "")} draggable={!!p} onDragStart={p ? drag(p.id) : undefined}
                  onDragOver={(e) => e.preventDefault()} onDrop={drop(key)} onClick={() => tap(key)}>
                  <b>{key.replace("#", "S")}</b><span>{p ? surname(p.name) : "—"}</span>{p && <em>{p.position}</em>}
                </div>);
            })}
          </div>
        </section>

        <section className="tile tac-side">
          <div className="tabs-mini">
            {[["squad", "Squad"], ["role", "Role"], ["instructions", "Instructions"], ["setpieces", "Set pieces"], ["advice", "Advice"]].map(([k, l]) => (
              <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}{k === "advice" && d.notes.length ? ` (${d.notes.length})` : ""}</button>))}
          </div>

          {tab === "squad" && <div className="tscroll tac-list" onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => { e.preventDefault(); const pid = e.dataTransfer.getData("text/plain"); if (pid) takeOff(pid); }}>
            <table className="t">
              <thead><tr><th>Pkd</th><th>Pos</th><th>Name</th><th className="n">Role</th><th className="n">Ovr</th><th className="n">Fit</th><th className="n">Mor</th></tr></thead>
              <tbody>{sorted.map((p) => {
                const w = where(p.id), slot = w && !w.startsWith("#") ? slots.find(([k]) => k === w) : null;
                return (
                  <tr key={p.id} draggable onDragStart={drag(p.id)} onClick={() => setSel(sel?.pid === p.id ? null : { pid: p.id })}
                    className={(sel?.pid === p.id ? "picked " : "") + (unavailable(p) ? "out" : "")}>
                    <td><span className={"pk " + (slot ? LINE[slot[1]] : w ? "sub" : "")}>{w ? w.replace("#", "S") : "–"}</span></td>
                    <td><span className={"pos pos-" + p.position}>{p.position}</span></td>
                    <td>{lastFirst(p.name)}<span className="foot-mini" title={`${p.foot} foot`}>{p.foot[0].toUpperCase()}</span>{p.injury_weeks > 0 && <span className="inj" title={p.injury}> ✚{p.injury_weeks}w</span>}{p.banned > 0 && <span className="inj"> ban</span>}</td>
                    <td className="n">{slot ? <span className="rating">{rate(p, slot[1], draft.roles[slot[0]][0], slot[2])}</span> : ""}</td>
                    <td className="n">{p.overall}</td><td className="n">{p.fitness ?? "–"}%</td><td className="n">{p.morale ?? "–"}</td>
                  </tr>);
              })}</tbody>
            </table>
            <p className="muted">Drag a player to a position or the bench, or tap him, then tap the spot. Drag him back here to leave him out.</p>
          </div>}

          {tab === "role" && (selSlot ? (() => {
            const [k, g, sx] = selSlot, [role, duty] = draft.roles[k], p = byId[draft.lineup[k]];
            return (
              <div className="role-ed">
                <h4>{k} {p ? "· " + p.name : "· empty"}</h4>
                <label>Role <select value={role} onChange={(e) => change((x) => { const r = e.target.value; x.roles[k] = [r, d.roles[g][r].duties.includes(duty) ? duty : d.roles[g][r].duties[0]]; return x; })}>
                  {Object.entries(d.roles[g]).map(([rk, rv]) => <option key={rk} value={rk}>{rv.label}{p ? ` (${rate(p, g, rk, sx)})` : ""}</option>)}</select></label>
                <label>Duty <select value={duty} onChange={(e) => change((x) => { x.roles[k] = [role, e.target.value]; return x; })}>
                  {d.roles[g][role].duties.map((du) => <option key={du}>{du}</option>)}</select></label>
                <p className="muted">Key attributes: {Object.keys(d.roles[g][role].weights).join(", ")}.</p>
                {p && <button className="ghost" onClick={() => { takeOff(p.id); setSel(null); }}>Take {surname(p.name)} out</button>}
                <h4>Best for this role</h4>
                <ol className="best">{d.squad.filter((q) => !unavailable(q)).map((q) => [rate(q, g, role, sx), q]).sort((a, b) => b[0] - a[0]).slice(0, 5).map(([v, q]) => (
                  <li key={q.id}><button className="linkbtn" onClick={() => place(q.id, k)}>{lastFirst(q.name)}</button><b>{v}</b><span className="muted">{(where(q.id) || "").replace("#", "S")}</span></li>))}</ol>
              </div>);
          })() : <p className="muted">Tap a position on the pitch to change its role and duty.</p>)}

          {tab === "instructions" && <div className="ins-grid">
            {Object.entries(d.instructions).map(([k, opts]) => (
              <label key={k}><span>{k.replace(/_/g, " ")}</span>
                <select value={draft.instructions[k]} onChange={(e) => change((x) => ({ ...x, instructions: { ...x.instructions, [k]: e.target.value } }))}>
                  {opts.map((o) => <option key={o}>{o}</option>)}</select></label>))}
            <p className="muted">Each instruction you change costs a little familiarity; a new formation keeps only {Math.round(d.keeps * 100)}%.</p>
          </div>}

          {tab === "setpieces" && <div className="ins-grid">
            {SP.map(([k, l]) => (
              <label key={k}><span>{l}</span>
                <select value={draft.setpieces[k] || ""} onChange={(e) => change((x) => ({ ...x, setpieces: { ...x.setpieces, [k]: e.target.value || null } }))}>
                  <option value="">—</option>{d.squad.map((p) => <option key={p.id} value={p.id}>{lastFirst(p.name)} ({p.position}, {p.foot} foot)</option>)}</select></label>))}
            <label><span>Marking at set pieces</span>
              <select value={draft.setpieces.marking || "zonal"} onChange={(e) => change((x) => ({ ...x, setpieces: { ...x.setpieces, marking: e.target.value } }))}>
                {d.marking.map((m) => <option key={m}>{m}</option>)}</select></label>
          </div>}

          {tab === "advice" && <div>
            <h4>{d.assistant ? `Assistant ${d.assistant} says` : "Your own read"}</h4>
            {d.notes.length ? <ul className="notes">{d.notes.map((n, i) => <li key={i}>{n}</li>)}</ul> : <p className="muted">Nothing worrying.</p>}
            <p className="muted">Advice is about the saved tactic. Save to hear about your changes.{!d.assistant && " An assistant manager with good tactical knowledge would spot more."}</p>
          </div>}
        </section>
      </div>
    </div>
  );
}
