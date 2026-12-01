# F2 design: what revenue is made of (card B's "Próximamente" box)

Front-end team, dec.01.2026. Branch `f2-revenue-parts`, built on `f2-first-screen-build` (PR #510), whose screen this extends. Engine call: v0.10.76 (backlog #472, `docs/designs/backlog-472-segment-revenue.md`).

Status: Step 0 (this doc) in design review. Step 1, the mockup, next; then the owner's card. Step 2, the build, only after PR #510 merges, so the screen waiting on the owner's card does not change under him.

## Problem

The owner asked (nov.19.2026, `docs/product/owner-notes.md`) that each chart behind an answer show "the historical drivers of that cell"; for revenue, the components behind its movements. The approved mockup (`docs/designs/f2-input-charts.md`, card B) left a dashed "Próximamente" box for them, because Warren did not read revenue by product, segment or region. Since v0.10.76 it does: `revenue_parts_series(conn, ticker, as_of, years)` gives, for each fiscal quarter and year, the split the filing itself gives on three axes (segment, product, region), which members stack to the total (`in_split`), subtotals (`subtotal_of`), a reconciling `gap` when a split does not add up, the filing, and coded notes.

A student who sees that Apple's base quarter is 102,466 million cannot yet see that iPhone is 49,025 of it and Services 28,750, or that the Americas are the largest of Apple's five segments. That is the comparison that turns "revenue grows 1.9%" into "which business has to grow".

## What the box becomes

**Placement.** Inside card B, where the "Próximamente" box is, titled "¿De qué están hechos estos ingresos?" ("What is this revenue made of?"). Nothing else on the screen moves. Card C (growth) is unchanged in this item.

**What it shows.** The four quarters the forecast starts from (card B's base points, the seed quarters, one per fiscal quarter) and, behind a "Años fiscales" switch, the fiscal years in the 3 / 5 / 10 window the card already has. One stacked bar per period, one colour per member, the members that stack to the total only (`in_split`). Subtotals (Apple's "Productos" = iPhone + Mac + iPad + Wearables) are not stacked; they appear as a bracket label beside the members they add up, and as a row in the table.

**Which axis.** A three-way switch, *Productos* · *Segmentos* · *Regiones*, showing only the axes the company files for that window; default *Productos* when it adds up in the latest quarter, else *Segmentos*, else *Regiones*. One axis at a time: stacking product on region would invent a cross-split the filing does not give.

**Every figure is a door** (design principle 2). Each bar segment and each table value opens the side panel: *Fuente* (form, accession, filing date and the EDGAR link from `filing`, the axis and member as filed, the revenue tag), *Fórmula* (the member's value; for a derived fourth quarter, `=FY−T1−T2−T3` with its parts once the engine gives them, see Engine needs).

**Ver las cifras.** Under the chart, as every card: a table with one row per member (stacked members first in the engine's `member_order`, subtotals after with "= iPhone + Mac + iPad + Wearables"), one column per period, the total row and, when the axis does not add up, a "Partidas de conciliación" row equal to the engine's `gap`. Values in millions, no decimals, as the principles say. No shares or changes computed by the app (Engine needs).

**When the axis's total is not Warren's revenue** (`total_not_warren_revenue`, Walmart's segments on contract revenue): the chart's total is the filing's own total for that split, and a note gives both figures: "Esta división suma {total}, los ingresos de contratos con clientes que el reporte divide; Warren usa {revenue}, los ingresos totales." The base point in card B keeps Warren's figure.

**When a period has no split.** The bar's place stays, empty, with a short label ("Sin división") and a note from the code. Sentences, Spanish first (the student reviewer will read them):

| Code | Sentence (es) | Gloss (en) |
|---|---|---|
| `q4_missing_quarter` | El cuarto trimestre se obtiene restando T1, T2 y T3 al año; a {empresa} le falta esta división en uno de esos trimestres, así que no se puede obtener. | Q4 is the year minus Q1–Q3; one of those quarters has no split on this axis. |
| `q4_recast` | Un reporte posterior cambió uno de los trimestres de ese año, así que restar ya no da el cuarto trimestre tal como se reportó. | A later filing restated one of the year's quarters. |
| `q4_members_differ` | Los trimestres de ese año no dividen los ingresos en las mismas partes, así que no se pueden restar. | The year's quarters use different members. |
| `q4_tags_differ` | El año y sus trimestres dividen cifras de ingresos distintas, así que no se pueden restar. | The year and its quarters split different revenue figures. |
| `too_many_members` | El reporte divide los ingresos en más de 20 partes; Warren no las ordena todavía. | More than 20 members; not searched. |
| `no_total_in_filing` | El reporte da las partes pero no su total, así que Warren no puede comprobar que sumen. | No total for the split in the filing. |
| `member_forms_disagree` | El reporte da dos cifras distintas para {parte}; Warren usa la que aparece sola. | Two forms of a member disagree; the one-axis row is used. |

Each sentence gets a "¿Por qué?" lesson, as *No se pudo* does. The lesson for `q4_*`: companies report the fourth quarter only inside the annual report, so Warren subtracts; the lesson for a gap: ASC 280-10-50-30 lets a company reconcile its segments to its total with corporate items and eliminations.

**Where the split changes** (`members_change`, Microsoft's FY2027 segments): a thin vertical break between the two periods with "Cambió la división" and the filing that changed it; colours of members that end and begin are not reused.

**Member names.** The engine gives ids as filed (`IPhone`, `WearablesHomeandAccessories`, `AmericasSegment`). The app keeps one word list per company in the text catalogues (`members.<ticker>.<id>`, both languages), written for the eight companies from each filing's own labels: "iPhone", "Servicios", "Wearables, hogar y accesorios", "América", "Gran China". An id with no entry shows as filed, split at capitals, with "(nombre del reporte)" in its *Fuente*: a wrong translation misleads more than an English word.

**Colours.** Members take the chart palette in the engine's `member_order`, so a member keeps its colour across periods, axes switches and the 3 / 5 / 10 switch. At most six stacked members per axis on the eight companies' last five years (Apple's product axis has five, Microsoft's eight product lines are the one exception, checked at mockup); past six, the smallest members by the latest period are grouped as "Otras" in the chart only, with each one still in the table. Every segment carries a text label or a legend key that does not rely on colour alone (design principles, "Colour").

## What the real data gives (restored snapshot of dec.01.2026, as of 2026-10-30)

The four base quarters and the latest fiscal year, by axis (+ adds up, ~ has a reconciling gap):

| Company | The four base quarters | Latest year | What the box shows |
|---|---|---|---|
| AAPL | segments + and products + in all four (FY2025 Q4 derived) | all three axes + | full box; regions only in years (Apple's 10-Qs give no geography) |
| MSFT | three of four on all axes; FY2026 Q4 only regions (`q4_recast`) | all three + | full box with one empty Q4 bar; `members_change` breaks |
| JNJ | segments + and regions + in all four | + | full box |
| KO | three quarters with products + and regions +; FY2025 Q4 none (`q4_recast`) | segments ~ | one empty Q4 bar; segments with a gap row |
| CAT | three quarters with products + and regions +; FY2025 Q4 none | segments ~ | one empty Q4 bar |
| XOM | products + in all four, with `member_forms_disagree` | products + | products only |
| WMT | segments ~ in three; FY2026 Q4 none | segments ~, regions + | thin: years by region, quarters with a gap |
| PG | segments ~ in three; FY2026 Q4 none | segments ~, regions + | thin: years by region, quarters with a gap |

So every company gets a box, and the fourth quarter is empty for five of eight. That is honest but costly on the card that compares quarters, so it is the first engine need below.

## Plan

**Step 0. This design doc** and its review (explainer, student-reviewer, professor; analyst, because the doc says how a split is shown and compared). Exit: review notes taken or answered.

**Step 1. Mockup.** In `docs/product/mockups/f2-screen1-q5.html`, the *Respuesta* state's card B: Apple (product axis default, the switch, years, the table, a derived Q4's panel) and two extra states, Microsoft (an empty Q4 bar with its note, a `members_change` break) and Walmart (a gap row, `total_not_warren_revenue`), in dark and light, laptop and phone. Every figure from `revenue-parts show --json` on the restored snapshot. Reviews: design-critic READY FOR OWNER, student-reviewer without blockers. Then the owner's card (each screen's mockup is a sign-off point). Exit: the owner approves or asks for changes.

**Step 2. Build**, after PR #510 merges and the mockup is approved. `webapp/cells.py` calls `revenue_parts_series` once at ten years with the card's other calls and keeps the window; a partial `_partes.html`; the word lists; the notes. Tests: the box shows only `in_split` members stacked and their values equal the engine's; a subtotal is never stacked; the gap row equals the engine's `gap`; every code has a sentence in both catalogues; an empty bar for a period with no split; a member keeps its colour across the switches; no number on the box that the engine did not give (the test compares every figure on the page with the engine's output); browser tests at 1440 and 390 px. Exit: the built card signed off by the owner with screenshots, merged as a patch version.

## Engine needs

1. **The fourth quarter from one presentation** (#680 item 1, filed by the engine team). Without it, five of the eight companies show an empty bar for the fourth quarter, which is a base quarter of every forecast made between the 10-K and the next 10-Q. Commented on #680 with this table.
2. **The parts of a derived member** (new issue). A derived Q4 member gives one filing (the 10-K); its *Fuente* needs the four filings and its *Fórmula* the four values (FY, T1, T2, T3), as `run_sources` gives for the seed quarter. Without them, a derived bar's panel cannot meet principle 2.
3. **Each member's change and its share of the total change** (new issue; the product-lead idea already kept in the engine doc's *Product impact*). Against the same quarter a year earlier and the prior fiscal year: the member's change in dollars and percent, and its share of the total's change. The app must not compute them. Not needed for Step 1; it would let card C say which member explains most of the change.

## Alternatives considered

- **A new card D for revenue parts.** Rejected: the owner's note puts the drivers inside the cell's own chart, and the approved mockup put the box inside card B.
- **All three axes at once (three small stacked charts).** Rejected for a phone: three charts of four to eight bars each with legends would push card C off the first screens. The switch keeps one comparison at a time.
- **Shares (100% stacked bars).** Rejected for now: shares would be computed by the app, and an absolute stack shows both the total and the parts. Shares come with engine need 3.
- **Hiding a period with no split.** Rejected: an empty, labelled bar says what is missing; a hidden one makes the quarters look continuous when they are not.

## Product impact on the engine

None to its code. It uses `revenue_parts_series` and its `to_dict` as v0.10.76 defined them; the asks above are issues.

## Files to change

Step 0: this doc. Step 1: `docs/product/mockups/f2-screen1-q5.html`. Step 2: `webapp/cells.py`, `webapp/templates/_celdas.html`, a new `webapp/templates/_partes.html`, `webapp/text/es.json`, `webapp/text/en.json`, `webapp/static/` (styles), `tests/webapp/`; on merge `docs/versions.md`, `docs/team-sync.md`, `docs/build-plan.md`, `docs/product/brief.md` (the notes' Spanish).

## Review notes

To come.
