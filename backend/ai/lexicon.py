"""Word lists used to keep fact extraction precise. Extend these lists to tune the extractor."""


def _words(block: str) -> frozenset[str]:
    return frozenset(block.split())


# Singular lemmas of physical, tangible things that matter in an investigation.
# A noun that is not in this list is NOT reported as an object (abstract nouns such as
# "report", "idea" or "decision" must never appear as physical objects).
PHYSICAL_OBJECTS = _words("""
knife gun pistol revolver rifle shotgun firearm weapon sword dagger machete axe hatchet hammer bat club
stick rod crowbar screwdriver wrench spanner pipe chain blade razor bullet cartridge casing grenade bomb
explosive taser baton whip scissors pliers drill saw chisel cutter spear brick stone rock
car van truck lorry bus bike bicycle motorcycle motorbike scooter auto rickshaw taxi cab jeep suv tractor
vehicle ambulance tempo cart boat train
jacket coat shirt t-shirt tshirt trouser pant jeans shorts hat cap helmet mask glove scarf shawl hoodie
sweater jumper uniform dress skirt saree kurta shoe boot sandal slipper sock belt glasses spectacles
sunglasses watch ring necklace bracelet earring jewellery jewelry
bag backpack handbag purse wallet suitcase briefcase box carton parcel package envelope bottle glass cup mug
can jar bucket container basket sack tube cylinder
phone mobile smartphone cellphone laptop computer tablet camera cctv television tv radio speaker charger
battery wire cable router drive usb pendrive disk keyboard monitor printer recorder device headphone
earphone flashlight torch lamp light
door window gate lock key chair table desk bed sofa couch cupboard cabinet shelf drawer safe locker mirror
curtain carpet rug mat ladder stair fence wall roof
rope string tape cloth towel blanket pillow
letter note passport card licence license book notebook pen pencil photograph photo picture poster sign
banner cash money coin gold umbrella cigarette lighter matchbox match fuel petrol syringe pill
stain bloodstain footprint fingerprint debris shard fragment hair fibre fiber
""")

# Generic academic / technical subject names that NER often mislabels as places or people.
TOPIC_TERMS = frozenset({
    "artificial intelligence", "machine learning", "deep learning", "data science", "computer science",
    "information technology", "computer vision", "natural language processing", "cyber security",
    "cybersecurity", "software engineering", "civil engineering", "mechanical engineering",
    "electrical engineering", "electronics", "mathematics", "physics", "chemistry", "biology",
    "economics", "statistics", "literature", "history", "geography", "philosophy", "psychology",
    "sociology", "management", "business administration", "big data", "cloud computing",
    "internet of things", "blockchain", "robotics", "criminal law", "civil law", "forensic science",
    "data mining", "neural network", "neural networks", "computer networks", "operating system",
})

# Capitalised words that are roles, pronouns or titles, never a person's name on their own.
NON_PERSON_WORDS = _words("""
witness suspect victim officer police court judge accused complainant defendant plaintiff sir madam
mr mrs ms miss dr prof the a an he she they i we you it his her their monday tuesday wednesday thursday
friday saturday sunday january february march april may june july august september october november
december
""")

# Lower-case particles that can appear inside a real name ("Ludwig van Beethoven", "Ahmed bin Ali").
NAME_PARTICLES = _words("de del della di da van von der den la le el bin ibn bint al ben")

# Words that can end (or head) a place name.
LOC_SUFFIXES = _words("""
street st road rd avenue ave lane nagar colony market station park hospital school college university
bridge junction circle chowk highway mall temple church mosque bank airport stand complex plaza square gate
building hotel restaurant cafe tower factory warehouse office
""")

# Adjectives that are genuinely part of place names ("New Delhi", "North Block").
LOC_ADJECTIVES = _words("""
new old north south east west northern southern eastern western upper lower central greater great grand
saint san santa fort port mount
""")

# Small words allowed in lower case inside a place name ("Bank of India").
LOC_CONNECTORS = _words("of the de la and on upon")

# Leading words to trim from regex-found addresses ("Near Main Street" -> "Main Street").
LEADING_STOPWORDS = _words("""
at near in on by behind outside inside opposite beside along from to the a an around towards toward
""")
