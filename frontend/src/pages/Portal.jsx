import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getJSON, lastFirst, money, postForm } from "../api.js";
import { useApp } from "../App.jsx";

const Crest = ({ html, size }) => <span className="crest-box" style={size ? { width: size, height: size } : null} dangerouslySetInnerHTML={{ __html: html }} />;
const Form = ({ form }) => (
  <span className="form">{(form || []).slice(-5).map((f, i) => <i key={i} className={"f-" + f}>{f}</i>)}</span>
);

function Fact({ label, children, to }) {
  const body = <><span className="fact-label">{label}</span><div className="fact-body">{children}</div></>;
  return to ? <Link to={to} className="fact">{body}</Link> : <div className="fact">{body}</div>;
}

let lastPortal = null;  // the previous dashboard, shown while the fresh one loads
export const forgetPortal = () => { lastPortal = null; };

export default function Portal() {
  const { me } = useApp();
  const [d, setD] = useState(lastPortal);
  const [err, setErr] = useState(null);
  useEffect(() => { getJSON("/api/portal").then((x) => { lastPortal = x; setD(x); }).catch((e) => setErr(e.status)); }, []);
  useEffect(() => { if (d) document.title = d.club.name + " · Fussball"; }, [d]);
  if (err) return <div className="tile"><h3>No club yet</h3><p className="muted">Found a club from the <Link to={`/w/${me?.seed || "fussball"}`}>world map</Link>.</p></div>;
  if (!d) return <div className="loading"><i /><i /><i /></div>;
  const seed = me?.seed, c = d.club, last = d.recent[0], todo = d.checklist.filter((x) => !x.done);
  const lastMine = last && (last.home_name === c.name);
  const unseen = last && !watched().includes(last.id) && me?.club && me.club.week - last.week <= 1;
  return (
    <div className="portal">
      {unseen && <Link to={`/w/${seed}/match/${last.id}`} className="matchday tile">
        <span className="md-tag">Match day</span>
        <span className="md-teams">{last.home_name} <b>v</b> {last.away_name}</span>
        <span className="md-cta">▶ Watch the match</span>
      </Link>}
      <section className="club-head tile">
        <Crest html={c.crest} />
        <div className="club-id">
          <h1>{c.name}</h1>
          <span className="muted">{c.trail.slice(-3).join(" · ")}</span>
        </div>
        <div className="kit" aria-hidden="true">
          <svg viewBox="0 0 40 40"><path d="M12 4 4 9l3 8 4-2v21h18V15l4 2 3-8-8-5c-1 3-4 4-8 4s-7-1-8-4Z" fill={c.colours[0]} stroke="#0008" />
            <path d="M11 22h18v5H11z" fill={c.colours[1]} /></svg>
          <svg viewBox="0 0 40 40"><path d="M12 4 4 9l3 8 4-2v21h18V15l4 2 3-8-8-5c-1 3-4 4-8 4s-7-1-8-4Z" fill={c.colours[1]} stroke="#0008" />
            <path d="M11 22h18v5H11z" fill={c.colours[0]} /></svg>
        </div>
        <div className="head-facts">
          <div><span>Form</span><Form form={c.form} /></div>
          <div><span>Reputation</span><b>{c.reputation}</b></div>
          <div><span>Members</span><b>{c.members.toLocaleString()}</b></div>
          <div><span>Ground</span><b>{c.capacity?.toLocaleString?.() ?? c.capacity}</b></div>
          <div><span>Balance</span><b className={c.balance < 0 ? "neg" : ""}>{money(c.balance)}</b></div>
        </div>
      </section>

      <section className="facts">
        <Fact label="League position" to={d.league ? `/w/${seed}/league/${d.league.id}` : null}>
          {d.position ? <><b className="big">{ordinal(d.position.pos)}</b><span>{d.league.name}</span></> : <span className="muted">No league yet</span>}
        </Fact>
        <Fact label="Last result" to={last ? `/w/${seed}/match/${last.id}` : null}>
          {last ? <><b className="score"><ResultDot m={last} name={c.name} /> {lastMine ? `${last.home_goals} - ${last.away_goals}` : `${last.away_goals} - ${last.home_goals}`}</b>
            <span>{lastMine ? "v " + last.away_name : "at " + last.home_name}</span><span className="watch">▶ Watch the match</span></> : <span className="muted">Not played yet</span>}
        </Fact>
        <Fact label={"Next match" + (d.next ? " · " + d.next.when : "")}>
          {d.next ? <><span className="vs"><Crest html={d.next.home.crest} size={22} /><Crest html={d.next.away.crest} size={22} /></span>
            <span>{d.next.home.id === c.id ? "v " + d.next.away.name : "at " + d.next.home.name}{d.next.derby ? " · derby" : ""}</span>
            <span className="odds">W {d.next.home.id === c.id ? d.next.odds.home : d.next.odds.away}% · D {d.next.odds.draw}%</span></> : <span className="muted">Nothing scheduled</span>}
        </Fact>
        <Fact label="Top scorer">{d.leaders.goals ? <><b>{d.leaders.goals.name}</b><span>{d.leaders.goals.goals} goals</span></> : <span className="muted">–</span>}</Fact>
        <Fact label="Most assists">{d.leaders.assists ? <><b>{d.leaders.assists.name}</b><span>{d.leaders.assists.assists} assists</span></> : <span className="muted">–</span>}</Fact>
        <Fact label="Highest rating">{d.leaders.rating ? <><b>{d.leaders.rating.name}</b><span>{d.leaders.rating.rating}</span></> : <span className="muted">–</span>}</Fact>
      </section>

      <div className="tiles">
        <section className="tile wide">
          <h3><Link to="/club/team">First team</Link><span>{d.squad.length} players</span></h3>
          <div className="tscroll"><table className="t">
            <thead><tr><th>Pos</th><th>Name</th><th className="n">Ovr</th><th className="n">Fit</th><th className="n">Mor</th><th className="n">Apps</th></tr></thead>
            <tbody>{d.squad.map((p) => (
              <tr key={p.id}><td><span className={"pos pos-" + p.position}>{p.position}</span></td>
                <td><Link to={`/w/${seed}/p/${p.id}`}>{lastFirst(p.name)}</Link><span className="foot-mini" title={`${p.foot} foot`}>{p.foot[0].toUpperCase()}</span>{p.injury && <span className="inj" title={p.injury}>✚</span>}</td>
                <td className="n"><span className="rating">{p.overall}</span></td><td className="n">{p.fitness ?? "–"}%</td>
                <td className="n">{p.morale ?? "–"}</td><td className="n">{p.apps}</td></tr>))}</tbody>
          </table></div>
        </section>

        <section className="tile wide">
          <h3>{d.league ? <Link to={`/w/${seed}/league/${d.league.id}`}>{d.league.name}</Link> : "League"}</h3>
          {d.table.length ? <div className="tscroll"><table className="t">
            <thead><tr><th className="n">#</th><th>Club</th><th className="n">P</th><th className="n">W</th><th className="n">D</th><th className="n">L</th><th className="n">GD</th><th className="n">Pts</th></tr></thead>
            <tbody>{d.table.map((t) => (
              <tr key={t.id} className={t.me ? "me" : ""}><td className="n">{t.pos}</td><td><Link to={`/w/${seed}/club/${t.id}`}>{t.name}</Link></td>
                <td className="n">{t.p}</td><td className="n">{t.w}</td><td className="n">{t.d}</td><td className="n">{t.l}</td>
                <td className="n">{t.gd > 0 ? "+" + t.gd : t.gd}</td><td className="n"><b>{t.pts}</b></td></tr>))}</tbody>
          </table></div> : <p className="muted">Register for the qualifier to get into a league.</p>}
        </section>

        {d.next?.opponent && (() => { const o = d.next.opponent, diff = o.mine - o.strength; return (
          <section className="tile">
            <h3><Link to={`/w/${seed}/club/${o.id}`}>Next opposition</Link><span>{d.next.when}</span></h3>
            <div className="opp-head"><Crest html={o.id === d.next.home.id ? d.next.home.crest : d.next.away.crest} size={36} />
              <div><b>{o.name}</b><span className="muted">{o.position ? ordinal(o.position) + " in the league · " : ""}{o.goals} league goals</span></div></div>
            <div className="kv">
              <span>Form</span><b><Form form={o.form} /></b>
              <span>Shape</span><b>{o.formation}</b>
              <span>Approach</span><b style={{ textTransform: "capitalize" }}>{o.mentality}, {o.pressing} press</b>
              <span>Their strength</span><b>{o.strength}</b>
              <span>Yours</span><b className={diff >= 0 ? "pos" : "neg"}>{o.mine} ({diff >= 0 ? "+" : ""}{diff})</b>
              <span>Head to head</span><b>{d.next.h2h.w + d.next.h2h.d + d.next.h2h.l ? `W${d.next.h2h.w} D${d.next.h2h.d} L${d.next.h2h.l}` : "first meeting"}
                {d.next.h2h.last.map((x) => <Link key={x.id} to={`/w/${seed}/match/${x.id}`} className={"rdot f-" + x.r} title={x.score} style={{ marginLeft: 3 }}>{x.r}</Link>)}</b>
            </div>
            <div className="talks"><span className="fact-label">Team talk</span>
              {Object.entries(d.next.talks).map(([k, label]) => (
                <button key={k} className={"ghost mini" + (d.next.talk === k ? " on" : "")} aria-pressed={d.next.talk === k}
                  onClick={async () => { await postForm("/club/team-talk", { talk: k }); getJSON("/api/portal").then((x) => { lastPortal = x; setD(x); }); }}>{label}</button>))}
            </div>
            <p className="muted">{d.next.talk ? "Your talk is given just before kick-off. " : "Pick a talk for just before kick-off: underdogs respond to being fired up, favourites to high demands, tense games to calm heads. "}
            {diff >= 5 ? "You should be favourites: keep it tight and don't let them settle." : diff <= -5 ? "They're stronger on paper: a compact, counter-attacking plan might suit." : "Evenly matched on paper: small details will decide it."}</p>
          </section>); })()}

        <section className="tile">
          <h3><Link to="/club/calendar">Fixtures &amp; events</Link></h3>
          <ul className="list">
            {d.recent.slice(0, 3).map((m) => (
              <li key={"m" + m.id}><Link to={`/w/${seed}/match/${m.id}`}><span className="when">W{m.week}</span>
                <span className="grow">{m.home_name} <b>{m.home_goals}-{m.away_goals}</b> {m.away_name}</span>
                <ResultDot m={m} name={c.name} /></Link></li>))}
            {d.coming.map((e, i) => (
              <li key={"e" + i}>{e.link ? <Link to={e.link}><Coming e={e} /></Link> : <div><Coming e={e} /></div>}</li>))}
          </ul>
        </section>

        {(() => { const soon = d.squad.filter((p) => p.ends - d.week <= 8).sort((a, b) => a.ends - b.ends); return soon.length > 0 && (
          <section className="tile">
            <h3><Link to="/club/team">Contracts ending</Link><span>within 8 weeks</span></h3>
            <ul className="list">{soon.map((p) => (
              <li key={p.id}><Link to={`/w/${seed}/p/${p.id}`}><span className={"pos pos-" + p.position}>{p.position}</span><span className="grow">{lastFirst(p.name)}</span>
                <span className="muted">{p.contract}</span><span className={p.ends - d.week <= 3 ? "neg" : ""}>{p.ends - d.week <= 0 ? "ends now" : `${p.ends - d.week} wk`}</span></Link></li>))}</ul>
            <p className="muted">Open a player to offer him a new contract before he can walk away for nothing.</p>
          </section>); })()}

        {(() => { const sad = d.squad.filter((p) => p.happiness != null && p.happiness <= 8).sort((a, b) => a.happiness - b.happiness); return sad.length > 0 && (
          <section className="tile">
            <h3><Link to="/club/team">Unhappy players</Link><span>{sad.length}</span></h3>
            <ul className="list">{sad.map((p) => (
              <li key={p.id}><Link to={`/w/${seed}/p/${p.id}`}><span className={"pos pos-" + p.position}>{p.position}</span><span className="grow">{lastFirst(p.name)}</span>
                <span className="muted">{p.mood || "unsettled"}</span><b className={p.happiness <= 5 ? "neg" : ""}>{p.happiness}/20</b></Link></li>))}</ul>
            <p className="muted">Unhappy amateurs walk out at 3/20. Open a player to talk to him or offer a better contract.</p>
          </section>); })()}

        {d.gains.length > 0 && (
          <section className="tile">
            <h3><Link to="/club/team/training">Training report</Link><span>last week</span></h3>
            <ul className="list">{d.gains.slice(0, 8).map((g) => (
              <li key={g.id}><Link to={`/w/${seed}/p/${g.id}`}><span className={"pos pos-" + g.position}>{g.position}</span><span className="grow">{lastFirst(g.name)}</span>
                <span className="muted">{Object.entries(g.changes).map(([a, v]) => `${a} ${v > 0 ? "+" : ""}${v}`).join(", ")}</span>
                {g.delta !== 0 && <b className={g.delta > 0 ? "pos" : "neg"}>{g.delta > 0 ? "+" : ""}{g.delta}</b>}</Link></li>))}</ul>
          </section>)}

        {(() => { const out = d.squad.filter((p) => p.injury_weeks > 0 || p.banned > 0 || (p.fitness ?? 100) < 70); return out.length > 0 && (
          <section className="tile">
            <h3><Link to="/club/team">Unavailable &amp; doubtful</Link><span>{out.length}</span></h3>
            <ul className="list">{out.map((p) => (
              <li key={p.id}><Link to={`/w/${seed}/p/${p.id}`}><span className={"pos pos-" + p.position}>{p.position}</span><span className="grow">{lastFirst(p.name)}</span>
                <span className={p.injury_weeks || p.banned ? "neg" : "muted"}>{p.injury_weeks > 0 ? `${p.injury}, ${p.injury_weeks} wk` : p.banned > 0 ? `banned ${p.banned} match${p.banned > 1 ? "es" : ""}` : `${p.fitness}% fit`}</span></Link></li>))}</ul>
          </section>); })()}

        <section className="tile">
          <h3><Link to="/club/notifications">Inbox</Link>{me?.club?.unread ? <span className="badge">{me.club.unread} new</span> : null}</h3>
          <ul className="list">
            {d.notes.length ? d.notes.map((n) => (
              <li key={n.id}>{n.link ? <Link to={n.link}><Note n={n} /></Link> : <div><Note n={n} /></div>}</li>))
              : <li className="muted">Nothing new.</li>}
          </ul>
        </section>

        <section className="tile">
          <h3><Link to={`/w/${seed}/news`}>World news</Link></h3>
          <ul className="list">
            {d.news.map((n, i) => (
              <li key={i}>{n.link ? <Link to={n.link}><span className="when">W{n.week}</span><span className="grow">{n.text}</span></Link>
                : <div><span className="when">W{n.week}</span><span className="grow">{n.text}</span></div>}</li>))}
          </ul>
        </section>

        <section className="tile">
          <h3>Season objective{d.objective && d.on_track != null && <span className={d.on_track ? "pos" : "neg"}>{d.on_track ? "on track" : "off track"}{d.position ? ` · ${ordinal(d.position.pos)} now` : ""}</span>}</h3>
          {me?.club?.roles?.includes("owner") ? (
            <div className="talks">{Object.entries(d.objectives).map(([k, label]) => (
              <button key={k} className={"ghost mini" + (d.objective === k ? " on" : "")} aria-pressed={d.objective === k}
                onClick={async () => { await postForm("/club/objective", { objective: d.objective === k ? "" : k }); getJSON("/api/portal").then((x) => { lastPortal = x; setD(x); }); }}>{label}</button>))}</div>
          ) : <p>{d.objective ? d.objectives[d.objective] : "The owner hasn't set one."}</p>}
          <p className="muted">Judged at the end of the season: hitting the target lifts the club's reputation (more for bolder targets); missing it costs a little.</p>
        </section>

        <section className="tile">
          <h3><Link to="/club/business">Money</Link></h3>
          <div className="kv">
            <span>Club balance</span><b className={d.money.balance < 0 ? "neg" : ""}>{money(d.money.balance)}</b>
            <span>Wages / week</span><b>{money(d.money.wages)}</b>
            <span>Wage budget</span><b>{money(d.money.wage_budget)}</b>
            <span>Profit this season</span><b className={d.money.season_profit < 0 ? "neg" : "pos"}>{money(d.money.season_profit, true)}</b>
            <span>Your own cash</span><b>{money(d.money.owner_cash)}</b>
          </div>
          <div className="meter"><i style={{ width: Math.min(100, d.money.wage_budget ? 100 * d.money.wages / d.money.wage_budget : 0) + "%" }} /></div>
          <span className="muted">Wage budget used</span>
        </section>

        <section className="tile">
          <h3>This week<span>{d.time_left} left</span></h3>
          {todo.length > 0 && <ul className="list checklist">{todo.map((t) => <li key={t.text}><Link to={t.link}><span className="box" />{t.text}</Link></li>)}</ul>}
          <ul className="list">{d.managers.map((m) => (
            <li key={m.name}><div><span className={"dot " + (m.ready ? "ok" : "")} /><span className="grow">{m.name}{m.username ? ` (${m.username})` : ""}{m.me ? " · you" : ""}</span>
              <span className="muted">{m.ready ? "ready" : "thinking"}</span></div></li>))}</ul>
          <p className="muted">Press Continue when your week's work is done. The week moves on when every manager is ready, or when time runs out.</p>
          <Link to="/club?desk=1" className="btn">Manager's desk</Link>
        </section>
      </div>
    </div>
  );
}

export function watched() { try { return JSON.parse(localStorage.getItem("watched") || "[]"); } catch (e) { return []; } }
function ordinal(n) { const s = ["th", "st", "nd", "rd"], v = n % 100; return n + (s[(v - 20) % 10] || s[v] || s[0]); }
function ResultDot({ m, name }) {
  const mine = m.home_name === name ? [m.home_goals, m.away_goals] : [m.away_goals, m.home_goals];
  const r = mine[0] > mine[1] ? "W" : mine[0] < mine[1] ? "L" : "D";
  return <i className={"rdot f-" + r}>{r}</i>;
}
const Coming = ({ e }) => <><span className="when">W{e.week}</span><span className="ico">{e.icon}</span><span className="grow">{e.text}</span></>;
const Note = ({ n }) => <><span className="when">W{n.week}</span><span className={"grow" + (n.read ? "" : " unread")}>{n.text}</span></>;
