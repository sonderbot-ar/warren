# F2 design: what revenue is made of (card B's "Próximamente" box)

Front-end team, dec.01.2026. Branch `f2-revenue-parts`, built on `f2-first-screen-build` (PR #510), whose screen this extends. Engine call: v0.10.76 (backlog #472, `docs/designs/backlog-472-segment-revenue.md`).

Status: Step 0 (this doc) reviewed dec.01.2026 (Review notes); revised. Step 1, the mockup, next; then the owner's card. Step 2, the build, only after PR #510 merges, so the screen waiting on the owner's card does not change under him.

## Problem

The owner asked (nov.19.2026, `docs/product/owner-notes.md`) that each chart behind an answer show "the historical drivers of that cell"; for revenue, the components behind its movements. The approved mockup (`docs/designs/f2-input-charts.md`, card B) left a dashed "Próximamente" box for them, because Warren did not read revenue by product, segment or region. Since v0.10.76 it does: `revenue_parts_series(conn, ticker, as_of, years)` gives, for each fiscal quarter and year, the split the filing itself gives on three axes (segment, product, region), which members stack to the total (`in_split`), subtotals (`subtotal_of`), a reconciling `gap` when a split does not add up, the filing, and coded notes.

A student who sees that Apple's base quarter is 102,466 million cannot yet see that iPhone is 49,025 of it and Services 28,750, or that the Americas are the largest of Apple's five segments. That is the comparison that turns "revenue grows 1.9%" into "which business has to grow".

## What the box becomes

**Placement and date.** Inside card B, where the "Próximamente" box is, titled "¿De qué se componen estos ingresos?" with the caption "La división que da el propio reporte de {empresa}." Nothing else on the screen moves; card C is unchanged in this item. The box reads `revenue_parts_series` as of the answer's *fecha de corte*, the same date as every other figure on the screen (principle 3), called once at ten years with the card's other calls; the card's 3 / 5 / 10 switch keeps the window, as for card B's history.

**Two views.** A switch *Trimestres base* · *Años fiscales*. *Trimestres base* (default): the four quarters the forecast starts from (card B's base points, one per fiscal quarter, each labelled with its fiscal year, "4T 2025"; side by side they show the season, not a trend, and the note says so). *Años fiscales*: the fiscal years in the 3 / 5 / 10 window. "Año fiscal" gets its one-line gloss on first use (Apple's ends in September).

**Which axis.** A three-way switch, *Productos* · *Segmentos* · *Regiones*, with a one-line gloss under it for the axis shown ("Segmentos: las divisiones de negocio con que la empresa se administra y reporta"). One axis at a time: stacking product on region would invent a cross-split the filing does not give. A view lists only the axes that have a split in at least one of its periods (Apple's *Regiones* appear only under *Años fiscales*: its 10-Qs give no geography). Default: the first of products, segments, regions with a split in the most base quarters; ties go to the one with fewer `members_change` notes in the window.

**What a bar is.** One bar per period, one segment per member as filed, drawn from zero: positive members stack up, negative ones (KO's `Eliminations`) stack down below the zero line, labelled. Members marked `subtotal_of` are not stacked (Apple's "Productos" = iPhone + Mac + iPad + Wearables would count twice); see the subtotal rule below. When the axis does not add up, the engine's `gap` is drawn as one more segment, hatched, labelled "Otros conceptos para llegar al total", up or down by its sign, so every bar reaches the filing's own total for that split. A tick on each bar marks Warren's revenue for the period (card B's base point); when the axis's total is the same figure, the tick sits on the bar's top.

**When an axis is not shown.** If the engine's gap is larger than a tenth of the axis's total in a period (today CAT's segments in 18 periods, where an engine subtotal is missing; XOM's segments in 4; KO's in one), the bar is not drawn and says "Esta división no cuadra con el total del reporte; Warren no la muestra todavía", and the table shows the members without a gap row. The tenth is a display rule, not a figure on screen; engine need 4 asks for the code so the app stops comparing.

**Subtotals.** A member's `subtotal_of` is shown (a bracket beside the members it adds up, and a table row "Productos (subtotal)") only once the engine confirms it from the filing's presentation (#680 item 3). Until then a `subtotal_of` member is listed in the table with "No se suma: es la suma de otras partes" and never stacked. The analyst found two subset-sum coincidences (MSFT FY2023Q1 Product, KO FY2025Q1 North America); KO's also changes that period's gap, so that period falls under the rule above.

**Every figure is a door** (design principle 2). Each bar segment, the gap segment and each table value opens the side panel: *Fuente* (form, accession, filing date and the EDGAR link from `filing`, the axis and member as filed, the revenue tag), *Fórmula* (a reported member: "Dato reportado; en una hoja, una celda con {valor}", as part 1 does for reported figures; a derived fourth quarter: `=FY−1T−2T−3T` with its four values and filings, which needs engine need 2; the gap: `=total−SUMA(partes)` with the engine's figures). Labels (member names, axis names) open only *Concepto*.

**Ver las cifras.** Under the chart, as every card: one row per member in the engine's `member_order` (the series' top-level `member_order`, per axis), subtotals after, then "Otros conceptos para llegar al total" (the engine's `gap`) when the axis does not add up, and the total; one column per period. Values in millions of US$, no decimals, Mexico's format (1,234), formatted by the app as every amount on the screen is (the same formatter as card B; the engine gives dollars). No shares or changes computed by the app (engine need 3).

**When the axis's total is not Warren's revenue** (`total_not_warren_revenue`; today only some older Walmart quarters, split on contract revenue): the bar reaches the split's own total and the tick marks Warren's revenue; the note: "Esta división suma {total} (ventas a clientes). Warren usa {revenue}, los ingresos totales del reporte, que también incluyen otros ingresos como cuotas de membresía." No difference is printed (the app does not compute it).

**When a period has no split.** The bar's place stays, empty, labelled "Sin división", with a note from the code. Notes are filtered to the axis on screen (Apple's derived 4T carries a regions note that must not show under *Productos*). When the fourth quarter is empty, a line above the chart says "Falta la división del 4T por cómo se publicó el reporte, no por el negocio." Sentences, Spanish first:

| Code | Sentence (es) | Gloss (en) |
|---|---|---|
| `q4_missing_quarter` | El 4T se calcula restando al año los trimestres 1T, 2T y 3T; en uno de ellos {empresa} no da esta división, así que no se puede calcular. Mientras tanto, usa el total del trimestre. | Q4 is the year minus Q1–Q3; one quarter has no split on this axis. |
| `q4_recast` | Un reporte posterior corrigió las cifras de uno de los trimestres de ese año y no las del año, así que restar ya no da el 4T tal como se reportó. | A later filing restated a quarter but not the year. |
| `q4_members_differ` | Los trimestres de ese año no usan las mismas partes, así que no se pueden restar. | The year's quarters use different members. |
| `q4_tags_differ` | El año y sus trimestres dividen medidas de ingresos distintas (por ejemplo, con o sin otros ingresos), así que no se pueden restar. | The year and its quarters split different revenue figures. |
| `too_many_members` | El reporte divide los ingresos en más de 20 partes; Warren aún no las procesa. | More than 20 members. |
| `no_total_in_filing` | El reporte da las partes pero no su total, así que Warren no puede comprobar que sumen. | No total for the split in the filing. |
| `member_forms_disagree` | El reporte da dos cifras distintas para {parte}; Warren usa la que viene como dato único. | Two forms of a member disagree; the one-axis row is used. |

Each sentence gets a "¿Por qué?" lesson, as *No se pudo* does: the 4T lesson (companies report the fourth quarter only inside the annual report, so it is the year minus three quarters; Apple's iPhone FY2025 as the worked example a student can type, once engine need 2 gives the values); the reconciliation lesson ("Otros conceptos para llegar al total": US rules (ASC 280-10-50-30) require a company to reconcile its segments' revenue to its total revenue and to describe the large items; a negative amount is usually sales between the company's own segments, counted in each segment and taken out once, as KO's eliminations); and one on the three axes (segments are how management runs the company, ASC 280; products and regions are company-wide disclosures, ASC 280-10-50-40 and 50-41, or the revenue breakdown of ASC 606-10-50-5; so Apple's segments are regions and its *Regiones* axis is a different cut).

**Where the split changes.** Colours and the break come from the word list, not from member ids: a member renamed in the filings (MSFT `Dynamics` to `DynamicsProductsAndCloudServices`, CAT's `PowerEnergy`) maps to one word and keeps its colour. A thin vertical break, "{empresa} cambió sus segmentos en el reporte del {fecha}", is drawn only where the set of words changes. Microsoft's base quarters can mix the old and new segments (recast and as-filed quarters interleaved); they are drawn as filed, each bar with its own members, and the note says which bars use which division. Engine need 5 asks whether the engine should give the rename map instead.

**Member names.** The engine gives ids as filed. The app keeps one word list per company in the text catalogues (`members.<ticker>.<id>`, both languages), written by the front-end team from each filing's own labels for the eight companies and read by the student reviewer: "iPhone", "Servicios", "Wearables, hogar y accesorios", "Américas" (Apple's own word; "América" reads as the continent), "Gran China". An id with no entry shows as filed, split at capitals, with "(nombre del reporte)" in its *Fuente*.

**Colours and count.** No grouping: every member is drawn (up to ten stacked on the eight companies' last five years: MSFT products 10, XOM segments 9, KO segments 8). The chart palette (the card's, `webapp/static/tokens.css`) gets ten member colours checked by the design critic in both themes; each member keeps its colour across periods, views and the 3 / 5 / 10 switch, in word-list order. Every segment carries a label or a legend key that does not rely on colour alone. Clicking a member's legend key moves it to the baseline, so its size can be compared across bars on a common scale.

## What the real data gives (restored snapshot of dec.01.2026, as of 2026-10-30)

The four base quarters and the latest fiscal year, by axis (+ adds up, ~ has a reconciling gap):

| Company | The four base quarters | Latest year | What the box shows |
|---|---|---|---|
| AAPL | segments + and products + in all four (FY2025 4T derived) | all three axes + | full box; regions only in years |
| MSFT | three of four on all axes; FY2026 4T only regions (`q4_recast`) | all three + | one empty 4T bar; segments mix the old and new division |
| JNJ | segments + and regions + in all four | + | full box |
| KO | three quarters with products + and regions +; FY2025 4T none (`q4_recast`) | segments ~ | one empty 4T bar; segments with eliminations below zero and a gap |
| CAT | three quarters with products + and regions +; FY2025 4T none (`q4_members_differ`, `q4_recast`) | segments ~ (gap larger than the total) | one empty 4T bar; segments not shown |
| XOM | products + in all four, with `member_forms_disagree` | products + | products only |
| WMT | segments ~ (small gap) in three; FY2026 4T none | segments ~, regions + | years by region; quarters by segment with a gap |
| PG | segments ~ in three; FY2026 4T none | segments ~, regions + | years by region; quarters by segment with a gap |

Every company gets a box, and the fourth quarter is empty for five of eight. That is honest but costly on the card that compares quarters, so it is the first engine need.

## Plan

**Step 0. This design doc** and its review (explainer, student-reviewer, professor, analyst). Done; Review notes below.

**Step 1. Mockup.** In `docs/product/mockups/f2-screen1-q5.html`, the *Respuesta* state's card B: Apple (products by default, both switches, the table, a derived 4T's panel as it will look once #682 lands, marked so), Microsoft (an empty 4T bar with its note, the mixed division), and Coca-Cola (eliminations below zero, the "Otros conceptos" segment, the reconciliation lesson), in dark and light, laptop and phone. Every figure from `revenue-parts show --json` on the restored snapshot. Reviews: design-critic READY FOR OWNER, student-reviewer without blockers. Then the owner's card. Exit: the owner approves or asks for changes.

**Step 2. Build**, after PR #510 merges, the mockup is approved and #682 is merged (a derived 4T needs its parts to be a door). `webapp/cells.py` calls `revenue_parts_series`; a partial `_partes.html`; the word lists; the notes. Tests: stacked members and their values equal the engine's; a `subtotal_of` member is never stacked; the gap segment equals the engine's `gap` and the bar reaches the axis total; a negative member is below zero; the large-gap rule hides the bar; notes filtered by axis; every code has a sentence in both catalogues; an empty bar for a period with no split; colours follow the word list across switches and renames; every figure on the box equals an engine figure; browser tests at 1440 and 390 px. Exit: the built card signed off by the owner with screenshots, merged as a patch version.

## Engine needs

1. **The fourth quarter from one presentation** (#680 item 1). Without it, five of the eight companies show an empty bar for a base quarter. Commented on #680.
2. **The parts of a derived member** (#682): the four values and filings behind a derived 4T member. Blocks Step 2.
3. **Each member's change and its share of the total's change** (#683). Not needed for this item; it lets card C name the part that moved revenue.
4. **Subtotals confirmed from the filing, and a code for a split that does not reconcile** (on #680 items 3 and 6). Subset-sum subtotals (MSFT FY2023Q1 Product, KO FY2025Q1 North America) and CAT's missing segment subtotal (gap −75,309M against revenue 67,589M in FY2025) would put wrong figures on screen. Until the engine marks them, the app hides subtotals and any split whose gap is over a tenth of its total.
5. **Renames** (question, on #680): whether the engine should give a member map across renames (MSFT `Dynamics`, CAT `PowerEnergy`), or the app's word list is the right home. The app uses its word list meanwhile.

## Alternatives considered

- **A new card D for revenue parts.** Rejected: the owner's note puts the drivers inside the cell's own chart, and the approved mockup put the box inside card B.
- **All three axes at once.** Rejected for a phone: three charts of four to ten bars would push card C off the first screens.
- **Shares (100% stacked bars).** Rejected for now: shares would be computed by the app. They come with #683.
- **Grouping small members as "Otras".** Rejected after review: the app would add figures, and the name reads like ASC 280's "all other" line.
- **Hiding a period with no split.** Rejected: an empty, labelled bar says what is missing.
- **Stacking only `in_split` members.** Rejected after review: when an axis does not add up no member is `in_split`, so the bar would be empty; the members as filed plus the gap reach the filed total.

## Product impact on the engine

None to its code. It uses `revenue_parts_series` and its `to_dict` as v0.10.76 defined them; the asks above are issues.

## Files to change

Step 0: this doc. Step 1: `docs/product/mockups/f2-screen1-q5.html`. Step 2: `webapp/cells.py`, `webapp/templates/_celdas.html`, a new `webapp/templates/_partes.html`, `webapp/text/es.json`, `webapp/text/en.json`, `webapp/static/` (styles and palette), `tests/webapp/`; on merge `docs/versions.md`, `docs/team-sync.md`, `docs/build-plan.md`, `docs/product/brief.md` (the notes' Spanish).

## Review notes

Design review dec.01.2026, one pass each; all blockers taken into the doc above unless said.

- **Analyst, NOT READY, four blockers.** (1) An axis that does not add up has no `in_split` member, and CAT's gap (−75,309M against 67,589M, FY2025) is a missing segment subtotal: members as filed plus the gap, and the over-a-tenth rule. (2) Subset-sum subtotals (MSFT FY2023Q1, KO FY2025Q1): subtotals hidden until the engine confirms them. (3) The six-member claim was false (MSFT 10, XOM 9, KO 8 with a negative `Eliminations`): no grouping, ten colours, negatives below zero. (4) `members_change` fires on renames and on recast flip-flops: colours and breaks from the word list. Smaller, taken: the Walmart state is not in the base quarters (the mockup uses KO instead); notes filtered by axis; CAT's `q4_members_differ` in the table. Ideas taken: the reconciliation lesson with KO, the default axis by stability.
- **Professor, CHANGES NEEDED, three blockers.** "Otras" was an app sum and clashes with ASC 280's "all other" (dropped); the bar with a gap (gap segment, Warren's revenue as a tick); ASC 280-10-50-30 requires the reconciliation, and a negative gap is mostly intersegment eliminations (lesson rewritten). Suggestions taken: the three-axes lesson, fiscal-year labels and the season note. Idea taken: a member to the baseline on click (Cleveland and McGill, 1984).
- **Explainer, eleven blockers.** Gap bars (as above); `member_order` is the series' top-level field (named); the member cap and "Otras" (as above); the derived 4T panel (Step 2 waits for #682); *Fórmula* for a reported member (named); the default axis and Apple's regions (named); the views switch against the 3 / 5 / 10 switch (two controls, named); the date (the *fecha de corte*); millions (the app's formatter, as for every amount); the tick for Warren's revenue. Ideas taken: who writes the word list; lessons for every code; labels open only *Concepto*; issue numbers.
- **Student reviewer, seven blockers.** Taken: the title ("¿De qué se componen…") with the caption that the split is the company's own; a gloss for *Segmentos*; *Trimestres base* · *Años fiscales*; "Otros conceptos para llegar al total" instead of "Partidas de conciliación", explained before the standard is cited; the Walmart note rewritten with no difference printed; the code sentences reworded ("4T", "corrigió", "medidas de ingresos", "aún no las procesa", "dato único") and a "what you can do" line; the break names its date and says the company changed it; "Américas". Ideas taken: "Productos (subtotal)", the line on a missing 4T, the Mexico number format.
