import React, { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useApp } from "../App.jsx";

// Pages the app doesn't draw itself: the server renders them as fragments (heading + content), we put them in place,
// run their scripts and keep their links and forms inside the app.
// last answer per address: shown straight away on the way back, then refreshed (what makes moving about feel instant)
const cache = new Map();
export const forgetPages = () => cache.clear();  // another account signed in: nothing of the last one may show

export default function Legacy({ url }) {
  const ref = useRef(null);
  const nav = useNavigate();
  const { refresh } = useApp();
  const [state, setState] = useState({ html: null, error: null });

  const show = async (r) => {
    const type = r.headers.get("content-type") || "";
    const landed = new URL(r.url);
    if (!type.includes("text/html")) {
      if (!r.ok) {  // an API-style error (404 and friends): say so instead of reloading into the same page forever
        const body = await r.text();
        let msg = body; try { msg = JSON.parse(body).detail || body; } catch (e) { /* plain text */ }
        setState({ html: null, error: `${r.status}: ${String(msg).slice(0, 200)}` });
        return;
      }
      window.location.href = r.url; return;
    }
    const html = await r.text();
    const here = landed.pathname + landed.search;
    if (r.redirected && here !== url) {  // the server sent us elsewhere (a form's result, a login)
      nav(here, { replace: true, state: { html } });
      return;
    }
    if (r.ok) cache.set(url, html);
    if (!r.ok && r.status !== 400 && !html.includes('class="frag"')) {
      setState({ html: null, error: `${r.status}: ${html.replace(/<[^>]+>/g, " ").slice(0, 200)}` });
      return;
    }
    setState({ html, error: null });
  };

  useEffect(() => {
    let live = true;
    const pre = window.history.state?.usr?.html;
    if (pre) { setState({ html: pre, error: null }); window.history.replaceState({ ...window.history.state, usr: {} }, ""); return; }
    setState({ html: cache.get(url) ?? null, error: null });
    fetch(url, { credentials: "same-origin", headers: { "X-Fragment": "1" } })
      .then((r) => live && show(r))
      .catch((e) => live && setState({ html: null, error: String(e) }));
    return () => { live = false; };
  }, [url]);

  // put the fragment in and run its inline scripts (innerHTML alone doesn't)
  useEffect(() => {
    const el = ref.current;
    if (!el || state.html == null) return;
    el.innerHTML = state.html;
    const frag = el.querySelector(".frag");
    if (frag?.dataset.title) document.title = frag.dataset.title.replace(/\s+/g, " ").trim() + " · Fussball";
    el.querySelectorAll("script").forEach((old) => {
      if (old.type && old.type !== "text/javascript" && old.type !== "module") return;  // JSON data blocks stay as they are
      const s = document.createElement("script");
      for (const a of old.attributes) s.setAttribute(a.name, a.value);
      s.textContent = old.textContent;
      old.replaceWith(s);
    });
    const hash = window.location.hash;
    if (hash) { try { el.querySelector(hash)?.scrollIntoView(); } catch (e) { /* not a selector */ } }
  }, [state.html]);

  // forms: GET becomes navigation, POST is sent in the background and its answer shown
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const onSubmit = async (e) => {
      if (e.defaultPrevented) return;
      const form = e.target;
      const action = new URL(form.getAttribute("action") || url, window.location.href);
      if (action.origin !== window.location.origin) return;
      e.preventDefault();
      const data = new FormData(form, e.submitter || undefined);
      if ((form.method || "get").toLowerCase() === "get") {
        nav(action.pathname + "?" + new URLSearchParams(data).toString());
        return;
      }
      el.classList.add("sending");
      try {
        const multipart = form.enctype === "multipart/form-data";
        const r = await fetch(action, { method: "POST", credentials: "same-origin", headers: { "X-Fragment": "1" },
          body: multipart ? data : new URLSearchParams(data) });
        const landed = new URL(r.url);
        const html = (r.headers.get("content-type") || "").includes("text/html") ? await r.text() : null;
        refresh();
        cache.clear();  // something changed: older copies may be stale
        if (html == null) { window.location.href = r.url; return; }
        if (r.redirected) {
          const to = landed.pathname + landed.search + landed.hash;
          if (to === url) { setState({ html, error: null }); window.scrollTo(0, 0); }
          else nav(to, { state: { html } });
        } else {
          setState({ html, error: null });  // an error page for the same screen: stay at this address
          window.scrollTo(0, 0);
        }
      } finally {
        el.classList.remove("sending");
      }
    };
    el.addEventListener("submit", onSubmit);
    return () => el.removeEventListener("submit", onSubmit);
  }, [url, nav, refresh]);

  return (
    <div className={"legacy-wrap" + (url.startsWith("/club") ? " own" : "")}>
      {state.html == null && !state.error && <div className="loading"><i /><i /><i /></div>}
      {state.error && <div className="tile err-tile"><h3>Couldn't load this page</h3><p>{state.error}</p></div>}
      <div className="legacy" ref={ref} />
    </div>
  );
}
