"""Forza Motorsport race classes — which kind of car a CarOrdinal is.

Data Out reports a car's ordinal and its performance letter (A, S, R…), never
what kind of car it is, and the kind is what a racing line belongs to: a GT3
carries far more speed through a fast corner than a road car, and a
high-powered car rewards a later apex than a low-powered one. So the class is
looked up here, an in-code table like ``forza_tracks``.

Tagged **by hand**, not by name pattern: the names mislead. "Porsche 911 GT3"
is a road car and "911 GT3 R" the race car; "Cayman GT4" is a road car and
"Ginetta G55 GT4" the race car. Ordinals come from the community list
github.com/bluemanos/forza-motorsport-car-track-ordinal (MIT, ``fm8/cars.csv``).

A car missing from the table is asked about once, on the dashboard while the
car is stopped (``core/car_class_card.py``), and the answer is remembered per
ordinal in ``config.json`` (``fm_car_classes``) — so the table never has to be
complete for the dashboard to be right.
"""

# (class id, label) in the order the card offers them. "fm" is the catch-all
# — road cars and anything else — and was every FM car's class before v0.148.0.
CLASSES = [
    ("gt3", "GT3"),
    ("gt4", "GT4"),
    ("gte", "GTE / GTLM"),
    ("prototype", "PROTOTYPE"),
    ("touring", "TOURING / TCR"),
    ("supercars", "SUPERCARS"),
    ("trans_am", "TRANS AM"),
    ("nascar", "NASCAR"),
    ("indycar", "INDYCAR"),
    ("fm", "ROAD / OTHER"),
]
CLASS_IDS = {c for c, _ in CLASSES}
FALLBACK = "fm"

_GT3 = {
    2403,   # 2014 Bentley #17 M-Sport Continental GT3
    2860,   # 2017 Aston Martin Vantage GT3 Racing V12
    3157,   # 2019 McLaren #03 720S GT3
    3197,   # 2018 Mercedes-AMG GT3
    3218,   # 2018 Porsche #73 Park Place Motorsports 911 GT3 R
    3229,   # 2018 Audi #44 R8 LMS GT3
    3240,   # 2018 Acura #36 NSX GT3
    3281,   # 2015 Cadillac #3 ATS-V.R (GT3-spec)
    3457,   # 2020 Lexus Vasser Sullivan RC F GT3
    3919,   # 2023 BMW M4 GT3 #96
    3951,   # 2023 Porsche 911 GT3 R
    4026,   # 2024 Ford Mustang GT3
}
_GT4 = {
    3035,   # 2018 KTM X-Bow GT4
    3427,   # 2011 Ginetta G55 GT4
}
_GTE = {
    2226,   # 2014 Chevrolet #3 Corvette Racing C7.R
    2229,   # 2014 Dodge #93 SRT Motorsports Viper GTS-R
    2538,   # 2015 Porsche #91 Team Manthey 991 RSR
    2543,   # 2016 Ford #66 Ford Racing GT Le Mans
    2775,   # 2017 Porsche #92 GT Team 911 RSR
    2824,   # 2017 BMW #24 Team RLL M6 GTLM
    2972,   # 2019 Ferrari #62 Risi Competizione 488 GTE
    3073,   # 2018 BMW #1 M Motorsport M8 GTE
    3490,   # 2020 Chevrolet #3 Corvette Racing C8.R
    3762,   # 2018 Aston Martin AMR Vantage GTE
}
_PROTOTYPE = {      # modern sports prototypes; historic ones are asked about
    1317,   # 2010 Chevrolet #55 Level 5 Oreca FLM09
    2240,   # 2014 Mazda #70 SpeedSource Lola B12/80
    2271,   # 2014 Audi #2 Joest R18 e-tron quattro
    2302,   # 2014 Toyota #8 TS040 HYBRID
    2368,   # 2015 Nissan #23 GT-R LM NISMO
    2409,   # 2015 Ford #02 Chip Ganassi Riley Mk XXVI Daytona Prototype
    2485,   # 2015 Chevrolet #10 Konica Minolta Corvette Daytona Prototype
    2774,   # 2017 Porsche #2 919 Hybrid
    2967,   # 2017 Oreca #38 Jackie Chan DC Racing Oreca 07
    3420,   # 2020 Acura #6 ARX-05 DPi
    3460,   # 2019 Ginetta #6 Team LNT G60-LT-P1
    3669,   # 2021 Cadillac #31 Whelen DPi-V.R
    3792,   # 2023 Cadillac #31 Whelen V-Series.R
    3866,   # 2023 Cadillac #01 V-Series.R
    3867,   # 2023 Cadillac #2 V-Series.R
    3913,   # 2023 BMW Team RLL M Hybrid V8 #25
}
_TOURING = {
    2314,   # 2014 Ford #17 AMD Tuning Focus ST BTCC
    2852,   # 2018 Audi #1 Sport RS 3 LMS
    2875,   # 2017 Mercedes-Benz #33 Ciceley A-Class (A45)
    3161,   # 2018 Volkswagen #22 Experion Golf GTI
    3231,   # 2017 Vauxhall #66 Power Maxed Astra
    3243,   # 2018 Peugeot #7 DG Sport 308
    3272,   # 2018 Subaru #1 Adrian Flux Levorg GT
    3532,   # 2020 Hyundai #98 Bryan Herta Veloster N
    3537,   # 2020 MG #20 MG6 XPower
    3545,   # 2020 Honda #73 LA Honda World Racing Civic
    3552,   # 2020 Lynk & Co #62 Cyan Racing 03
    3676,   # 2021 Hyundai Elantra N #98
}
_SUPERCARS = {
    2118,   # 2013 Holden Xbox Racing Team Commodore VF
    2760,   # 2017 Ford #17 Shell V-Power Falcon FG X
    2796,   # 2017 Holden #22 Walkinshaw VF Commodore
}
_TRANS_AM = {
    3251,   # 2018 Ford #98 Breathless Pro Racing TA Mustang
    3256,   # 2018 Chevrolet #23 Ruman Racing TA Corvette
    3283,   # 2018 Cadillac #57 TA CTS-V
    3292,   # 2019 Dodge #9 American V8 Road Racing TA Challenger
}
_NASCAR = {
    3993,   # 2024 Toyota NASCAR Next Gen Camry XSE
    3994,   # 2024 Chevrolet NASCAR Next Gen Camaro ZL1
    3995,   # 2024 Ford NASCAR Next Gen Mustang Dark Horse
}
_INDYCAR = {
    4208,   # Honda Indy '25
    4209,   # Chevy Indy '25
}

RACE_CLASSES = {o: c for c, group in (
    ("gt3", _GT3), ("gt4", _GT4), ("gte", _GTE), ("prototype", _PROTOTYPE),
    ("touring", _TOURING), ("supercars", _SUPERCARS),
    ("trans_am", _TRANS_AM), ("nascar", _NASCAR), ("indycar", _INDYCAR),
) for o in group}


def class_for(ordinal: int, remembered: dict | None = None) -> str | None:
    """The car's class: the table first, then the driver's own answer for
    this ordinal, else None (not known — ask)."""
    if ordinal in RACE_CLASSES:
        return RACE_CLASSES[ordinal]
    cls = (remembered or {}).get(str(ordinal))
    return cls if cls in CLASS_IDS else None


def label(class_id: str) -> str:
    return dict(CLASSES).get(class_id, class_id.upper())
