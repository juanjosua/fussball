import React, { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { getJSON, lastFirst } from "./api.js";

// Top-bar search: clubs and managers in your world, players you know. Enter opens the first result.
export default function Search() {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [res, setRes] = useState(null);
  const nav = useNavigate();
  const input = useRef(null);

  useEffect(() => { if (open) input.current?.focus(); else { setQ(""); setRes(null); } }, [open]);
  useEffect(() => {
    if (q.trim().length < 2) { setRes(null); return; }
    const t = setTimeout(() => getJSON("/api/search?q=" + encodeURIComponent(q)).then(setRes).catch(() => setRes(null)), 250);
    return () => clearTimeout(t);
  }, [q]);
  useEffect(() => {
    const key = (e) => {
      if (e.key === "Escape") setOpen(false);
      if (e.key === "/" && !open && !/input|select|textarea/i.test(document.activeElement?.tagName || "")) { e.preventDefault(); setOpen(true); }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [open]);

  const seed = res?.seed;
  const items = res ? [
    ...res.players.map((p) => ({ to: `/w/${seed}/p/${p.id}`, label: lastFirst(p.name), sub: `${p.position} · ${p.age}${p.mine ? " · yours" : " · scouted"}`, kind: "Player" })),
    ...res.clubs.map((k) => ({ to: `/w/${seed}/club/${k.id}`, label: k.name, sub: k.ai ? "run by the game" : "run by a manager", kind: "Club" })),
    ...res.managers.map((m) => ({ to: `/u/${m.username}`, label: m.username, sub: m.club, kind: "Manager" })),
  ] : [];
  const go = (to) => { setOpen(false); nav(to); };

  return (
    <>
      <button className="ghost sq" onClick={() => setOpen(!open)} aria-label="Search" title="Search (/)">
        <svg viewBox="0 0 24 24" width="16" height="16"><path fill="currentColor" d="M10 3a7 7 0 0 1 5.6 11.2l4.6 4.6-1.4 1.4-4.6-4.6A7 7 0 1 1 10 3Zm0 2a5 5 0 1 0 0 10 5 5 0 0 0 0-10Z" /></svg>
      </button>
      {open && (
        <div className="search-pop" role="dialog" aria-label="Search">
          <input ref={input} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Players, clubs, managers…"
            onKeyDown={(e) => { if (e.key === "Enter" && items[0]) go(items[0].to); }} aria-label="Search" />
          {q.trim().length >= 2 && (
            <ul>
              {items.map((it) => (
                <li key={it.kind + it.to}><button onClick={() => go(it.to)}><em>{it.kind}</em><b>{it.label}</b><span>{it.sub}</span></button></li>))}
              {res && !items.length && <li className="muted none">Nothing found. Players show up once your scouts have seen them.</li>}
            </ul>)}
        </div>)}
    </>
  );
}
