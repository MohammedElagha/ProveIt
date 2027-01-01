#!/usr/bin/env python3
"""Score the claim patterns on labeled sentences: claims.py [claims_a.txt claims_b.txt] [-v]. No model."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
from proveit_lib import claims  # noqa: E402

NAMES = {"explicit": "E", "ambiguous": "A"}


def score(name):
    rows = [line.split("|", 2) for line in (HERE / name).read_text(encoding="utf-8").splitlines() if line and not line.startswith("# source")]
    wrong, true, claimed, found, kind, compound, split, said, shown = [], 0, 0, 0, 0, 0, 0, 0, 0
    for source, label, text in rows:
        lines = text.replace("¦", "|").split("\\n")  # ¦ stands for | inside a text
        if source == "message":
            hits = claims.find(lines, "message", message=True)
        else:
            hits = claims.in_file("a.md" if source == "prose" else "a.js" if text[0] == "/" else "a.py", lines)
        got = NAMES[hits[0]["kind"]] if hits else "-"
        if label == "E2":  # two claims in one statement: both have to be listed
            compound += 1
            split += len(hits) >= 2
            label = "E"
        if source == "message":  # a missed claim still reaches the reader if it is among the other statements
            said += label != "-"
            shown += label != "-" and bool(hits or claims.unmatched(lines))
        claimed += label != "-"
        found += got != "-"
        true += label != "-" and got != "-"
        kind += label != "-" and got == label
        if got != label:
            wrong.append("  expected %s, got %s: %s" % (label, got, text))
    return {"set": name, "sentences": len(rows), "claims": claimed, "found": found, "precision": round(100 * true / found, 1),
            "recall": round(100 * true / claimed, 1), "right_kind": "%d/%d" % (kind, true), "both_parts": "%d/%d" % (split, compound), "shown_of_messages": "%d/%d" % (shown, said)}, wrong


if __name__ == "__main__":
    for item in [a for a in sys.argv[1:] if a != "-v"] or ["claims_a.txt", "claims_b.txt"]:
        result, wrong = score(item)
        print(result)
        if "-v" in sys.argv:
            print("\n".join(wrong))
