// Small fetch helpers. Every request carries the session cookie; fragments ask the server for page content only.
export async function getJSON(url) {
  const r = await fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } });
  if (!r.ok) throw Object.assign(new Error(`${r.status}`), { status: r.status });
  return r.json();
}

export function postForm(url, data) {
  return fetch(url, {
    method: "POST", credentials: "same-origin", headers: { "X-Fragment": "1" },
    body: new URLSearchParams(data),
  });
}

export function money(cents, signed) {
  const v = (cents || 0) / 100;
  const s = Math.abs(v) >= 1e6 ? (Math.abs(v) / 1e6).toFixed(1) + "M" : Math.abs(v) >= 1e4 ? Math.round(Math.abs(v) / 1e3) + "K"
    : Math.round(Math.abs(v)).toLocaleString();
  return (v < 0 ? "-" : signed && v > 0 ? "+" : "") + "F$" + s;
}
