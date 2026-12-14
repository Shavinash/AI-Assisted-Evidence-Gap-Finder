"""Generator for the evidence-specific sentence-pair dataset (contradiction / consistent / neutral).

Each pair is built from a small "scenario" (people, place, time, objects) so its label is known by
construction. These labels are CANDIDATE labels until a person reviews them: every row carries
`label_source` and `human_verified`, and `prepare_data.py` supports a review workflow that records
reviewer decisions.

Leakage control
  * Scenarios (not individual pairs) are assigned to train / val / test, so related pairs never
    straddle a split.
  * Test scenarios draw names, places and objects from reserved parts of each pool.
  * Some sentence templates ("test-only frames") are never used in train/val, so part of the test
    set measures generalisation to unseen phrasing (`unseen_phrasing` = True).
"""
import hashlib
import random
from dataclasses import dataclass
from datetime import date, timedelta

LABELS = ("contradiction", "consistent", "neutral")

FIRST = ["Ravi", "Priya", "Arjun", "Sana", "John", "David", "Meera", "Anil", "Fatima", "Rahul", "Kavita",
         "Imran", "Neha", "Peter", "Asha", "Vikram", "Sunita", "Karan", "Leela", "Omar", "Divya", "Samuel",
         "Pooja", "Harish", "Nadia", "Ganesh", "Tara", "Yusuf"]
LAST = ["Kumar", "Sharma", "Mehta", "Khan", "Mathew", "Brown", "Iyer", "Verma", "Sheikh", "Das", "Rao",
        "Qureshi", "Gupta", "Dsouza", "Nair", "Singh", "Patel", "Reddy", "Joseph", "Ali", "Menon", "Bose",
        "Pillai", "Chopra", "Fernandes", "Joshi", "Banerjee", "Thomas"]
PLACES = ["the railway station", "the bus stand", "the central market", "the city hospital",
          "the old bridge", "the petrol pump", "the college gate", "the shopping mall", "the parking lot",
          "the post office", "the temple street", "the ferry terminal", "the cinema hall", "the bank branch",
          "the metro entrance", "the fish market", "the town hall", "the jewellery shop", "the sports ground",
          "the grain warehouse"]
WEAPONS = ["a knife", "a screwdriver", "a hammer", "a crowbar", "a metal rod", "a wooden stick", "a pistol",
           "a glass bottle", "a brick", "an axe", "a baseball bat", "an iron chain", "a kitchen cleaver",
           "a wrench"]
COLOURS = ["red", "blue", "white", "black", "silver", "green", "yellow", "grey", "maroon", "orange"]
VEHICLES = ["car", "van", "motorcycle", "truck", "scooter", "auto-rickshaw", "jeep", "bus"]
GARMENTS = ["jacket", "shirt", "hoodie", "coat", "t-shirt"]
DOORS = ["front door", "back door", "side door", "rear gate", "main gate", "kitchen door", "garage door"]
DIRECTIONS = ["north", "south", "east", "west"]
NUMBER_WORDS = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}
HOUR_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight",
              9: "nine", 10: "ten", 11: "eleven", 12: "twelve"}
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]


@dataclass
class Frame:
    id: str
    text: str
    test_only: bool = False


def _frames(prefix: str, regular: list[str], test: list[str]) -> list[Frame]:
    return ([Frame(f"{prefix}{i}", t) for i, t in enumerate(regular, 1)]
            + [Frame(f"{prefix}T{i}", t, True) for i, t in enumerate(test, 1)])


TIME_FRAMES = _frames("time", [
    "The incident occurred at {v}.", "The incident happened at {v}.",
    "{person} stated that the incident took place at {v}.", "According to the complaint, the incident took place at {v}.",
    "CCTV records show the incident at {v}.",
], ["The offence was committed at {v}.", "In {person}'s account, the incident happened at {v}."])
DATE_FRAMES = _frames("date", [
    "The incident occurred on {v}.", "The incident happened on {v}.", "{person} stated that the incident took place on {v}.",
    "According to the complaint, the incident took place on {v}.", "CCTV records place the incident on {v}.",
], ["The offence was committed on {v}.", "In {person}'s account, the incident happened on {v}."])
PLACE_FRAMES = _frames("place", [
    "The incident took place at {v}.", "{person} said the incident happened at {v}.",
    "The complaint records the location of the incident as {v}.",
    "The incident was captured on camera at {v}.",
], ["The offence was committed at {v}.", "According to {person}, the scene of the crime was {v}."])
WEAPON_FRAMES = _frames("weapon", [
    "The weapon used in the attack was {v}.", "The attacker used {v}.",
    "{person} told the police the attacker used {v}.", "The injuries were caused by {v}.",
], ["The assailant was armed with {v}.", "{person} described the weapon as {v}."])
VEHICLE_FRAMES = _frames("vehicle", [
    "The suspect fled in {v}.", "{person} saw the suspect drive away in {v}.", "The getaway vehicle was {v}.",
    "CCTV shows the suspect leaving in {v}.",
], ["The escape vehicle was described as {v}.", "{person} noted that {v} was used to flee."])
COUNT_FRAMES = _frames("count", [
    "{v} intruders entered the shop.", "{person} saw {v} intruders enter the shop.",
    "The owner reported {v} intruders.", "Police recorded {v} intruders at the shop.",
], ["The shop was broken into by {v} intruders.", "{person} counted {v} intruders."])
CLOTHING_FRAMES = _frames("cloth", [
    "The suspect was wearing {v}.", "{person} said the suspect wore {v}.", "CCTV shows the suspect in {v}.",
    "The suspect was dressed in {v}.",
], ["The intruder had on {v}.", "{person} remembered the suspect in {v}."])
ENTRY_FRAMES = _frames("entry", [
    "The suspect entered through the {v}.", "{person} said the intruder came in through the {v}.",
    "Entry was gained through the {v}.",
], ["The break-in happened via the {v}.", "{person} found the {v} forced open."])
DIRECTION_FRAMES = _frames("dir", [
    "The suspect fled towards the {v}.", "{person} saw the suspect run towards the {v}.",
    "The suspect was last seen heading {v}.",
], ["The offender escaped {v}wards.", "Witnesses say the suspect went {v}."])

# (affirmative, affirmative paraphrase, negative, negative paraphrase)
NEGATION_FRAMES = [
    ("neg1", False, "{person} was present at the scene.", "{person} was at the scene.",
     "{person} was not present at the scene.", "{person} was absent from the scene."),
    ("neg2", False, "The door was locked when the police arrived.", "The police found the door locked on arrival.",
     "The door was not locked when the police arrived.", "The door was unlocked when the police arrived."),
    ("neg3", False, "The victim was injured in the attack.", "The victim sustained injuries in the attack.",
     "The victim was not injured in the attack.", "The victim was unhurt in the attack."),
    ("neg4", False, "The alarm went off during the break-in.", "The alarm sounded during the break-in.",
     "The alarm did not go off during the break-in.", "The alarm stayed silent during the break-in."),
    ("neg5", False, "{person} knew the suspect.", "{person} was acquainted with the suspect.",
     "{person} did not know the suspect.", "{person} was a stranger to the suspect."),
    ("neg6", False, "The shop was open at the time of the incident.", "The shop was open for business when the incident happened.",
     "The shop was closed at the time of the incident.", "The shop was shut when the incident happened."),
    ("negT1", True, "{person} saw the incident.", "{person} witnessed the incident.",
     "{person} did not see the incident.", "{person} missed the incident."),
    ("negT2", True, "The CCTV camera was working.", "The CCTV camera was functioning.",
     "The CCTV camera was not working.", "The CCTV camera was out of order."),
]
# (statement, contradicting statement, consistent paraphrase)
EVENT_FRAMES = [
    ("ev1", False, "The suspect fled the scene.", "The suspect stayed at the scene.", "The suspect ran away from the scene."),
    ("ev2", False, "The window was broken.", "The window was intact.", "The window was smashed."),
    ("ev3", False, "The victim was taken to hospital.", "The victim refused to go to hospital.", "The victim was rushed to the hospital."),
    ("ev4", False, "The shopkeeper called the police.", "The shopkeeper did not contact the police.", "The shopkeeper phoned the police."),
    ("ev5", False, "The suspect entered the shop alone.", "The suspect entered the shop with a companion.", "The suspect went into the shop by himself."),
    ("ev6", False, "The victim was conscious when found.", "The victim was unconscious when found.", "The victim was awake when found."),
    ("ev7", False, "{person} was standing near the entrance.", "{person} was sitting inside the shop.", "{person} was waiting close to the entrance."),
    ("ev8", False, "{person} drove the vehicle.", "{person} was a passenger in the vehicle.", "{person} was the driver of the vehicle."),
    ("ev9", False, "The suspect was carrying a bag.", "The suspect was empty-handed.", "The suspect had a bag in his hand."),
    ("ev10", False, "{person} shouted at the suspect.", "{person} stayed silent during the confrontation.", "{person} yelled at the suspect."),
    ("ev11", False, "The lights in the shop were on.", "The lights in the shop were off.", "The shop lights were switched on."),
    ("ev12", False, "{person} reached the scene on foot.", "{person} reached the scene by car.", "{person} walked to the scene."),
    ("evT1", True, "The vehicle was parked outside the house.", "The vehicle was parked inside the garage.", "The vehicle stood outside the house."),
    ("evT2", True, "The gate was open.", "The gate was closed.", "The gate was left open."),
    ("evT3", True, "The back shutter was down.", "The back shutter was raised.", "The rear shutter was lowered."),
    ("evT4", True, "{person} was alone in the office.", "{person} was with a colleague in the office.", "{person} was on their own in the office."),
]
# (statement, statement with the order reversed, statement with the same order in other words)
ORDER_FRAMES = [
    ("ord1", False, "The alarm sounded before the suspect entered the shop.", "The suspect entered the shop before the alarm sounded.",
     "The suspect entered the shop after the alarm sounded."),
    ("ord2", False, "{person} called the police before the ambulance arrived.", "The ambulance arrived before {person} called the police.",
     "The ambulance arrived after {person} called the police."),
    ("ord3", False, "The lights went out before the theft.", "The theft happened before the lights went out.",
     "The theft happened after the lights went out."),
    ("ordT1", True, "The shutter was pulled down before the crowd gathered.", "The crowd gathered before the shutter was pulled down.",
     "The crowd gathered after the shutter was pulled down."),
]
# (first statement, second statement) that are about different facts: neither supports nor contradicts the other
INSUFFICIENT = [
    ("ins1", False, "A man was seen near the shop.", "The man was wearing a blue jacket."),
    ("ins2", False, "The suspect ran away from the scene.", "The suspect was carrying a bag."),
    ("ins3", False, "A car was parked outside the shop.", "The car belonged to the shop owner."),
    ("ins4", False, "{person} reported the theft to the police.", "{person} had called the police twice before."),
    ("ins5", False, "The victim was taken to hospital.", "The victim was unconscious on arrival."),
    ("ins6", False, "Two people were standing near the gate.", "One of them was holding a phone."),
    ("ins7", False, "{person} saw a man running from the shop.", "{person} did not recognise the man."),
    ("ins8", False, "{person} was interviewed by the police.", "{person} gave a detailed statement."),
    ("ins9", False, "The shop owner reported a theft.", "The stolen item was a laptop."),
    ("ins10", False, "A witness heard a loud noise.", "The noise came from the back of the building."),
    ("ins11", False, "{person} found the door open.", "{person} had a spare key to the shop."),
    ("ins12", False, "A motorcycle was parked near the entrance.", "The motorcycle had no number plate."),
    ("insT1", True, "A group gathered outside the bank.", "The group included a woman in a green saree."),
    ("insT3", True, "{person} reported hearing shouting.", "{person} lives in the neighbouring building."),
    ("insT4", True, "The suspect fled on foot.", "The suspect was limping."),
    ("insT2", True, "The suspect was seen on the footage.", "The suspect looked about thirty years old."),
]
FILLERS = _frames("fill", [
    "The weather was cloudy that evening.", "The shop sells groceries and household items.",
    "The street is lit by sodium lamps.", "The local police station is open around the clock.",
    "The shopkeeper has run the store for ten years.", "Traffic on the main road was heavy.",
    "The building has two floors.", "The market is crowded on weekends.", "The area has a small public library.",
], ["The nearby school had a holiday that day.", "A tea stall operates beside the road."])
# {person} arrives / acts first, then second event later: natural order, so no hidden contradiction
SEQUENCE_FRAMES = [
    ("seq1", False, "{person} arrived at the scene at {t1}.", "{person} left the scene at {t2}."),
    ("seq2", False, "The shop opened at {t1}.", "The shop closed at {t2}."),
    ("seq3", False, "The call to the police was made at {t1}.", "The ambulance reached the scene at {t2}."),
    ("seq4", False, "The alarm sounded at {t1}.", "The suspect fled at {t2}."),
    ("seqT1", True, "The guard started his shift at {t1}.", "The guard reported the break-in at {t2}."),
]
DATE_SEQUENCE_FRAMES = [
    ("dseq1", False, "The incident occurred on {d1}.", "The complaint was filed on {d2}."),
    ("dseq2", False, "The suspect was seen on {d1}.", "The suspect was arrested on {d2}."),
    ("dseqT1", True, "The theft took place on {d1}.", "The case was registered on {d2}."),
]


# ---------------------------------------------------------------- value helpers
def hour_phrase(h: int) -> str:
    if 5 <= h < 12:
        return "in the morning"
    if 12 <= h < 17:
        return "in the afternoon"
    if 17 <= h < 21:
        return "in the evening"
    return "at night"


def fmt_time(h: int, m: int, style: str) -> str:
    h12 = h % 12 or 12
    ap = "AM" if h < 12 else "PM"
    if style == "12h":
        return f"{h12}:{m:02d} {ap}"
    if style == "12h_lower":
        return f"{h12}:{m:02d} {ap.lower()}"
    if style == "12h_short":
        return f"{h12} {ap}"
    if style == "24h":
        return f"{h:02d}:{m:02d}"
    if style == "hours":
        return f"{h:02d}{m:02d} hours"
    if style == "words":
        base = f"{HOUR_WORDS[h12]} {hour_phrase(h)}"
        return {0: base, 30: f"half past {base}", 15: f"quarter past {base}"}[m]
    if style == "oclock":
        return f"{HOUR_WORDS[h12]} o'clock {hour_phrase(h)}"
    raise ValueError(style)


def time_styles(m: int) -> list[str]:
    styles = ["12h", "12h_lower", "24h", "hours"]
    if m == 0:
        styles += ["12h_short", "oclock", "words"]
    elif m in (15, 30):
        styles += ["words"]
    return styles


def ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def date_styles(d: date) -> list[str]:
    styles = ["dmy", "dmy_ord", "mdy", "iso", "the_of"]
    if d.day > 12:
        styles.append("slash")  # dd/mm/yyyy is only unambiguous when the day is above 12
    return styles


def fmt_date(d: date, style: str) -> str:
    month = MONTHS[d.month - 1]
    return {
        "dmy": f"{d.day} {month} {d.year}", "dmy_ord": f"{ordinal(d.day)} {month} {d.year}",
        "mdy": f"{month} {d.day}, {d.year}", "iso": d.isoformat(),
        "the_of": f"the {ordinal(d.day)} of {month} {d.year}", "slash": f"{d.day:02d}/{d.month:02d}/{d.year}",
    }[style]


# ---------------------------------------------------------------- scenario
def _pool(pool: list[str], split: str) -> list[str]:
    cut = max(1, int(len(pool) * 0.8))
    return pool[cut:] if split == "test" else pool[:cut]


@dataclass
class Scenario:
    index: int
    split: str
    people: list[str]
    place_pool: list[str]
    weapon_pool: list[str]


def make_scenario(rng: random.Random, index: int, split: str) -> Scenario:
    firsts, lasts = _pool(FIRST, split), _pool(LAST, split)
    people = []
    while len(people) < 2:
        name = f"{rng.choice(firsts)} {rng.choice(lasts)}"
        if name not in people:
            people.append(name)
    return Scenario(index, split, people, _pool(PLACES, split), _pool(WEAPONS, split))


def _pick(rng, frames: list[Frame], allow_test: bool, force_test: bool = False) -> Frame:
    regular = [f for f in frames if not f.test_only]
    test = [f for f in frames if f.test_only]
    if allow_test and test and (force_test or rng.random() < 0.5):
        return rng.choice(test)
    return rng.choice(regular)


def _row(sc: Scenario, category: str, a: str, b: str, label: str, ids: list[str], unseen: bool, rng) -> dict:
    if rng.random() < 0.5:
        a, b = b, a
    return {"statement_a": a, "statement_b": b, "label": label, "category": category,
            "template_ids": "|".join(ids), "scenario_id": f"s{sc.index}", "split": sc.split,
            "unseen_phrasing": bool(unseen), "label_source": "template", "human_verified": False}


# ---------------------------------------------------------------- generators
def _property_pairs(rng, sc, category, frames, make, other, render, p=0.5):
    allow = sc.split == "test"
    out = []
    value = make(rng, sc)
    different = other(rng, sc, value)
    if rng.random() < p:  # contradiction: same slot, different value
        fa, fb = _pick(rng, frames, allow), _pick(rng, frames, allow)
        pa, pb = rng.choice(sc.people), rng.choice(sc.people)
        a = fa.text.format(v=render(rng, value, None)[0], person=pa)
        b = fb.text.format(v=render(rng, different, None)[0], person=pb)
        out.append(_row(sc, category, a, b, "contradiction", [fa.id, fb.id], fa.test_only or fb.test_only, rng))
    if rng.random() < p:  # consistent: same value, different wording / format
        fa, fb = _pick(rng, frames, allow), _pick(rng, frames, allow)
        text_a, style = render(rng, value, None)
        text_b, _ = render(rng, value, style)
        pa, pb = rng.choice(sc.people), rng.choice(sc.people)
        a = fa.text.format(v=text_a, person=pa)
        b = fb.text.format(v=text_b, person=pb)
        if a != b:
            out.append(_row(sc, category, a, b, "consistent", [fa.id, fb.id], fa.test_only or fb.test_only, rng))
    return out


def _time_value(rng, sc):
    return (rng.randint(1, 23), rng.choice([0, 0, 0, 15, 30]))


def _time_other(rng, sc, v):
    return ((v[0] + rng.choice([-5, -4, -3, -2, -1, 1, 2, 3, 4, 5]) - 1) % 23 + 1, v[1])


def _time_render(rng, v, avoid):
    styles = [s for s in time_styles(v[1]) if s != avoid] or time_styles(v[1])
    style = rng.choice(styles)
    return fmt_time(v[0], v[1], style), style


def _date_value(rng, sc):
    return date(2023, 1, 1) + timedelta(days=rng.randint(0, 1400))


def _date_other(rng, sc, v):
    return v + timedelta(days=rng.choice([-1, 1, 2, -2, 3, 7, -7, 15, 30, -30, 45]))


def _date_render(rng, v, avoid):
    styles = [s for s in date_styles(v) if s != avoid] or date_styles(v)
    style = rng.choice(styles)
    return fmt_date(v, style), style


def _plain_render(rng, v, avoid):
    return v, None


def _count_render(rng, v, avoid):
    style = rng.choice([s for s in ("word", "digit") if s != avoid] or ["word"])
    return (NUMBER_WORDS[v] if style == "word" else str(v)), style


def _pair_from(pool_fn):
    def other(rng, sc, v):
        return rng.choice([x for x in pool_fn(sc) if x != v])
    return other


def _a(word: str) -> str:
    return "an" if word[0] in "aeiou" else "a"


def _described(colour: str, noun: str) -> str:
    return f"{_a(colour)} {colour} {noun}"


def _vehicle_value(rng, sc):
    return _described(rng.choice(COLOURS), rng.choice(VEHICLES))


def _vehicle_other(rng, sc, v):
    """Change either the colour or the type of vehicle, so the two descriptions cannot both be true."""
    _, colour, kind = v.split(" ", 2)
    if rng.random() < 0.5:
        return _described(rng.choice([c for c in COLOURS if c != colour]), kind)
    return _described(colour, rng.choice([k for k in VEHICLES if k != kind]))


def _garment_value(rng, sc):
    return _described(rng.choice(COLOURS), rng.choice(GARMENTS))


def _garment_other(rng, sc, v):
    _, colour, garment = v.split(" ", 2)
    return _described(rng.choice([c for c in COLOURS if c != colour]), garment)


def _unrelated_pairs(rng, sc, allow):
    """Two sentences about different facts (or a fact and filler) are neutral."""
    heads = [TIME_FRAMES, DATE_FRAMES, PLACE_FRAMES, WEAPON_FRAMES, VEHICLE_FRAMES, CLOTHING_FRAMES, FILLERS]
    ha, hb = rng.sample(heads, 2)
    fa, fb = _pick(rng, ha, allow), _pick(rng, hb, allow)

    def fill(frame):
        t = frame.text
        values = {"person": rng.choice(sc.people), "v": ""}
        if frame in TIME_FRAMES:
            values["v"] = _time_render(rng, _time_value(rng, sc), None)[0]
        elif frame in DATE_FRAMES:
            values["v"] = _date_render(rng, _date_value(rng, sc), None)[0]
        elif frame in PLACE_FRAMES:
            values["v"] = rng.choice(sc.place_pool)
        elif frame in WEAPON_FRAMES:
            values["v"] = rng.choice(sc.weapon_pool)
        elif frame in VEHICLE_FRAMES:
            values["v"] = _vehicle_value(rng, sc)
        elif frame in CLOTHING_FRAMES:
            values["v"] = _garment_value(rng, sc)
        return t.format(**values)

    return fill(fa), fill(fb), [fa.id, fb.id], fa.test_only or fb.test_only


def generate_scenario(rng: random.Random, sc: Scenario) -> list[dict]:
    out: list[dict] = []
    allow = sc.split == "test"

    out += _property_pairs(rng, sc, "incident_time", TIME_FRAMES, _time_value, _time_other, _time_render)
    out += _property_pairs(rng, sc, "incident_date", DATE_FRAMES, _date_value, _date_other, _date_render)
    out += _property_pairs(rng, sc, "location", PLACE_FRAMES, lambda r, s: r.choice(s.place_pool),
                           _pair_from(lambda s: s.place_pool), _plain_render)
    out += _property_pairs(rng, sc, "weapon", WEAPON_FRAMES, lambda r, s: r.choice(s.weapon_pool),
                           _pair_from(lambda s: s.weapon_pool), _plain_render)
    out += _property_pairs(rng, sc, "vehicle", VEHICLE_FRAMES, _vehicle_value, _vehicle_other, _plain_render)
    out += _property_pairs(rng, sc, "head_count", COUNT_FRAMES, lambda r, s: r.choice(list(NUMBER_WORDS)),
                           lambda r, s, v: r.choice([n for n in NUMBER_WORDS if n != v]), _count_render)
    out += _property_pairs(rng, sc, "clothing", CLOTHING_FRAMES, _garment_value, _garment_other, _plain_render)
    out += _property_pairs(rng, sc, "entry_point", ENTRY_FRAMES, lambda r, s: r.choice(DOORS),
                           lambda r, s, v: r.choice([d for d in DOORS if d != v]), _plain_render)
    out += _property_pairs(rng, sc, "direction", DIRECTION_FRAMES, lambda r, s: r.choice(DIRECTIONS),
                           lambda r, s, v: r.choice([d for d in DIRECTIONS if d != v]), _plain_render)

    # negation and antonyms
    nf = [f for f in NEGATION_FRAMES if allow or not f[1]]
    for fid, test_only, pos, pos2, neg, neg2 in rng.sample(nf, k=min(3, len(nf))):
        person = rng.choice(sc.people)
        fill = lambda s: s.format(person=person)
        r = rng.random()
        if r < 0.4:
            out.append(_row(sc, "negation", fill(pos), fill(neg), "contradiction", [fid], test_only, rng))
        elif r < 0.7:
            out.append(_row(sc, "negation", fill(pos), fill(pos2), "consistent", [fid], test_only, rng))
        elif r < 0.85:
            out.append(_row(sc, "negation", fill(neg), fill(neg2), "consistent", [fid], test_only, rng))
        else:
            out.append(_row(sc, "negation", fill(pos), fill(neg2), "contradiction", [fid], test_only, rng))

    ef = [f for f in EVENT_FRAMES if allow or not f[1]]
    for fid, test_only, base, contra, para in rng.sample(ef, k=min(3, len(ef))):
        person = rng.choice(sc.people)
        base, contra, para = (t.format(person=person) for t in (base, contra, para))
        if rng.random() < 0.5:
            out.append(_row(sc, "event_description", base, contra, "contradiction", [fid], test_only, rng))
        else:
            out.append(_row(sc, "event_description", base, para, "consistent", [fid], test_only, rng))

    of = [f for f in ORDER_FRAMES if allow or not f[1]]
    fid, test_only, base, reverse, same = rng.choice(of)
    person = rng.choice(sc.people)
    if rng.random() < 0.5:
        out.append(_row(sc, "event_order", base.format(person=person), reverse.format(person=person), "contradiction", [fid], test_only, rng))
    else:
        out.append(_row(sc, "event_order", base.format(person=person), same.format(person=person), "consistent", [fid], test_only, rng))

    # neutral: different events with different times / dates, insufficient information, unrelated facts
    sf = [f for f in SEQUENCE_FRAMES if allow or not f[1]]
    fid, test_only, first, second = rng.choice(sf)
    h1 = rng.randint(6, 19)
    h2 = h1 + rng.randint(1, 3)
    t1, t2 = (h1, rng.choice([0, 30])), (h2, rng.choice([0, 30]))
    person = rng.choice(sc.people)
    st1, st2 = _time_render(rng, t1, None)[0], _time_render(rng, t2, None)[0]
    out.append(_row(sc, "different_events", first.format(person=person, t1=st1), second.format(person=person, t2=st2),
                    "neutral", [fid], test_only, rng))

    df = [f for f in DATE_SEQUENCE_FRAMES if allow or not f[1]]
    fid, test_only, first, second = rng.choice(df)
    d1 = _date_value(rng, sc)
    d2 = d1 + timedelta(days=rng.randint(1, 20))
    out.append(_row(sc, "different_events", first.format(d1=_date_render(rng, d1, None)[0]),
                    second.format(d2=_date_render(rng, d2, None)[0]), "neutral", [fid], test_only, rng))

    inf = [f for f in INSUFFICIENT if allow or not f[1]]
    fid, test_only, a, b = rng.choice(inf)
    person = rng.choice(sc.people)
    out.append(_row(sc, "insufficient_information", a.format(person=person), b.format(person=person),
                    "neutral", [fid], test_only, rng))

    for _ in range(2):
        a, b, ids, unseen = _unrelated_pairs(rng, sc, allow)
        out.append(_row(sc, "unrelated", a, b, "neutral", ids, unseen, rng))
    return out


def _normalise(s: str) -> str:
    return " ".join(s.lower().split())


def build_dataset(n_scenarios: int = 700, seed: int = 42) -> list[dict]:
    """Generate the labelled pairs. 80% / 10% / 10% of scenarios go to train / val / test."""
    rng = random.Random(seed)
    rows, seen = [], set()
    for i in range(n_scenarios):
        frac = i / n_scenarios
        split = "train" if frac < 0.8 else "val" if frac < 0.9 else "test"
        for row in generate_scenario(rng, make_scenario(rng, i, split)):
            a, b = _normalise(row["statement_a"]), _normalise(row["statement_b"])
            key = (frozenset((a, b)), row["label"])
            if a == b or key in seen:
                continue
            seen.add(key)
            row["id"] = hashlib.sha1("|".join(sorted((a, b))).encode()).hexdigest()[:12]
            rows.append(row)
    return rows
