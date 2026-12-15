"""One description of a legend for the sections and the sedimentary records (0.31.2): items in the order of the
stratigraphic sequence, optionally under a header of their stratigraphic unit.  Pure Python."""
from dataclasses import dataclass, field

from . import strat_sequence

HEAD = "head"
ITEM = "item"


@dataclass
class LegendSpec:
    entries: list = field(default_factory=list)       # (HEAD, unit name) or (ITEM, litho)

    def lithologies(self):
        out = []
        for k, t in self.entries:
            if k == ITEM and t not in out:              # a lithology can stand under several units
                out.append(t)
        return out


def build(lithos, layers, order, grouped=True):
    """LegendSpec of `lithos` (in the given order when there is no sequence).  A lithology sits under every
    unit in which it occurs (0.31.15; before: only
    under the youngest one); lithologies of no known unit come last without a header."""
    lithos = list(lithos)
    if not order:
        return LegendSpec([(ITEM, lit) for lit in lithos])
    layers = list(layers)
    lithos = strat_sequence.order_lithologies(lithos, layers, order)
    if not grouped:
        return LegendSpec([(ITEM, lit) for lit in lithos])
    units_of = strat_sequence.units_of_litho(layers, order)
    entries = []
    for u in order:                                     # a lithology of several units is listed under each of them
        items = [lit for lit in lithos if u in units_of.get(lit, ())]
        if items:
            entries.append((HEAD, u))
            entries += [(ITEM, lit) for lit in items]
    entries += [(ITEM, lit) for lit in lithos if not units_of.get(lit)]
    return LegendSpec(entries)
