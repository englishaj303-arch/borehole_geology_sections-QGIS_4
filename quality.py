"""Data quality report of the loaded boreholes (0.30.2): what is missing or inconsistent in the two CSV files,
as a list of findings and a summary (written to the log of the Data tab).  No Qt / QGIS code."""

TOL = 1e-6

# (key, English title) in the order of the report
CATEGORIES = [
    ("no_layers", "Boreholes without layers"),
    ("bad_interval", "Layers with the bottom not below the top (zero or negative thickness)"),
    ("overlap", "Overlapping layers"),
    ("gap", "Gaps between layers"),
    ("no_surface", "First layer does not start at the surface"),
    ("too_deep", "Layers deeper than the total depth of the borehole"),
    ("no_litho", "Layers without a lithology"),
    ("no_strat", "Layers without a stratigraphy"),
    ("strat_order", "Stratigraphic units in an order that contradicts the sequence"),
    ("loader", "Other warnings of the loader (skipped lines, coordinates, names ...)"),
]
TITLES = dict(CATEGORIES)


# loader messages that the checks above report themselves
_COVERED = ("overlapping layers at", "gap between", ": no layers", "stratigraphy is missing for",
            "more overlaps or gaps", "the first layer starts at", "layers go deeper")


def analyse(boreholes, warnings=(), stratigraphy=True, sequence=None):
    """The findings of a data set: {"boreholes", "layers", "counts": {key: n}, "findings": [(key, borehole, text)],
    "stratigraphy"}.  `warnings` = the messages of core.build_boreholes (listed under "loader" unless the
    check below reports the same thing); `stratigraphy` False = the layers file has no stratigraphy column."""
    findings = []
    n_layers = 0
    for bh in boreholes:
        lay = sorted(bh.layers, key=lambda item: (item.top, item.bottom))
        n_layers += len(lay)
        if not lay:
            findings.append(("no_layers", bh.name, "no layers"))
            continue
        if lay[0].top > TOL:
            findings.append(("no_surface", bh.name, f"the first layer starts at {lay[0].top:g} m"))
        last = 0.0
        for L in lay:
            if L.bottom <= L.top + TOL:
                findings.append(("bad_interval", bh.name, f"{L.top:g} - {L.bottom:g} m ({L.litho})"))
            if L.top < last - TOL:
                findings.append(("overlap", bh.name, f"at {L.top:g} m (the previous layer ends at {last:g} m)"))
            elif L.top > last + TOL and last > 0.0:
                findings.append(("gap", bh.name, f"between {last:g} and {L.top:g} m"))
            last = max(last, L.bottom)
            if not (L.litho or "").strip():
                findings.append(("no_litho", bh.name, f"{L.top:g} - {L.bottom:g} m"))
            if stratigraphy and not L.age:
                findings.append(("no_strat", bh.name, f"{L.top:g} - {L.bottom:g} m ({L.litho})"))
        if last > bh.depth + TOL:
            findings.append(("too_deep", bh.name, f"the layers reach {last:g} m, the total depth is {bh.depth:g} m"))
    if sequence:
        from . import strat_sequence
        for name, depth, upper, lower in strat_sequence.find_conflicts(boreholes, sequence):
            findings.append(("strat_order", name, f"{upper} lies above {lower} at {depth:g} m"))
    for w in warnings:
        low = str(w).lower()                             # 0.32.5: the wording may change its case
        if not any(m in low for m in _COVERED):
            findings.append(("loader", "", str(w)))
    counts = {k: 0 for k, _t in CATEGORIES}
    for key, _b, _t in findings:
        counts[key] += 1
    return {"boreholes": len(boreholes), "layers": n_layers, "counts": counts, "findings": findings,
            "stratigraphy": stratigraphy}


def summary_lines(rep, tr=None):
    tr = tr or (lambda s: s)
    lines = [tr(f"{rep['boreholes']} boreholes, {rep['layers']} layers.")]
    problems = [(k, n) for k, n in rep["counts"].items() if n]
    if not problems:
        lines.append(tr("No problems found."))
    for key, n in problems:
        lines.append(f"{tr(TITLES[key])}: {n}")
    return lines
