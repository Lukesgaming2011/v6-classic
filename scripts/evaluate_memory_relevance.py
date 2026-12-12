"""Compare memory insertion policies using synthetic fixtures and the configured embeddings."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from helpers import vector_memory

FACTS = (
    ("The garage thermostat is made by Ecobee.", "Who makes the garage thermostat?", "Which company built the device that regulates heat in the garage?"),
    ("The aquarium light turns off at 20:15.", "When does the aquarium light turn off?", "At what time does the fish tank go dark?"),
    ("Use centimeters for woodworking measurements.", "What units do I use for woodworking?", "How should dimensions for my carpentry projects be expressed?"),
    ("I send monthly bookkeeping exports as TSV files.", "What format do I use for bookkeeping exports?", "Which file type should I use to send the monthly accounts?"),
    ("My running shoes are Brooks Ghost.", "What running shoes do I wear?", "Which trainers did I pick for jogging?"),
    ("I use Bitwarden to manage my passwords.", "Which password manager do I use?", "Where do I keep my sign-in credentials?"),
    ("Mira leads the Lantern renovation.", "Who leads the Lantern renovation?", "Who is in charge of the Lantern remodel?"),
    ("My preferred newsletter release day is Tuesday.", "What day do I release the newsletter?", "On which weekday does my mailing usually go out?"),
    ("The pantry stock spreadsheet is on the Tern server.", "Where is the pantry stock spreadsheet?", "Which host has the sheet listing what's in the pantry?"),
    ("My preferred tea is genmaicha.", "What is my preferred tea?", "What kind of leaves should you brew for me?"),
    ("The camping checklist is stored in Obsidian.", "Which app stores my camping checklist?", "Where should I look for my list of gear to pack outdoors?"),
    ("The laundry room floor uses slate tiles.", "What is the laundry room floor made of?", "Which material is underfoot in the room with the washing machine?"),
)
UNKNOWN = (
    "What is the capital of Portugal?", "Explain how a rainbow forms.",
    "What's my dog's name?", "What is my preferred morning workout?",
    "Did the library open today?", "Convert 90 seconds to minutes.",
    "What channel is tonight's game on?", "Who invented the bicycle?",
)
NEAR_MISSES = (
    "Who makes my garage door opener?", "When does my terrarium light turn on?",
    "Which format should my bookkeeping database use?", "What size are my hiking shoes?",
    "Who leads the Beacon renovation?", "When does my podcast go out?",
    "What is my preferred tea kettle?", "What is my tent's model number?",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "logs/memory-relevance.json")
    args = parser.parse_args()
    cases = [(query, memory, style) for memory, direct, paraphrase in FACTS
             for query, style in ((direct, "direct"), (paraphrase, "paraphrase"))]
    cases += [(query, None, "unrelated") for query in UNKNOWN]
    cases += [(query, None, "near_miss") for query in NEAR_MISSES]
    memories = [row[0] for row in FACTS]
    report = {}
    with TemporaryDirectory() as temp:
        for backend in ("embeddinggemma2", "hash"):
            with patch.object(vector_memory, "INDEX_FILE", str(Path(temp) / (backend + ".json"))):
                index = vector_memory.VectorMemoryIndex()
                if backend == "hash":
                    index._neural_tried = True
                rows = []
                try:
                    for query, expected, style in cases:
                        scored = index.score_items(query, memories)
                        rows.append(dict(query=query, expected=expected, style=style,
                                         previous=[item for hybrid, _, item in scored if hybrid > 0.04][:3],
                                         gated=[item for _, relevant, item in scored if relevant][:3]))
                    if backend == "embeddinggemma2" and not any(
                            key.startswith("embeddinggemma2-v1:") for key in index.cache):
                        raise RuntimeError("EmbeddingGemma 2 failed to load.")
                finally:
                    if backend == "embeddinggemma2" and hasattr(index._neural_embedder, "close"):
                        index._neural_embedder.close()
                summary = {}
                for mode in ("previous", "gated"):
                    summary[mode] = {
                        style: {"cases": sum(row["style"] == style for row in rows),
                                "top3": sum(row["expected"] in row[mode] for row in rows if row["style"] == style),
                                "inserted": sum(bool(row[mode]) for row in rows if row["style"] == style)}
                        for style in ("direct", "paraphrase", "unrelated", "near_miss")}
                report[backend] = {"summary": summary, "cases": rows}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({key: result["summary"] for key, result in report.items()}, indent=2))


if __name__ == "__main__":
    main()
