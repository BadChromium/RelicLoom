"""Display order only. Preset keys and numerical weights stay in relic_scoring."""

POSITIVE_GRADES = (("core", "S"), ("secondary", "A"), ("bonus", "B"))
NEGATIVE_GRADES = (("negligible", "C"), ("harmful", "D"), ("unacceptable", "E"))
TIER_NAMES = dict(POSITIVE_GRADES + NEGATIVE_GRADES)
TIER_ORDER = tuple(TIER_NAMES)
