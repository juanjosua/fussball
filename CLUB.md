# Running a club — business and team management v0.1

The club side of Fussball, written before it is built. It is meant to be realistic and is built in phases
(bottom of this file). Decisions made with the project owner on 2026-11-29:

- **Two roles, one person for now.** Every club has an **owner** (money, business, facilities) and a **manager**
  (staff, training, tactics, players). The founder holds both, but the game keeps them apart: the owner sets the
  budgets and the manager spends inside them. A human manager can be hired later.
- **Weekly turns, daily plan.** The manager plans all 7 days; "Start next week" plays the week day by day and
  writes a diary.
- **Investments:** bank deposits and loans, property and land, club businesses, a fictional stock market, and the
  academy.

---

## 1. Calendar

- A season has 52 weeks: pre-season (weeks 1-6), league season (7-44), off-season (45-52). Matches arrive with the
  match engine; until then all weeks are training weeks.
- Each week has 7 days (Mon-Sun). People age once a season, on week 1.
- Every money movement and event is stamped with season, week and day.

## 2. People and roles

- A **person** is a human player: browser-linked (no accounts yet), with a display name and **personal cash**.
- The owner's personal cash is separate from the club's. The owner can put money in as **equity** (gone for good,
  raises the club's value) or as an **owner loan** (the club owes it back, at an interest rate the owner sets), and
  can take money out as **loan repayments** or **dividends** (dividends only from accumulated profit).
- **Owner powers:** budgets, membership fees, sponsorship deals, bank, property, facilities, businesses,
  investments, academy, hiring and firing the manager.
- **Manager powers:** player and staff hiring inside the budgets, contracts inside the wage budget, training,
  tactics, scouting.

## 3. Money (owner)

**Ledger.** Every movement is a ledger line: date, category, amount, balance after, memo. The finance page shows
the balance, this week's and this season's profit and loss by category, cash-flow forecast for the next 4 weeks,
and the full ledger.

Income categories: membership dues, municipal grant, sponsorship, matchday (later), prize money (later), player
sales (later), club businesses, rent received, interest received, dividends received, investment sales, owner
equity, owner loans, bank loans.

Expense categories: player wages, staff wages, employer contributions, ground rent, facility maintenance,
utilities, insurance, construction, equipment and kit, scouting and travel, training costs, academy costs,
business costs, property purchases, investment purchases, loan repayments, interest paid, fees and taxes,
owner repayments, dividends paid.

**Budgets.** The owner sets a weekly **wage budget** (players + staff) and a season **transfer and scouting
budget**. The manager cannot sign or hire past them.

**Membership.** Amateur clubs live on members. Each club has members paying an annual fee (collected weekly
pro rata); the owner sets the fee. How many people join depends on the district's population, football culture
and wealth, the club's reputation and facilities, and the fee compared with local income.

**Municipal grant.** A small weekly grant for grassroots clubs, scaled by the nation's wealth, shrinking as the
club climbs (later).

**Employer contributions.** Each nation has a payroll contribution rate (generated, 5-25%, higher in richer
nations) on top of wages.

**Insurance.** Weekly premium per registered player and per facility.

## 4. Bank (owner)

- **Deposits:** instant-access savings (low rate) and term deposits (4, 13, 26, 52 weeks; higher rate, locked).
- **Loans:** amount, term (13-260 weeks), annual rate from the nation's base rate plus a margin from the club's
  **credit score**; fixed weekly repayments (amortised). Land and buildings can be pledged as security for a lower
  rate.
- **Overdraft:** an agreed limit with a high rate; going past it bounces payments (wages unpaid: morale falls,
  players may leave).
- **Credit score** (300-850) moves with on-time repayments, debt-to-income, missed payments, and assets.
- Each nation has a generated **base rate** that drifts slowly week to week.

## 5. Property and land (owner)

- Each city has land plots for sale near the club (size in m², price per m² from city wealth and urbanity,
  zoning: sports, commercial, residential).
- Clubs start **renting** a public pitch by the week. Buying or leasing land lets the club build its own ground.
- Owned buildings and land can be **rented out** for weekly income, **sold**, or **pledged** to the bank.
- Land values drift each week; buildings depreciate.

## 6. Facilities and construction (owner)

Each facility needs land area, takes weeks to build, costs money up front, and costs maintenance and utilities
every week. Levels can be upgraded.

| Facility | Levels change | Effects |
|---|---|---|
| Main pitch | surface (dirt, grass, hybrid, artificial), drainage, size | injuries, technique training, match quality, weather cancellations |
| Floodlights | none, basic, full | evening sessions in winter, evening matches |
| Stands and seats | capacity, covered share | matchday income, fans |
| Changing rooms | basic to modern | morale, required by higher leagues |
| Training pitches | count, surface | sessions per day, training quality |
| Gym | equipment level | strength and fitness training, injury recovery |
| Medical room | first aid to medical centre | injury diagnosis and recovery speed |
| Analysis room | none to video suite | tactics training, scouting accuracy |
| Offices | size | how many staff can work for the club |
| Club house | size | members, events, business space |
| Car park | spaces | matchday income, fans |
| Academy facilities | category 4 to 1 | youth intake quality, youth development |

## 7. Club businesses (owner)

Club shop, bar/café and events hall. Built as facilities, then run every week: demand from members, fans,
population and wealth; owner sets prices; staff needed (hired as business staff); cost of goods; weekly revenue
with randomness. They can lose money.

## 8. Sponsorship (owner)

- Every city has generated **companies** (name, sector, size, wealth, listed or not).
- **Slots:** shirt front, shirt back, sleeve, shorts, training kit, kit supplier, stadium naming, pitch-side boards,
  official partners by sector.
- Offers arrive weekly. Each has a weekly fee, length in seasons, bonuses (promotion, title, cup run), obligations
  (appearances, events) and sector exclusivity (no two banks).
- The owner can accept, reject or **counter**; the company may accept, meet halfway or walk away.
- Offer value depends on reputation, fans, members, league level, facilities and the local economy.

## 9. Stock market (owner)

- Each nation has an exchange listing its larger generated companies. Prices move weekly (sector trend, market
  trend, company noise, rare shocks); companies pay dividends.
- Owner can trade with personal cash or club cash; brokerage fee per trade. Club holdings appear on the balance
  sheet.

## 10. Academy (owner builds, manager runs)

- Academy category (4 lowest to 1 highest) from academy facilities and youth staff.
- Once a season (week 1) a **youth intake** of 14-16 year olds arrives from the club's catchment area (home city,
  wider with higher category), quality from category, youth coaches and local talent.
- Academy players train with youth staff, develop, can be promoted to the first team or released.
- Running costs weekly per player and per category.

## 11. Staff (manager)

- Roles: assistant manager, first-team coach, goalkeeping coach, fitness coach, set-piece coach, physio, sports
  scientist, club doctor, chief scout, scout, performance analyst, head of youth development, youth coach,
  groundsman, kit manager. Business staff (shop, bar) are hired by the owner.
- Staff are generated locals with attributes (1-20): coaching attacking, defending, technical, tactical, mental,
  fitness, goalkeepers; working with youngsters; judging ability, judging potential; physiotherapy, sports
  science; motivation, discipline, man management, adaptability, tactical knowledge. Plus age, coaching licence
  (none, C, B, A, Pro) and personality.
- Hiring: post a job advert (role, wage range, licence required); applicants arrive over the week depending on the
  club's reputation, wage and location; the manager can interview (reveals attributes more precisely) and offer a
  contract (wage, length). Staff can refuse or negotiate.
- Office space limits staff numbers.
- **Scouts** replace the fixed 3 scout days: the manager scouts 2 days a week himself, each scout adds days, and
  scouts' judging ability and potential set how narrow estimates get. Scouts can be assigned to other cities.

## 12. Player contracts (manager)

- Types: **amateur** (no wage, keeps day job), **semi-pro** (part-time wage, keeps a part-time job), **pro**
  (full-time). Day jobs limit which sessions a player can attend.
- Terms: weekly wage, length, signing-on fee, appearance / goal / clean-sheet / win bonuses, release clause,
  promotion wage rise. Renewals and expiry; out-of-contract players become free agents.

## 13. Player state

Once signed, a player's attributes are stored and change. Also tracked: fitness, fatigue, sharpness, morale,
happiness, form, injury (type, severity, weeks out), personality (professionalism, ambition, loyalty,
temperament). Development each week depends on age vs potential, training quality, staff, facilities,
attendance, personality and (later) playing time. Players past ~30 decline, physical attributes first.

## 14. Training (manager)

- A weekly plan: each day has up to three slots (morning, afternoon, evening). Each slot: rest, recovery,
  endurance, strength (needs gym), speed and agility, technique, passing, finishing, goalkeeping, defensive shape,
  attacking movement, tactics, set pieces, match practice, friendly, team bonding, video analysis (needs analysis
  room); intensity low, normal or high.
- **Attendance:** amateurs only attend evening slots (and weekends), semi-pros evenings plus some afternoons, pros
  everything. Lights are needed for winter evenings.
- Effects: each session type trains certain attributes; quality from the coaches' matching attributes, facilities
  and intensity. Intensity raises fatigue and injury risk; physio and sports scientist lower them.
- Individual focus per player (an attribute or learning a new position).
- The week's diary records attendance, injuries and standout sessions.

## 15. Tactics (manager)

- Saved tactics: formation, a role and duty for each position, team instructions (mentality, pressing, defensive
  line, width, tempo, passing directness, offside trap, counter-attack, play out from the back, time wasting),
  set pieces (takers, marking zonal or man), captain, vice-captain, penalty taker, starting XI and bench.
- **Tactical familiarity** grows with tactics training and use. Used by the match engine later.

## 16. Reputation and fans

Club reputation (local to world), fans and members. Grow with facilities, community events, sponsorship
visibility and (later) results.

---

## Build phases

1. **Done.** Calendar, people with personal cash, owner/manager roles, ledger, finance page, budgets, membership dues,
   municipal grant, employer contributions, insurance. Business and team pages.
2. **Done.** Bank (deposits, loans, overdraft, credit score, base rates) and property (plots, renting, buying, selling,
   renting out).
3. **Done.** Facilities and construction, club businesses.
4. **Done.** Companies and sponsorship.
5. **Done.** Stock market.
6. **Done.** Staff: adverts, applicants, interviews, contracts; scouts take over scouting.
7. **Done.** Player contracts and stored player state.
8. **Done.** Training plan, attendance, fatigue, injuries, development, ageing.
9. **Done.** Tactics.
10. **Done.** Academy and youth intake.

All ten phases are built. Next: the match engine, leagues and the qualification route (WORLD.md), which turn on
the parts that wait for matches (bonuses, sponsor obligations, matchday income, sharpness, tactics in play).
