"""Convert supported Office Math structures, keeping uncovered constructs explicit."""

import unicodedata

M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
_OPERATORS = {
    "∑": r"\sum", "∏": r"\prod", "∫": r"\int", "∬": r"\iint", "∮": r"\oint",
    "⋃": r"\bigcup", "⋂": r"\bigcap",
}
_SYMBOLS = {
    **_OPERATORS, "−": "-", "×": r"\times ", "∗": r"\ast ", "÷": r"\div ", "≤": r"\le ",
    "≥": r"\ge ", "≠": r"\ne ", "→": r"\to ", "←": r"\leftarrow ",
    "∞": r"\infty ", "∈": r"\in ", "∉": r"\notin ", "∪": r"\cup ",
    "∩": r"\cap ", "⊂": r"\subset ", "⊆": r"\subseteq ", "∧": r"\land ",
    "∨": r"\lor ", "¬": r"\neg ", "π": r"\pi ", "σ": r"\sigma ", "ρ": r"\rho ",
    "α": r"\alpha ", "β": r"\beta ", "γ": r"\gamma ", "θ": r"\theta ",
    "λ": r"\lambda ", "ε": r"\epsilon ", "δ": r"\delta ", "μ": r"\mu ",
    "…": r"\ldots ", "⋯": r"\cdots ", "（": "(", "）": ")", "⊈": r"\nsubseteq ",
}
_ESCAPES = {"{": r"\{", "}": r"\}", "_": r"\_", "%": r"\%", "#": r"\#",
            "&": r"\&", "$": r"\$", "\\": r"\backslash "}


def _literal(text):
    output = []
    for char in text:
        name = unicodedata.name(char, "")
        styled = 0x1D400 <= ord(char) <= 0x1D7FF or any(
            style in name for style in ("DOUBLE-STRUCK", "BLACK-LETTER", "SCRIPT CAPITAL", "SCRIPT SMALL"))
        symbol = unicodedata.normalize("NFKC", char) if styled or char == "ℎ" else char
        value = _SYMBOLS.get(symbol, _ESCAPES.get(symbol, symbol))
        command = next((command for style, command in (
            ("DOUBLE-STRUCK", "mathbb"), ("FRAKTUR", "mathfrak"), ("BLACK-LETTER", "mathfrak"),
            ("SCRIPT", "mathcal"), ("MONOSPACE", "mathtt"), ("SANS-SERIF", "mathsf"),
            ("BOLD", "boldsymbol")) if styled and style in name), None)
        output.append("\\" + command + "{" + value.rstrip() + "}" if command else value)
    return "".join(output)


def convert_formula(node):
    """Return a derived LaTeX representation and explicit unsupported constructs."""
    issues = set()

    def child(el, name, optional=False):
        found = el.find(M + name)
        if found is None:
            if not optional:
                issues.add("missing_" + name)
            return ""
        return walk(found)

    def prop(el, container, name, default=None):
        found = el.find(M + container + "/" + M + name)
        return found.get(M + "val", default) if found is not None else default

    def hidden(el, container, name):
        return prop(el, container, name, "0") not in ("0", "false", "off")

    def base(value):
        return value if len(value) == 1 else "{" + value + "}"

    def walk(el):
        tag = el.tag
        if not tag.startswith(M):
            return ""
        key = tag[len(M):]
        if key == "t":
            return _literal(el.text or "")
        if key == "r":
            return "".join(walk(n) for n in el if n.tag == M + "t")
        if key in {"oMath", "e", "sub", "sup", "num", "den", "deg", "lim", "fName", "oMathPara"}:
            return "".join(walk(n) for n in el if n.tag.startswith(M) and not n.tag.endswith("Pr"))
        if key in {"sSub", "sSup", "sSubSup"}:
            text = base(child(el, "e"))
            if key != "sSup":
                text += "_{" + child(el, "sub") + "}"
            if key != "sSub":
                text += "^{" + child(el, "sup") + "}"
            return text
        if key == "f":
            variant = prop(el, "fPr", "type", "bar")
            if variant not in ("bar", "lin", "skw"):
                issues.add("fraction_" + variant)
            return r"\frac{" + child(el, "num") + "}{" + child(el, "den") + "}"
        if key == "nary":
            operator = prop(el, "naryPr", "chr", "")
            if operator not in _OPERATORS:
                issues.add("nary_operator")
            text = _OPERATORS.get(operator, _literal(operator))
            for name, prefix in (("sub", "_"), ("sup", "^")):
                if not hidden(el, "naryPr", name + "Hide"):
                    value = child(el, name, optional=True)
                    if value:
                        text += prefix + "{" + value + "}"
            return text + " " + child(el, "e")
        if key == "rad":
            degree = child(el, "deg", optional=True)
            if hidden(el, "radPr", "degHide"):
                degree = ""
            return r"\sqrt" + (f"[{degree}]" if degree else "") + "{" + child(el, "e") + "}"
        if key == "d":
            left = prop(el, "dPr", "begChr", "(")
            right = prop(el, "dPr", "endChr", ")")
            sep = prop(el, "dPr", "sepChr", "|")
            delimiters = {"{": r"\{", "}": r"\}", "（": "(", "）": ")", "⌊": r"\lfloor", "⌋": r"\rfloor",
                          "⌈": r"\lceil", "⌉": r"\rceil", "⟨": r"\langle", "⟩": r"\rangle"}
            def delim(token):
                if token in ("(", ")", "[", "]", "|", "."):
                    return token
                if token in delimiters:
                    return delimiters[token]
                if token:
                    issues.add("delimiter")
                return "."
            return (r"\left" + delim(left) + _literal(sep).join(walk(e) for e in el.findall(M + "e"))
                    + r"\right" + delim(right))
        if key in {"m", "eqArr"}:
            rows = ([" & ".join(walk(e) for e in row.findall(M + "e")) for row in el.findall(M + "mr")]
                    if key == "m" else [walk(e) for e in el.findall(M + "e")])
            if not rows:
                issues.add("empty_array")
            return r"\begin{matrix}" + r" \\ ".join(rows) + r"\end{matrix}"
        if key in {"limLow", "limUpp"}:
            return base(child(el, "e")) + ("_" if key == "limLow" else "^") + "{" + child(el, "lim") + "}"
        if key == "func":
            return child(el, "fName") + " " + child(el, "e")
        if key == "acc":
            value = prop(el, "accPr", "chr", "\u0302")
            accents = {"\u0302": r"\hat", "\u0305": r"\bar", "\u0303": r"\tilde",
                       "\u0307": r"\dot", "\u0308": r"\ddot", "\u20d7": r"\vec"}
            if value not in accents:
                issues.add("accent")
                return child(el, "e")
            return accents[value] + "{" + child(el, "e") + "}"
        if key == "bar":
            return (r"\underline" if prop(el, "barPr", "pos", "top") == "bot" else r"\overline") + "{" + child(el, "e") + "}"
        issues.add("unsupported_" + key)
        # Keep readable tokens of an unsupported node, clearly marked partial.
        return "".join(_literal(n.text or "") for n in el.iter(M + "t"))

    raw = "".join(n.text or "" for n in node.iter(M + "t"))
    latex = walk(node)
    if any(unicodedata.category(c) == "Co" for c in raw):
        issues.add("private_use_symbol")
    if not latex.strip():
        issues.add("empty_formula")
    return {"latex": latex, "raw_math_text": raw,
            "status": "partial" if issues else "parsed", "issues": sorted(issues)}
