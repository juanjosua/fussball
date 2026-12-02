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

// mirror of tactics.foot_fit: wide players want the foot nearest their touchline, inverted roles the other one
const WIDE = new Set(["FB", "WB", "WM", "W"]);
const INVERTED = new Set(["inverted_fb", "inside_forward", "inverted_winger"]);
export function footFit(foot, group, role, x = 50) {
  if (!WIDE.has(group) || (x >= 30 && x <= 70) || !foot || foot === "both") return 1;
  return (foot === (x < 50 ? "left" : "right")) !== INVERTED.has(role) ? 1 : 0.92;
}

export function money(cents, signed) {
  const v = (cents || 0) / 100;
  const s = Math.abs(v) >= 1e6 ? (Math.abs(v) / 1e6).toFixed(1) + "M" : Math.abs(v) >= 1e4 ? Math.round(Math.abs(v) / 1e3) + "K"
    : Math.round(Math.abs(v)).toLocaleString();
  return (v < 0 ? "-" : signed && v > 0 ? "+" : "") + "F$" + s;
}

// "Erik Pranowo" -> "Pranowo, Erik": lists read by surname, the way the pitch labels players
export function lastFirst(name) {
  const parts = (name || "").split(/\s+/).filter(Boolean);
  return parts.length < 2 ? name : `${parts[parts.length - 1]}, ${parts.slice(0, -1).join(" ")}`;
}
