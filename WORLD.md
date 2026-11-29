# Football World — World Building v0.1

A web football manager set in **Fusstopia**: the real Earth's geography (continents, nations, provinces,
cities, districts from GeoNames + OpenStreetMap) with its own made-up football. No real leagues, clubs or players.

> **Update 2026-11-29:** geography switched from generated to real. Sections 2, 4 and 10 below still describe the
> original fully generated world; region traits (section 3) now mix real data (population, climate from latitude,
> terrain from elevation) with generated football stats, and people get local-sounding names via Faker locales.
> **Update 2026-11-29 (scouting v1):** footballers are men only for now (women's football later, as its own pyramid).
> A club is tied to a browser cookie, no accounts yet; personal pace ("Start next week"). Scouts get 3 days a week,
> cover only the home city, and report ranges that contain the true value and narrow with each look; potential is the vaguest.

Every new manager founds a club in a neighbourhood, scouts locals, and climbs the pyramid from
district football to the World League.

Status: draft. Open questions are marked **[OPEN]**.

---

## 1. Core pillars

1. **Bottom-up.** You start as nobody: a club with no players, a dirt pitch, a small budget. The climb is the game.
2. **Everyone is a person.** Every footballer is a generated citizen who lives somewhere, has an age, a job, a background. Talent comes from places.
3. **Place matters.** Geography, climate, wealth and football culture shape who you can find and how you play.
4. **A world with history.** Generated past champions, legends, rivalries, so the world feels lived-in on day one.
5. **Generated, not hand-made.** One world seed produces everything deterministically. Regions materialise only when someone needs them (lazy generation), so the world can be huge without storing it all.

---

## 2. Geography hierarchy

Each level is both a place and a football tier.

| Level | Count (per parent) | Football tier | Notes |
|---|---|---|---|
| World | 1 | World League | Elite: top ~20 clubs on the planet |
| Continent | 5-6 | Continental Cup / League | Distinct climate + culture bands |
| Nation | 6-10 | National League (2-3 divisions) | Own naming culture, federation, rules quirks |
| Province | 4-8 | Province League | |
| City | 3-8 | City League | Big cities can hold 2 divisions |
| District | 4-10 | Local League | Where every new club starts |

Rough full-world size: ~6 x 8 x 6 x 5 x 6 ≈ 8,600 districts. Too many to simulate fully, hence lazy generation:
only districts with a human club (plus their parent chain) are fully simulated; the rest exist as
summaries until touched.

**[OPEN]** User's brief named local / city / province / world. Nation and continent tiers are added here
because the jump from province to world is otherwise too big. Keep or drop?

---

## 3. Region attributes

Every region (at any level) carries attributes inherited and varied from its parent:

- **Population** — size of the talent pool.
- **Football culture (0-100)** — share of locals who play, base skill, crowd size, sponsor interest.
- **Wealth (0-100)** — ticket prices, sponsorship, wages locals expect, facility costs.
- **Climate** — hot / temperate / cold / wet / dry. Affects stamina, pitch quality, injury rates, away-team penalty.
- **Terrain / altitude** — high-altitude cities tire visiting teams; coastal, mountain, plains flavour.
- **Talent bias** — regional tendencies in player attributes (e.g. mountain towns: stamina; port cities: physical; rich suburbs: technical academies). Bias, not rule.
- **Naming culture** — which fictional language generator names people, streets and clubs.
- **Urban / rural** — rural: fewer people, cheap land, hidden gems; urban: big pool, heavy competition.

---

## 4. Cultures and naming

Fictional world needs fictional names that still feel consistent per region.

- Each nation gets one or two **naming cultures** (fictional languages built from syllable sets + phonetic rules).
- Neighbouring nations share roots, so borders feel real (migrants, mixed names in border provinces).
- Generators produce: given names, family names, place names, club suffixes/prefixes (like "Athletic", "United", "Rovers" but in-world words).
- No real-world language is copied directly, but each culture can *feel* like a family (soft, harsh, long compound, short clipped).

Example culture sketches (placeholders):

| Culture | Feel | Sample names |
|---|---|---|
| Valerin | Soft, vowel-rich | Ilo Vessari, Mira Telanu, club "Costa Vessa" |
| Krodh | Hard consonants, short | Bran Tokk, Hask Dur, club "Dur Iron" |
| Sohm | Long compounds | Atuhanem Sovekari, club "Sohmekar Union" |

---

## 5. People (the talent pool)

Every district holds a population of **locals**. Only a small fraction are footballers, and the game
generates them on demand when a district is first visited.

Each person:
- Name, age, birthplace, current district, culture.
- **Occupation** (student, farmer, dock worker, office worker...). Amateurs have day jobs; this limits training time until you can pay them.
- **Current ability** and hidden **potential**.
- Attributes (technical / mental / physical, standard FM-style set).
- Personality traits: ambition, loyalty, discipline, temperament, "local hero" (prefers home club).
- Hidden truth vs scouted knowledge: you only see what your scouts have revealed, with error bars that shrink with scouting effort.

Population lifecycle:
- People age, develop, peak, decline, retire.
- Retired players can become coaches, scouts, referees, or club staff.
- Each season a new youth cohort is born into each district, weighted by population and culture.
- People can migrate (better jobs, transfers, family), spreading talent across regions.

---

## 6. Clubs

- **Human clubs:** founded by a new manager in a chosen district. Start with name, colours, crest, a rented pitch, tiny budget, zero players.
- **AI clubs:** fill every league so tables are never empty. Generated with history (founding year, past titles, nickname, rivals).
- **Club identity:** home district, ground, fanbase size, local rivalries (generated by distance + history).
- Growth: facilities (pitch, changing rooms, training ground, academy, stadium), staff, reputation.

---

## 7. Competition pyramid

- New clubs enter a **Local League qualification** (a short pre-season mini-tournament) to get into their district league.
- Each tier promotes its top clubs into **qualification for the tier above** (e.g. district champions play a city playoff for City League spots).
- Relegation runs the other way, so the pyramid stays alive.
- Cups run alongside leagues at each level (District Cup, City Cup... up to a World Club Cup), giving underdog upset moments.
- Calendar: one season = league + cups + promotion playoffs + off-season (transfers, youth intake).

**[OPEN]** Pure promotion/relegation, or invitation by ranking at the top (World League as closed elite with a qualifier)?

---

## 8. Generated history

At world creation, simulate ~50-100 "silent" past seasons at summary level:
- Past champions per tier, dynasties, famous upsets.
- Legendary players (Hall of Fame per nation), who can appear as retired coaches or pundits.
- Rivalries born from repeated finals or nearby districts.
- Gives new players context: "your district last produced a World League player 31 years ago".

---

## 9. Time model

**[OPEN]** Biggest design fork. Options:

1. **Shared persistent world (online):** all managers in one world, real-time clock (e.g. one matchday per real day, season ≈ 6-8 weeks). Strong community, harder to build (servers, sync, fairness, absent players).
2. **Personal world (single-player, browser):** each player has their own seeded world, advances time when they want. Much simpler; can add shared worlds later.
3. **Hybrid:** personal worlds now, "league servers" with friends later.

Recommendation: start with **2**, design data so **1** is possible later.

---

## 10. Data model sketch

```
World(seed, name, current_date)
Region(id, parent_id, level, name, culture_id, population, football_culture,
       wealth, climate, terrain, urban, talent_bias, generated: bool)
Culture(id, name, phonology_rules)
Person(id, region_id, culture_id, name, birth_date, occupation,
       attributes, potential, personality, club_id?, role)
ScoutReport(club_id, person_id, attribute_estimates, confidence, date)
Club(id, region_id, name, colours, founded, owner: human|ai, reputation, budget, facilities)
Competition(id, region_id, tier, type: league|cup|qualifier, season)
Fixture / Result / Standing
HistoryEvent(type, season, region_id, refs)
```

Lazy generation: `Region.generated = false` until first needed; generation is deterministic from
`hash(world_seed, region_id)`, so un-generated regions cost nothing to store and always regenerate identically.

---

## 11. Next steps

1. Decide open questions (time model, tiers, top-league format).
2. Prototype the world generator: seed → regions → cultures → names, viewable as a browsable map/tree.
3. Prototype a district: generate its population, scouting view.
4. Then: match engine, club management, competitions.
