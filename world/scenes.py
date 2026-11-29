"""Writes the hero scene layers into world/static/scene (python -m world.scenes world/static/scene; the SVGs are committed)."""
import sys
from pathlib import Path

OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)
H = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 360" preserveAspectRatio="xMidYMax slice">'


def sky(top, *stops, extra=""):
    s = "".join(f'<stop offset="{o}" stop-color="{c}"/>' for o, c in stops)
    return (f'<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{top}"/>{s}'
            f'</linearGradient></defs><rect width="1600" height="360" fill="url(#g)"/>{extra}')


STARS = '<g fill="#fff">' + "".join(f'<circle cx="{x}" cy="{y}" r="{r}"/>' for x, y, r in [
    (120, 30, 1.5), (430, 50, 1.2), (610, 22, 1.7), (880, 40, 1.2), (1050, 20, 1.5), (1330, 45, 1.8), (1540, 25, 1.2)]) + "</g>"

F = {}
F["sky-night"] = sky("#0b2416", ("1", "#1d5a37"))
F["sky-tropical"] = sky("#2f6fa3", (".7", "#9cc3cf"), ("1", "#f5d08a"), extra=
    '<defs><radialGradient id="s"><stop offset="0" stop-color="#fffbe6"/><stop offset=".3" stop-color="#ffe9a3" stop-opacity=".8"/>'
    '<stop offset="1" stop-color="#ffe9a3" stop-opacity="0"/></radialGradient></defs>'
    '<circle cx="1180" cy="95" r="110" fill="url(#s)"/><circle cx="1180" cy="95" r="34" fill="#fffbe6"/>'
    '<g fill="#fff" opacity=".7"><ellipse cx="380" cy="80" rx="90" ry="16"/><ellipse cx="440" cy="68" rx="60" ry="18"/>'
    '<ellipse cx="900" cy="120" rx="70" ry="10"/></g>')
F["sky-subtropical"] = sky("#2b2350", (".55", "#c2496b"), ("1", "#f6a04d"), extra=
    '<circle cx="420" cy="200" r="60" fill="#ffd27a" opacity=".95"/><g fill="#7a2f55" opacity=".5">'
    '<rect x="200" y="140" width="320" height="5" rx="2"/><rect x="980" y="110" width="260" height="4" rx="2"/>'
    '<rect x="1080" y="125" width="200" height="4" rx="2"/></g>')
F["sky-temperate"] = sky("#4f8fc9", ("1", "#cfe6f2"), extra=
    '<g fill="#fff" opacity=".85"><ellipse cx="300" cy="90" rx="80" ry="22"/><ellipse cx="360" cy="75" rx="60" ry="26"/>'
    '<ellipse cx="250" cy="98" rx="50" ry="16"/><ellipse cx="1120" cy="70" rx="100" ry="24"/>'
    '<ellipse cx="1190" cy="56" rx="60" ry="26"/><ellipse cx="760" cy="130" rx="70" ry="14"/></g>')
F["sky-continental"] = sky("#1c1f4a", (".6", "#6d5a9c"), ("1", "#e0a080"), extra=
    '<path d="M1240 60 a30 30 0 1 0 22 52 a24 24 0 1 1 -22 -52z" fill="#fff4d6"/>' + STARS)
F["sky-cold"] = sky("#050d1e", ("1", "#1b4458"), extra=
    '<defs><linearGradient id="a" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#7cf0b0" stop-opacity="0"/>'
    '<stop offset=".6" stop-color="#5de39a" stop-opacity=".55"/><stop offset="1" stop-color="#3fbf8a" stop-opacity="0"/></linearGradient></defs>'
    '<path d="M0 120 C300 40 500 160 800 90 S1300 30 1600 110 V170 C1300 90 1100 200 800 150 S300 100 0 180Z" fill="url(#a)"/>'
    '<path d="M200 60 C500 10 800 110 1100 50 S1400 20 1600 60 V90 C1300 50 1100 140 800 110 S400 50 200 100Z" fill="url(#a)" opacity=".6"/>'
    + STARS)

F["terrain-mountain"] = (
    '<path d="M0 210 L120 120 L200 160 L330 70 L450 170 L560 110 L700 200 L900 200 L1040 100 L1150 160 L1280 60 L1400 150 '
    'L1500 100 L1600 160 V360 H0Z" fill="#3c5566" opacity=".8"/><g fill="#f4f7fb" opacity=".9">'
    '<path d="M330 70 L300 100 L318 96 L332 108 L348 94 L362 100Z"/><path d="M1280 60 L1250 92 L1268 88 L1282 100 L1296 86 L1312 92Z"/>'
    '<path d="M1040 100 L1018 124 L1032 120 L1046 128 L1060 118Z"/><path d="M120 120 L100 138 L114 135 L130 140Z"/>'
    '<path d="M560 110 L540 130 L552 127 L564 134 L578 126Z"/></g>'
    '<path d="M0 230 L160 170 L300 210 L420 165 L560 215 L1040 215 L1180 160 L1320 205 L1460 170 L1600 210 V360 H0Z" fill="#26392f" opacity=".92"/>')
F["terrain-highland"] = (
    '<path d="M0 190 L60 190 L90 140 L260 140 L300 185 L520 185 L550 150 L700 150 L730 195 L980 195 L1010 150 L1180 150 L1210 120 '
    'L1360 120 L1400 180 L1600 180 V360 H0Z" fill="#7a6a4f" opacity=".75"/>'
    '<path d="M0 220 L140 200 L180 172 L330 172 L370 210 L1200 210 L1240 178 L1420 178 L1460 205 L1600 205 V360 H0Z" fill="#4d4a33" opacity=".92"/>')
F["terrain-hills"] = (
    '<path d="M0 190 Q150 120 320 175 T640 165 T960 175 T1280 150 T1600 180 V360 H0Z" fill="#5f8a55" opacity=".8"/>'
    '<path d="M0 215 Q200 160 420 205 T900 210 T1320 185 T1600 210 V360 H0Z" fill="#3c6b3f" opacity=".95"/>')
F["terrain-lowland"] = (
    '<g fill="#2c4a3a" opacity=".55">' + "".join(f'<rect x="{x}" y="{y}" width="{w}" height="{208 - y}"/>' for x, y, w in [
        (160, 168, 22), (186, 180, 18), (208, 160, 14), (560, 182, 16), (580, 174, 12), (1020, 178, 14),
        (1330, 172, 20), (1354, 160, 16), (1374, 182, 26)]) + '</g>'
    '<path d="M0 200 Q400 192 800 198 T1600 196 V360 H0Z" fill="#4f7a45" opacity=".88"/>'
    '<g stroke="#6f9a5c" stroke-width="2" opacity=".6"><line x1="0" y1="206" x2="1600" y2="204"/><line x1="0" y1="214" x2="1600" y2="212"/></g>')

# flora: (x, ground y, scale); negative scale mirrors. Two clusters at the edges, one near the middle for phones.
SPOTS = [(55, 230, 1), (108, 236, .8), (150, 238, .6), (495, 212, .65), (1105, 212, .65), (1500, 230, -1), (1550, 236, -.8)]


def place(ref):
    return "".join(f'<use href="#{ref}" transform="translate({x} {y}) scale({s} {abs(s)})"/>' for x, y, s in SPOTS)


F["flora-tropical"] = (
    '<defs><g id="t"><path d="M0 0 Q8 -45 -4 -90" stroke="#13261a" stroke-width="6" fill="none"/><g fill="#13261a" transform="translate(-4 -90)">'
    '<path d="M0 0 Q-30 -12 -52 8 Q-28 -3 0 0Z"/><path d="M0 0 Q32 -14 54 6 Q28 -4 0 0Z"/><path d="M0 0 Q-16 -28 -40 -24 Q-14 -18 0 0Z"/>'
    '<path d="M0 0 Q18 -28 42 -20 Q16 -16 0 0Z"/><path d="M0 0 Q2 -30 -8 -44 Q4 -28 0 0Z"/></g></g></defs>' + place("t"))
F["flora-subtropical"] = ('<defs><g id="t" fill="#1f2b1a"><ellipse cy="-55" rx="12" ry="55"/></g></defs>' + place("t")
                          + '<g fill="#1f2b1a"><ellipse cx="200" cy="225" rx="40" ry="20"/><ellipse cx="1420" cy="225" rx="38" ry="18"/></g>')
F["flora-temperate"] = ('<defs><g id="t" fill="#24452a"><rect x="-3" y="-30" width="6" height="30" fill="#2a1f14"/><circle cy="-50" r="24"/>'
                        '<circle cx="-16" cy="-38" r="16"/><circle cx="16" cy="-40" r="18"/></g></defs>' + place("t"))
PINE = "M0 -95 L18 -55 L10 -55 L26 -20 L16 -20 L32 0 L-32 0 L-16 -20 L-26 -20 L-10 -55 L-18 -55Z"
F["flora-continental"] = f'<defs><path id="t" d="{PINE}" fill="#16281f"/></defs>' + place("t")
F["flora-cold"] = (f'<defs><g id="t"><path d="{PINE}" fill="#1a3340"/><path d="M0 -95 L10 -73 L3 -69 L-3 -73 L-10 -73Z '
                   'M-12 -55 L12 -55 L17 -45 L4 -49 L-6 -45 L-18 -43Z" fill="#eef5fa"/></g></defs>'
                   '<path d="M0 214 Q800 198 1600 214 V360 H0Z" fill="#e6eff5"/>' + place("t"))

F["stadium"] = (
    '<defs><radialGradient id="glow"><stop offset="0" stop-color="#fff6d8" stop-opacity=".9"/><stop offset=".25" stop-color="#efb226" stop-opacity=".3"/>'
    '<stop offset="1" stop-color="#efb226" stop-opacity="0"/></radialGradient>'
    '<pattern id="crowd" width="14" height="10" patternUnits="userSpaceOnUse"><rect width="14" height="10" fill="#0e2a1a"/>'
    '<circle cx="3" cy="4" r="2" fill="#2f5c41"/><circle cx="10" cy="6" r="2" fill="#3b6e4f"/><circle cx="7" cy="2" r="1.4" fill="#efb226" opacity=".55"/></pattern>'
    '<pattern id="mow" width="160" height="80" patternUnits="userSpaceOnUse"><rect width="80" height="80" fill="#2a7a45"/>'
    '<rect x="80" width="80" height="80" fill="#24703f"/></pattern></defs>'
    '<g fill="#081a10"><rect x="248" y="96" width="7" height="140"/><rect x="1345" y="96" width="7" height="140"/>'
    '<rect x="224" y="80" width="56" height="22" rx="3"/><rect x="1321" y="80" width="56" height="22" rx="3"/></g>'
    '<circle cx="252" cy="91" r="100" fill="url(#glow)"/><circle cx="1349" cy="91" r="100" fill="url(#glow)"/>'
    '<path d="M180 240 Q800 160 1420 240 V270 H180Z" fill="#0a2014"/>'
    '<path d="M200 242 Q800 170 1400 242 V268 H200Z" fill="url(#crowd)"/>'
    '<path d="M190 238 Q800 162 1410 238" stroke="#efb226" stroke-width="3" fill="none"/>'
    '<path d="M0 262 Q800 240 1600 262 V360 H0Z" fill="url(#mow)"/>'
    '<g stroke="#e9f3e8" stroke-width="3" fill="none" opacity=".75"><path d="M0 274 Q800 252 1600 274"/>'
    '<line x1="800" y1="253" x2="800" y2="360"/><ellipse cx="800" cy="318" rx="160" ry="36"/></g>')

for name, body in F.items():
    (OUT / f"{name}.svg").write_text(H + body + "</svg>\n", encoding="utf-8")
print(len(F), "files")
