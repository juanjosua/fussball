import { useEffect, useState } from "react";

// State that outlives a screen: going to a player's profile and pressing Back finds the screen as you left it.
// Kept in memory only (a reload starts fresh) and forgotten when another account signs in.
const kept = {};
export const forgetKept = () => { for (const k in kept) delete kept[k]; };

export function useKept(key, initial) {
  const [v, setV] = useState(() => (key in kept ? kept[key] : typeof initial === "function" ? initial() : initial));
  useEffect(() => { kept[key] = v; }, [key, v]);
  return [v, setV];
}
