"""How far apart two filed periods' lengths may be before Warren says so (backlog #700, #730).

A fact about filed periods, used by the reported figures (`domains.analysis.reported`) and the
revenue parts (`domains.fundamentals.revenue_parts`) alike. It lives here, with the data layer,
so the revenue parts need not import the analysis layer above them (backlog #730).
"""

# a period and its year-earlier twin differing by this many days or more are flagged: a 14-week
# quarter or 53-week year (7 days), and an end that moved by half a week (Coca-Cola's Friday
# quarter ends, 4 to 6 days); a calendar quarter or year differs by 1 at most (#700)
LENGTH_NOTE_DAYS = 3
