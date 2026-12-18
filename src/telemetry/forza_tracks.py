"""Forza Motorsport (2023) ``TrackOrdinal`` → circuit + layout.

FM 2023's Data Out packet ends with a signed ``TrackOrdinal`` — one id per
*layout*, not per circuit (Silverstone GP, National and International are three
ordinals). A layout is a different track as far as anything recorded is
concerned: a map, a lap record and a racing line for the National circuit say
nothing about the GP one. So the dashboard's ``track`` key carries both
(``track_key``), while ``TelemetryData.track_layout`` keeps the layout on its own
for anything that wants to group layouts under their circuit.

The table is the community list from
https://github.com/bluemanos/forza-motorsport-car-track-ordinal (MIT, 2024),
with two slips fixed: Brand → Brands Hatch, and its layouts "Tor Grand Prix" /
"Tor Indy" → Grand Prix / Indy ("tor" is Polish for track). Lengths are the
game's published figures, kept as a sanity check for a recorded map. **Not verified
in-house**: an ordinal missing from here (a layout added by a later update)
reads as ``Track <n>`` rather than nothing, so a map can still be recorded and
the ordinal is logged once to be added.
"""

# ordinal: (circuit, layout, length_m)
TRACKS = {
    0: ('WeatherTech Raceway Laguna Seca', 'Full Circuit', 3600),
    1: ('WeatherTech Raceway Laguna Seca', 'Short Circuit', 2960),
    3: ('Road America', 'Full Circuit', 6520),
    5: ('Road America', 'East Route', 3520),
    16: ('Road Atlanta', 'Full', 4100),
    17: ('Road Atlanta', 'Club', 2850),
    21: ('Silverstone Racing Circuit', 'Grand Prix Circuit', 5890),
    22: ('Silverstone Racing Circuit', 'National Circuit', 2640),
    23: ('Silverstone Racing Circuit', 'International Circuit', 2980),
    31: ('Nürburgring', 'Full Circuit', 25380),
    32: ('Nürburgring', 'Nordschleife', 20830),
    33: ('Nürburgring', 'GP Circuit', 5150),
    34: ('Nürburgring', 'Sprint Circuit', 3630),
    35: ('Mugello Circuit', 'Full Circuit', 5250),
    36: ('Mugello Circuit', 'Club Circuit', 2580),
    37: ('Suzuka Circuit', 'Full Circuit', 5810),
    38: ('Suzuka Circuit', 'East Circuit', 2250),
    40: ('Sebring International', 'Full', 6020),
    42: ('Sebring International', 'Short', 3540),
    67: ('Maple Valley', 'Full Circuit', 4810),
    68: ('Maple Valley', 'Short Circuit', 1850),
    70: ('Maple Valley', 'Short Circuit Reverse', 1850),
    78: ('Fujimi Kaido', 'Full', 16420),
    83: ('Fujimi Kaido', 'Full Reverse', 16420),
    100: ('Le Mans - Circuit International de la Sarthe', 'Full Circuit', 13630),
    101: ('Le Mans - Circuit International de la Sarthe', 'Old Mulsanne Circuit', 13540),
    110: ('Circuit de Barcelona-Catalunya', 'Grand Prix Circuit', 4660),
    111: ('Circuit de Barcelona-Catalunya', 'National Circuit', 3070),
    113: ('Circuit de Barcelona-Catalunya', 'National Circuit Alt', 3000),
    231: ('Indianapolis Motor Speedway', 'The Brickyard Speedway', 4020),
    232: ('Indianapolis Motor Speedway', 'Grand Prix Circuit', 3930),
    250: ('Hockenheimring', 'Full Circuit', 4570),
    251: ('Hockenheimring', 'National Circuit', 3690),
    252: ('Hockenheimring', 'Short Circuit', 2640),
    510: ('Yas Marina Circuit', 'Full Circuit', 5280),
    511: ('Yas Marina Circuit', 'North Circuit', 3000),
    512: ('Yas Marina Circuit', 'South Circuit', 2190),
    513: ('Yas Marina Circuit', 'North Corkscrew', 2290),
    530: ('Circuit de Spa-Francorchamps', 'Full Circuit', 7000),
    540: ('Mount Panorama', 'Circuit', 6210),
    840: ('Daytona Intl Speedway', 'Sports Car Circuit', 5780),
    841: ('Daytona Intl Speedway', 'Tri-Oval Circuit', 4020),
    860: ('Brands Hatch', 'Grand Prix', 3700),
    861: ('Brands Hatch', 'Indy', 1930),
    870: ('Watkins Glen International Speedway', 'Full Circuit', 5550),
    873: ('Watkins Glen International Speedway', 'Short Circuit', 3940),
    880: ('Lime Rock Park', 'Full Circuit', 2410),
    882: ('Lime Rock Park', 'South Chicane', 2370),
    883: ('Lime Rock Park', 'Full Circuit Alt', 2410),
    990: ('Virginia International Raceway', 'Full', 5260),
    991: ('Virginia International Raceway', 'North', 3620),
    992: ('Virginia International Raceway', 'South', 2660),
    995: ('Virginia International Raceway', 'Grand West', 6600),
    996: ('Virginia International Raceway', 'Grand East', 6760),
    1110: ('Homestead-Miami Speedway', 'Speedway Circuit', 2410),
    1111: ('Homestead-Miami Speedway', 'Road Circuit', 3560),
    1450: ('Mid-Ohio Sports Car Course', 'Full Circuit', 3620),
    1452: ('Mid-Ohio Sports Car Course', 'Short Circuit', 2820),
    1590: ('Kyalami Grand Prix Circuit', 'Grand Prix Circuit', 4530),
    1620: ('Sunset Peninsula Raceway', 'Full', 4470),
    1621: ('Sunset Peninsula Raceway', 'Club', 3120),
    1622: ('Sunset Peninsula Raceway', 'Full Reverse', 4470),
    1623: ('Sunset Peninsula Raceway', 'Club Reverse', 3120),
    1624: ('Sunset Peninsula Raceway', 'Speedway', 3930),
    1630: ('Grand Oak Raceway', 'National Circuit', 3730),
    1631: ('Grand Oak Raceway', 'Club Circuit', 2620),
    1632: ('Grand Oak Raceway', 'National Circuit Reverse', 3730),
    1640: ('Hakone', 'Grand Prix Circuit', 4280),
    1641: ('Hakone', 'Club Circuit', 3320),
    1643: ('Hakone', 'Club Circuit Reverse', 3320),
    1660: ('Eaglerock Speedway', 'Oval Circuit', 1640),
    1661: ('Eaglerock Speedway', 'Club Circuit', 1720),
    1663: ('Eaglerock Speedway', 'Club Circuit Reverse', 1720),
}


def track_key(circuit: str, layout: str) -> str:
    """The one string a layout is filed under: ``"Road Atlanta (Club)"``.

    Everything that keys on ``TelemetryData.track`` — session files, records,
    track maps — therefore tells layouts apart with no change of its own.
    """
    if not layout:
        return circuit
    return f"{circuit} ({layout})"


def lookup(ordinal: int):
    """``(circuit, layout, length_m)`` for an ordinal. Unknown ordinals come
    back as ``("Track <n>", "", 0)`` so a session still has a stable name."""
    hit = TRACKS.get(ordinal)
    if hit is not None:
        return hit
    return (f"Track {ordinal}", "", 0)
