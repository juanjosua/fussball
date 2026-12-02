import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { forgetKept } from "./kept.js";
import { Link, useLocation, useNavigate, useNavigationType } from "react-router-dom";
import { getJSON, money, postForm } from "./api.js";
import Legacy, { forgetPages } from "./pages/Legacy.jsx";
import Portal, { forgetPortal } from "./pages/Portal.jsx";
import Match from "./pages/Match.jsx";
import Tactics from "./pages/Tactics.jsx";
import Scouting from "./pages/Scouting.jsx";
import Squad from "./pages/Squad.jsx";
import Search from "./Search.jsx";

export const Ctx = createContext(null);
export const useApp = () => useContext(Ctx);

// The menu: sections across the top, their pages along the second row.
function menu(me) {
  const seed = me?.seed || "fussball", c = me?.club, roles = c?.roles || [];
  const owner = roles.includes("owner"), manager = roles.includes("manager");
  const m = [];
  if (c) {
    m.push({ key: "portal", label: "Portal", items: [
      ["Overview", "/club"], ["Calendar", "/club/calendar"], ["Inbox", "/club/notifications"], ["Desk", "/club?desk=1"]] });
    if (manager) {
      m.push({ key: "squad", label: "Squad", items: [["Players", "/club/team"], ["Academy", "/club/team/academy"]] });
      m.push({ key: "tactics", label: "Tactics", items: [["Team shape", "/club/team/tactics"], ["Classic view", "/club/team/tactics?classic=1"]] });
      m.push({ key: "recruit", label: "Recruitment", items: [["Scouting", "/club/scouting"], ["Send scouts", `/w/${seed}/${c.district}`], ["Transfers", "/club/team/transfers"],
        ["Transfer list", `/w/${seed}/transfer-list`]] });
      m.push({ key: "training", label: "Training", items: [["Training", "/club/team/training"], ["Staff", "/club/team/staff"]] });
    }
    if (owner) m.push({ key: "club", label: "Club", items: [["Finance", "/club/business"], ["Bank", "/club/business/bank"],
      ["Property", "/club/business/property"], ["Facilities", "/club/business/facilities"], ["Sponsors", "/club/business/sponsors"],
      ["Stock market", "/club/business/market"], ["Profile", `/w/${seed}/club/${c.id}`]] });
  }
  const world = [["News & chat", `/w/${seed}/news`], ["Map", `/w/${seed}/map`], ["Rankings", `/w/${seed}/rankings`], ["Guide", "/guide"]];
  if (me?.user) world.push(["Account", "/account"]);
  if (me?.user?.admin) world.push(["Admin", "/admin"]);
  m.push({ key: "world", label: "World", items: world });
  return m;
}

function sectionFor(m, loc) {
  const here = loc.pathname + loc.search;
  let best = null, len = -1;
  for (const s of m) for (const [, href] of s.items) {
    const [p, q] = href.split("?");
    const ok = q ? here === href : (loc.pathname === p || loc.pathname.startsWith(p + "/")) && !(p === "/club" && loc.search.includes("desk"));
    if (ok && p.length + (q ? 100 : 0) > len) { best = { s, href }; len = p.length + (q ? 100 : 0); }
  }
  return best;
}

function TopBar({ me, m, active, onReady, busy }) {
  const nav = useNavigate();
  const c = me?.club;
  return (
    <header className="top">
      <div className="top-nav-btns">
        <button className="ghost sq" onClick={() => nav(-1)} aria-label="Back">‹</button>
        <button className="ghost sq" onClick={() => nav(1)} aria-label="Forward">›</button>
      </div>
      <Link to={c ? "/club" : `/w/${me?.seed || "fussball"}`} className="top-crest" aria-label="Home">
        {c ? <span dangerouslySetInnerHTML={{ __html: c.crest }} /> : <img src="/static/logo.png" alt="" />}
      </Link>
      <nav className="sections" aria-label="Sections">
        {m.map((s) => { const n = [...new Set(s.items.map(([, href]) => href.split("?")[0]))].reduce((t, page) => t + (me?.club?.badges?.[page] || 0), 0); return (
          <Link key={s.key} to={s.items[0][1]} className={active?.s.key === s.key ? "on" : ""}>{s.label}{n > 0 && <i className="nbadge">{n > 99 ? "99+" : n}</i>}</Link>); })}
      </nav>
      <div className="top-right">
        <Search />
        <button className="ghost sq fs" onClick={toggleFullscreen} aria-label="Full screen" title="Full screen">⛶</button>
        {c && <Link to="/club/notifications" className="bell" aria-label={`Inbox, ${c.unread} unread`}>
          <svg viewBox="0 0 24 24" width="18" height="18"><path fill="currentColor" d="M12 22a2.5 2.5 0 0 0 2.4-2h-4.8A2.5 2.5 0 0 0 12 22Zm7-6V11a7 7 0 0 0-5.5-6.8V3a1.5 1.5 0 0 0-3 0v1.2A7 7 0 0 0 5 11v5l-2 2v1h18v-1Z"/></svg>
          {c.unread > 0 && <i>{c.unread > 99 ? "99+" : c.unread}</i>}</Link>}
        {c && <div className="date"><b>{c.when}</b><span>{c.next ? (c.next.in_weeks <= 0 ? "Match this week" : `Match in ${c.next.in_weeks} wk`) : c.phase}</span></div>}
        {c && <div className="balance"><span>Balance</span><b className={c.balance < 0 ? "neg" : ""}>{money(c.balance)}</b></div>}
        {c ? (
          <button className={"continue" + (c.ready ? " waiting" : "")} onClick={onReady} disabled={busy}
            title={c.ready ? "Waiting for the other managers. Click to take it back." : `The week moves on when every manager is ready, or in ${c.time_left}.`}>
            <span>{c.ready ? `Waiting ${c.ready_count}/${c.managers}` : "Continue"}</span>
            <small>{c.ready ? "tap to undo" : c.time_left + " left"}</small>
          </button>
        ) : !me?.user && <Link className="continue" to="/login"><span>Log in</span></Link>}
      </div>
    </header>
  );
}

// a phone's browser bars eat a third of a sideways screen: full screen gives it back (and keeps it sideways)
function toggleFullscreen() {
  const d = document;
  if (d.fullscreenElement || d.webkitFullscreenElement) { (d.exitFullscreen || d.webkitExitFullscreen).call(d); return; }
  const el = d.documentElement, req = el.requestFullscreen || el.webkitRequestFullscreen;
  if (!req) return;
  Promise.resolve(req.call(el, { navigationUI: "hide" })).then(() => screen.orientation?.lock?.("landscape").catch(() => {})).catch(() => {});
}

function SubNav({ active, badges }) {
  if (!active) return null;
  return (
    <nav className="subnav" aria-label={active.s.label}>
      <b>{active.s.label}</b>
      {active.s.items.map(([label, href]) => (
        <Link key={href} to={href} className={active.href === href ? "on" : ""}>{label}{badges?.[href.split("?")[0]] > 0 && <i className="nbadge">{badges[href.split("?")[0]]}</i>}</Link>
      ))}
    </nav>
  );
}

function Page() {
  const loc = useLocation();
  const { version } = useApp();
  const p = loc.pathname;
  const key = p + loc.search + "#" + version;
  if (p === "/club" && !loc.search.includes("desk")) return <Portal key={key} />;
  if (p === "/club/scouting") return <Scouting key={p + "#" + version} />;
  if (p === "/club/team") return <Squad key={p + "#" + version} />;
  if (p === "/club/team/tactics" && !loc.search.includes("classic")) return <Tactics key={p + "#" + version} />;
  if (/^\/w\/[^/]+\/match\/\d+$/.test(p)) return <Match key={key} id={p.split("/").pop()} />;
  return <Legacy key={key} url={p + loc.search} />;
}

export default function App() {
  const [me, setMe] = useState(null);
  const [version, setVersion] = useState(0);
  const [busy, setBusy] = useState(false);
  const loc = useLocation();
  const nav = useNavigate();
  const refresh = useCallback(() => getJSON("/api/me").then(setMe).catch(() => setMe({ user: null })), []);
  useEffect(() => { refresh(); }, [refresh]);
  useEffect(() => { const t = setInterval(refresh, 60000); return () => clearInterval(t); }, [refresh]);
  const who = me?.user?.username ?? null;
  useEffect(() => { forgetPages(); forgetPortal(); forgetKept(); }, [who]);
  const m = useMemo(() => menu(me), [me]);
  // opening a page reads its inbox lines; the badges then shrink
  useEffect(() => {
    if (!me?.club) return;
    const page = loc.pathname;
    if (me.club.badges?.[page]) postForm("/api/seen", { path: page }).then(refresh);
  }, [loc.pathname, loc.search, me?.club?.badges]);
  const active = sectionFor(m, loc);

  // links anywhere (legacy fragments, news text) stay inside the app
  useEffect(() => {
    const onClick = (e) => {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const a = e.target.closest("a");
      if (!a || !a.href || a.target || a.hasAttribute("download")) return;
      const u = new URL(a.href, location.href);
      if (u.origin !== location.origin || u.pathname.startsWith("/static") || u.pathname.startsWith("/api")) return;
      if (u.pathname === location.pathname && u.search === location.search && u.hash) return;
      e.preventDefault();
      nav(u.pathname + u.search + u.hash);
    };
    document.addEventListener("click", onClick);
    return () => document.removeEventListener("click", onClick);
  }, [nav]);

  // new pages start at the top; Back returns to where you were (once the page is tall enough to get there)
  const navType = useNavigationType();
  const scrolls = useRef({});
  const keyRef = useRef(loc.key);
  keyRef.current = loc.key;  // set while rendering, so a scroll the page change itself causes is filed under the new page
  useEffect(() => {
    const onScroll = () => { scrolls.current[keyRef.current] = window.scrollY; };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);
  useEffect(() => {
    const key = loc.key, y = scrolls.current[key];
    let raf, until = Date.now() + 2000;
    if (navType === "POP" && y) {
      const go = () => { if (document.documentElement.scrollHeight >= y + innerHeight || Date.now() > until) window.scrollTo(0, y);
        else raf = requestAnimationFrame(go); };
      go();
    } else window.scrollTo(0, 0);
    return () => cancelAnimationFrame(raf);
  }, [loc.key]);

  const onReady = async () => {
    setBusy(true);
    const before = me?.club?.week;
    await postForm("/club/ready", { on: me?.club?.ready ? "0" : "1" });
    const fresh = await getJSON("/api/me").catch(() => null);
    if (fresh) setMe(fresh);
    if (fresh?.club && fresh.club.week !== before) setVersion((v) => v + 1);  // the week moved on: redraw the page
    setBusy(false);
  };

  const ctx = { me, refresh, version, bump: () => setVersion((v) => v + 1) };
  return (
    <Ctx.Provider value={ctx}>
      <div className="app">
        <TopBar me={me} m={m} active={active} onReady={onReady} busy={busy} />
        <SubNav active={active} badges={me?.club?.badges} />
        <main className="content"><Page /></main>
        <div className="rotate" aria-hidden="true"><div><b>↻</b>Turn your phone sideways for the full view</div></div>
      </div>
    </Ctx.Provider>
  );
}
