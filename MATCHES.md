# Matches, leagues and the world clock v0.1

Decisions made with the project owner on 2026-11-29 (time model changed on 2026-11-30):

- **Shared clock: ready-up with a deadline.** Every world (seed) has one calendar. The week moves on as soon as every
  manager with an account in that world says they're ready, and at the latest 24 hours after it started (an hourly
  timer checks; an admin can also move a world on). Managers act between weeks. Human clubs in the same area meet each other in the same
  leagues; absent managers' teams still play, with their main tactic (the assistant fills gaps).
- **Minute-by-minute text matches.** A simulation of chances, tackles, fouls, cards, injuries, substitutions and goals
  driven by the players, their roles, the tactics, fitness, sharpness, morale and familiarity. Shown as commentary
  with match stats (possession, shots, shots on target, xG, corners, fouls) and player ratings.
- **Qualifier, then district league.** A new club plays a pre-season qualifier for a place in its district league.
  Champions go up through play-offs: district, city, province, nation, continent, world. Relegation the other way.

---

## 1. The world clock

- `world(seed, week, last_tick)`. A club's week is always its world's week.
- A daily tick (`python -m world.tick`, a systemd timer on the server) plays one week for every world with clubs:
  each human club's week (bills, training, staff, academy...), AI clubs, and that week's matches.
- A season is still 52 weeks (52 real days): pre-season weeks 1-6 (qualifiers, friendlies), league weeks 7-44
  (one matchday a week, on Saturday), off-season 45-52 (promotion play-offs, contracts, intake on week 1).
- New clubs join the world at its current week. Clubs from before the clock are brought to the world's week.
- Local development and tests can run a tick on demand (`FUSSBALL_DEV=1` shows a button).

## 2. Clubs that aren't human

Real leagues need full fields, and most districts have no human club. **AI clubs** are generated per district from
the seed: name (local club-name patterns), colours, founding year, ambition and a squad of that district's real
generated footballers (who then aren't available to sign until released). They pick their team with the assistant logic, train
to a plan that suits their level, renew the players worth keeping, release the rest and sign free agents in the
transfer windows (world/ai.py). They don't run finances. Human clubs replace AI clubs over
time: a league is only created where it's needed, with AI clubs filling the places.

## 3. The pyramid

| Tier | Area | Clubs | Season |
|---|---|---|---|
| District league | district | 10 | double round robin, 18 matchdays |
| City league | city | 12 | 22 matchdays |
| Province league | province | 16 | 30 matchdays |
| National league | nation | 18-20 (2-3 divisions) | 34-38 matchdays |
| Continental league | continent | 20 | 38 matchdays |
| World League | world | 20 | 38 matchdays |

- **Qualifier** (pre-season): new clubs plus the bottom clubs of the district league play a mini-tournament for the
  places; losers stay out (they can still play friendlies) and try again next season.
- **Promotion**: district champions play a city play-off for promotion places; city champions a province play-off,
  and so on. **Relegation**: the bottom clubs of each league drop to the level below (their home area's league).
- Leagues exist lazily: a city league is created when a club first wins promotion to it, filled with AI clubs from
  that city's other districts. Higher leagues the same way.
- Prize money and TV money grow with the tier; reputation grows with results.

## 4. The match engine

- Inputs: both main tactics (formation, roles, duties, instructions, set pieces), the XI and bench, each player's
  attributes, position fit, fitness, fatigue, sharpness, morale, form, injuries, plus tactical familiarity, home
  advantage, pitch surface and weather (climate).
- 90 minutes (plus stoppage time) of possessions: build-up, chance creation, shots, saves, blocks, corners, free
  kicks, penalties, fouls, yellow and red cards, injuries, offsides, substitutions (the AI manager or the human's
  standing subs plan), tactical shouts later.
- Output: score, events with minutes, commentary lines, stats, player ratings (6.0 average), man of the match,
  fatigue, sharpness and injuries applied to players, suspensions (red cards; 5 yellows = 1 match ban).

## 5. Matchday

- Fixtures on Saturdays; results update the table (points, goal difference, goals scored, head to head).
- Attendance from members, fans, reputation, league tier, opponent and form; capped by stands (or the public
  pitch's sideline crowd). The owner sets ticket prices. Matchday income: tickets, car park, bar and shop sales.
- Contract bonuses (appearance, goal, clean sheet, win) and sponsor obligations (appearances) are paid and counted.
- Player stats per season: appearances, goals, assists, cards, average rating.

## 6. End of season

Final tables, play-offs, promotion and relegation, prize money, sponsor and contract promotion bonuses and wage
rises, new fixtures, players' contracts running out, youth intake.

---

## Build phases

1. **Done.** **World clock**: shared week per world, daily tick for every club, systemd timer, no more "Start week" (dev button).
2. **Done.** **AI clubs and leagues**: AI club generation and squads, league structure, seasons, fixtures, tables, league pages.
3. **Done.** **Match engine**: minute-by-minute simulation, commentary, stats, ratings; match pages.
4. **Done.** **Matchday**: playing fixtures on the tick, attendance and ticket prices, bonuses, cards and suspensions, injuries,
   player season stats.
5. **Done.** **Qualifiers, promotion and relegation**: pre-season qualifier, play-offs, lazy higher leagues, prize money,
   season rollover.

All five phases are built. Leagues are only simulated where a human club plays; a league with no human club left is
wound up (its AI clubs' players become free agents) and recreated if a human club arrives again.

## Transfers (2026-11-30)

Clubs buy and sell players in the windows (weeks 1-6 and 22-26): bids, counter-offers, release clauses, personal
terms, fees through the books (counted against the owner's transfer budget), transfer lists, and AI clubs that
sell, counter and bid for human clubs' players (world/transfers.py).
