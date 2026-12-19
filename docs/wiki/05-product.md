# 5. The student app: product knowledge

The long-term goal (Decision 11): software that finance schools in Latin America use to teach corporate finance in place of spreadsheets. The argument: a spreadsheet hides where a number came from and whether it was known on that date. In Warren a student clicks any figure and sees its filing, formula and concept, and everything rebuilds to the cent. Owner's framing (oct.30.2026): "The idea is for Excel to become an alternative tool for explanation. Just like paper became an alternative to calculators."

Full sources in the archived repo: `docs/product/brief.md`, `docs/product/design-principles.md`, `docs/product/owner-notes.md`, `docs/designs/f2-web-app.md`, mockups in `docs/product/mockups/`.

## Audience and language

- **Student:** undergraduate or master's in finance or business in Latin America, in or after a first corporate finance course; knows the three statements, DCF and WACC, has built them in a spreadsheet. Smart and busy, not yet an analyst.
- **Professor:** sets a company and a date for the class; wants to show where every number came from and what really happened afterwards. Owner: serve both.
- **Spanish first,** English toggle, Portuguese later. Informal *tú*. Course terms: *ingresos/ventas, margen operativo, flujo de caja libre, costo promedio ponderado de capital (WACC; CPPC), tasa libre de riesgo, prima de riesgo de mercado, valor intrínseco por acción, puntos básicos (pb), fecha de corte*. The p10–p90 range glossed as "8 de cada 10 resultados deberían caer aquí". Money in *millones de US$*.
- **Region is separate from language:** Mexico and Central America write 1,234.5 and `=SUMA(A1,B1)`; most of South America 1.234,5 and `=SUMA(A1;B1)`. Default Mexico. Filing names (10-K, XBRL tag) stay in English with a gloss.

## How a question is sorted (owner-approved, nov.03.2026)

Every question is read first and the reading is shown before anything is computed; the student can fix it.

| Kind | Names | Answer |
|---|---|---|
| **Dato** | a filed line item or ratio | the number as filed, with filing, tag, period and filing date; flagged if later revised |
| **Estimación** | a model output (forecast, value, WACC, past track record) | the engine's run as of that date, each assumption with its source, and the uncertainty the engine measures for it |
| **Cambio de supuesto** | a model input and a new value, directly or through a listed transmission | tested code recomputes and shows before, after and the ripple |
| **Evento** | an event that is not a model input and has no listed transmission | similar past cases chosen by rule, what followed vs what Warren expected then, how many and how close, metrics to watch. **Never a number an AI made up.** |

- Checked in this order: all changes are inputs (or reach one through a transmission) → *cambio*; names an event → *evento*; else *dato* or *estimación*.
- The **list of transmissions** is checked into the engine and each addition is reviewed like a new method. Proposed first entry: an *unexpected* Fed move → the 10-year yield, with a sourced range (Kuttner 2001; Gürkaynak, Sack & Swanson 2005). An expected move is already in the yield and changes nothing.
- "¿Y si el dólar se fortalece?" and "¿y si sube la inflación?" are *eventos*: neither is an input and no transmission is listed.
- Ambiguous questions become *evento*, and the reading offers the *cambios* the student may mean. Never quietly turn an event into an input.
- **Who sorts:** an AI reader that only returns labels (owner: "no menus first"; students shouldn't classify their own question). Menus only as a fallback.
- **Uncertainty shown per answer:** forecasts get the range from Warren's own past misses with that company's measured coverage; value per share gets values at ERP ± 1 SE labelled "sensibilidad a la prima de riesgo, no un rango de resultados"; WACC is a point value marked "estimación"; reported figures get a revision flag; events get the case count and a thin-evidence flag.

## The 15 questions (brief, accepted nov.03.2026)

Datos: (1) ¿Cuánto vendió Apple en su último trimestre y de qué reporte sale ese número? (2) ¿Cómo ha cambiado el margen operativo de Coca-Cola en los últimos cinco años frente al de P&G?
Estimaciones: (3) ¿Cuánto vale Microsoft por acción según un DCF, y qué supuestos usa? (4) ¿Cuál es el WACC de Walmart y de dónde sale cada parte? (5) ¿Cuánto venderá Apple en los próximos cuatro trimestres, y qué tan seguro es ese pronóstico? (6) ¿Qué tan bien ha pronosticado Warren a P&G en el pasado?
Cambios de supuesto: (7) ¿Qué le pasa al WACC y al valor de Caterpillar si la Fed sube la tasa 25 pb por sorpresa? (8) Si el margen operativo de Walmart baja un punto, ¿cuánto cambia su valor por acción? (9) ¿Qué tan sensible es el valor de Coca-Cola al WACC y al crecimiento terminal?
Eventos: (10) ¿Qué pasó con Microsoft después de comprar Activision? (11) ¿…Coca-Cola si el dólar se fortalece frente a las monedas de América Latina? (12) Si Apple vuelve a tener problemas de producción en China como en 2022, ¿cuánto bajarían sus ventas? (13) ¿…J&J si los demócratas ganan las intermedias? (14) ¿…ExxonMobil si la OPEP recorta su producción? (15) ¿…Walmart si sube la inflación?

By nov.08 the engine answered 11 fully and 4 in part. Missing: the Fed transmission (#143) and analogue cases for currency, inflation, commodities and elections (#147).

**Out of scope, and how Warren says so:** prices and "is it cheap?" ("Warren no pronostica precios ni dice si comprar. Te muestro su valor intrínseco, su rango y de qué supuestos depende."); companies outside the eight; today's news as a number (answered as an *evento*); concepts are answered in the side panel's *Concepto* tab, not as questions.

## Design principles (owner-approved)

- **Tone:** a good teaching assistant. Plain, exact, calm. Says what it doesn't know ("hay pocos casos parecidos"), never sells, no exclamation marks.
- **Intuitive means:** (1) one question per screen, named in its title; (2) every financial figure is a door to a side panel with five tabs: *Fuente, Fórmula, Concepto, ¿Y si…?, Para leer*; labels open only *Concepto*, buttons open nothing; *¿Y si…?* edits model inputs only, never reported figures; (3) nothing from the future, the *fecha de corte* always visible; (4) uncertainty honestly labelled, never a range the engine didn't compute; (5) the spreadsheet becomes the explanation: show the formula a student would type, in their region's syntax; (6) the reading comes first; (7) an event never gets an estimated impact; (8) a change shows its ripple, with arrows and signed changes, not colour alone.
- **The look, B *Hoja*** (owner's pick over the team's recommended guided-steps look): a friendly spreadsheet. IBM Plex Sans for text, IBM Plex Mono for every figure, teal on cool grey, dark by default. Only 13/14/16/22/28 px type; 4 px grid; rows ≥ 36 px; accent only on what can be acted on; a formula bar (`fx`) above tables; side panel docked at 380 px from 900 px up, full screen below.
- **Numbers:** right-aligned tabular figures, units in headers, one decimal for %, none for millions, two for per-share and beta, whole basis points; negatives in parentheses in statements.
- **The bar:** a student reviewer shown only a screenshot can say which question the screen answers in five seconds; source one click away; WCAG AA, full keyboard use, laptop 1440 px and phone 390 px, light and dark; designed loading, empty, error and thin-evidence states.

## The owner's taste (from `owner-notes.md`)

- Pristine and intuitive; close coordination; signs off every screen.
- "Every cell (or button) is interactive and pops up a side panel": traceability, formula and steps, the concept (e.g. net debt), editing to see the ripple, and related headlines and tickers.
- Prefers the spreadsheet feel; dark mode; "Fecha de corte" spelled out.
- "For any user question, the response shows charts for every cell involved in calculating the answer", each with its history and the current assumption (5 years by default, 3/5/10 switch).
- Today by default; a past date is an explicit choice and then shows what really happened.
- Never predict prices.

## What the first screen taught

- Showing the inputs behind an answer exposes the model's simplicity: Apple's assumed revenue growth of 1.9% sat next to recent quarters growing 15.7–16.6%, because Warren averages whole fiscal years. Side by side it looked broken; the screen had to say plainly that it is a simple fixed rule. Transparency forces you to explain your method's weaknesses, which is the teaching point.
- Small multiples (one chart per fiscal quarter) stop seasonality being read as growth.
- Every engine refusal needs a designed answer: what the student can do, the cause in one sentence, one button, a lesson.
