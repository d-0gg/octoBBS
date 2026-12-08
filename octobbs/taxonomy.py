"""Browse groups and a transparent, rule-based classifier."""

from __future__ import annotations

import re
from typing import Any

# Keep this order stable: it is the browse order and the article's primary badge.
GROUPS: list[dict[str, str]] = [
    {
        "key": "fishes",
        "name": "FISHES",
        "blurb": "Overview articles about fish as a group.",
    },
    {
        "key": "bony-fish",
        "name": "BONY FISHES",
        "blurb": "Ray-finned fishes, the largest group of vertebrates.",
    },
    {
        "key": "sharks-rays",
        "name": "SHARKS & RAYS",
        "blurb": "Cartilaginous fishes: sharks, rays, skates and chimaeras.",
    },
    {
        "key": "lobe-finned-fish",
        "name": "LOBE-FINNED FISHES",
        "blurb": "Coelacanths and lungfishes.",
    },
    {
        "key": "jawless-fish",
        "name": "JAWLESS FISHES",
        "blurb": "Hagfishes and lampreys.",
    },
    {
        "key": "freshwater-life",
        "name": "FRESHWATER LIFE",
        "blurb": "Species recorded from rivers, lakes and streams (a cross-list).",
    },
    {
        "key": "marine-mammals",
        "name": "MARINE MAMMALS",
        "blurb": "Whales, dolphins, seals, sea otters and sirenians.",
    },
    {
        "key": "seabirds",
        "name": "SEABIRDS",
        "blurb": "Birds that feed at sea or nest on coasts.",
    },
    {
        "key": "marine-reptiles",
        "name": "MARINE REPTILES",
        "blurb": "Sea turtles, sea snakes and marine iguanas.",
    },
    {
        "key": "molluscs",
        "name": "MOLLUSCS & CEPHALOPODS",
        "blurb": "Octopuses, squid, cuttlefish, clams, snails and kin.",
    },
    {
        "key": "crustaceans",
        "name": "CRUSTACEANS",
        "blurb": "Crabs, shrimps, lobsters, krill and copepods.",
    },
    {
        "key": "cnidarians",
        "name": "CORALS, JELLIES & ANEMONES",
        "blurb": "Cnidarians and their close relatives.",
    },
    {
        "key": "echinoderms",
        "name": "ECHINODERMS",
        "blurb": "Sea stars, urchins, sea cucumbers and brittle stars.",
    },
    {
        "key": "other-invertebrates",
        "name": "OTHER INVERTEBRATES",
        "blurb": "Sponges, tunicates, worms and minor marine phyla.",
    },
    {
        "key": "algae",
        "name": "ALGAE & SEAWEED",
        "blurb": "Marine and freshwater algae, including kelps and diatoms.",
    },
    {
        "key": "seagrasses",
        "name": "SEAGRASSES",
        "blurb": "Flowering plants that grow in seawater.",
    },
]

GROUP_BY_KEY = {group["key"]: group for group in GROUPS}

HABITAT_LABELS = {
    "marine": "MARINE",
    "freshwater": "FRESHWATER",
    "both": "MARINE + FRESHWATER",
    "unknown": "HABITAT NOT STATED",
}

FISH_GROUPS = {"fishes", "bony-fish", "sharks-rays", "lobe-finned-fish", "jawless-fish"}

FRESHWATER_RE = re.compile(
    r"\b(freshwater|fresh water|river|lake|stream|pond|reservoir|floodplain|"
    r"amazon basin|congo basin|mekong|danube|murray-darling)\b",
    re.I,
)
MARINE_RE = re.compile(
    r"\b(marine|saltwater|salt water|sea|oceans?|reefs?|estuar\w*|pelagic|"
    r"benthic|coastal|intertidal|deep[- ]sea|abyssal)\b",
    re.I,
)


def _haystack(
    title: str, categories: list[str], taxobox: dict[str, str], lead: str = ""
) -> str:
    fields = [
        title,
        " ".join(categories),
        lead[:700],
        taxobox.get("classis", ""),
        taxobox.get("ordo", ""),
        taxobox.get("familia", ""),
        taxobox.get("genus", ""),
        taxobox.get("species", ""),
        taxobox.get("taxon", ""),
        taxobox.get("habitat", ""),
        taxobox.get("range", ""),
    ]
    return " ".join(fields).lower()


def _habitat_from(text: str) -> str | None:
    freshwater = bool(FRESHWATER_RE.search(text))
    marine = bool(MARINE_RE.search(text))
    if freshwater and marine:
        return "both"
    if freshwater:
        return "freshwater"
    if marine:
        return "marine"
    return None


def infer_habitat(categories: list[str], taxobox: dict[str, str], lead: str = "") -> str:
    # Categories and the taxobox are curated; trust them before prose.  Image
    # captions are excluded: an aquarium name can contain "Sea" without the
    # species being marine.
    curated = " ".join(categories) + " " + " ".join(
        taxobox.get(key, "") for key in ("habitat", "range")
    )
    signal = _habitat_from(curated)
    if signal:
        return signal

    lead_text = lead[:900]
    if _matches(lead_text, r"\bfreshwater\b") and _matches(
        lead_text, r"\b(marine|saltwater|salt water)\b"
    ):
        # "A freshwater fish, unlike its marine relatives" is a freshwater
        # species, not a species of both habitats.
        if _matches(
            lead_text,
            r"\bfreshwater (fish|species|habitat|waters?|rivers?|ecosystems?|lakes?)\b",
        ):
            return "freshwater"
        return "both"
    return _habitat_from(lead_text) or "unknown"


def _matches(text: str, pattern: str) -> bool:
    return re.search(pattern, text, re.I) is not None


def classify(
    title: str,
    categories: list[str],
    taxobox: dict[str, str],
    lead: str = "",
) -> dict[str, Any]:
    text = _haystack(title, categories, taxobox)
    category_text = " ".join(categories).lower()
    habitat = infer_habitat(categories, taxobox, lead)

    group: str | None = None

    if title.strip().lower() == "fish":
        group = "fishes"
    elif _matches(
        text, r"\bseagrass\b|\bseagrasses\b|\bposidonia\b|\bzostera\b|\bhalophila\b"
    ):
        group = "seagrasses"
    elif _matches(
        text,
        r"\balgae\b|\bseaweed\b|\bkelp\b|\bphaeophyceae\b|\brhodophyta\b|"
        r"\bchlorophyta\b|\bdiatom\b|\bdinoflagellate\b|\bcyanobacteria\b|"
        r"\blaminariales\b|\bfucus\b|\bsargassum\b|\bcoralline\b",
    ):
        group = "algae"
    elif _matches(text, r"\bchondrichthyes\b|\bsharks?\b|\brays?\b|\bskates?\b|"
                        r"\bbatoidea\b|\bchimaera\b|\belasmobranch\b"):
        group = "sharks-rays"
    elif _matches(text, r"\bsarcopterygii\b|\bcoelacanth\b|\blungfish\b|\bactinistia\b|\bdipnoi\b"):
        group = "lobe-finned-fish"
    elif _matches(text, r"\bagnatha\b|\bhagfish\b|\blamprey\b|\bmyxini\b|\bpetromyzont"):
        group = "jawless-fish"
    elif _matches(
        text,
        r"\bmarine mammal\b|\bcetacea\b|\bcetaceans?\b|\bwhales?\b|\bdolphins?\b|"
        r"\bporpoise\b|\bpinniped\b|\bseals?\b|\bsea lions?\b|\bwalrus\b|"
        r"\bsirenia\b|\bmanatee\b|\bdugong\b|\botter\b",
    ):
        group = "marine-mammals"
    elif _matches(
        text,
        r"\bseabirds?\b|\bpenguins?\b|\bsphenisciformes\b|\bprocellariiformes\b|"
        r"\bpelecaniformes\b|\bsulidae\b|\bfrigatebirds?\b|\balbatross\b|\bpuffins?\b",
    ):
        group = "seabirds"
    elif _matches(
        text,
        r"\bmarine reptiles?\b|\bsea turtles?\b|\bmarine iguana\b|\bsea snakes?\b|"
        r"\bichthyosaur\b|\bplesiosaur\b|\bmosasaur\b",
    ):
        group = "marine-reptiles"
    elif _matches(
        text,
        r"\bmolluscs?\b|\bmollusks?\b|\bcephalopods?\b|\boctopus\b|\bsquid\b|"
        r"\bcuttlefish\b|\bbivalves?\b|\bgastropods?\b|\bclams?\b|\boysters?\b|"
        r"\bmussels?\b|\bscallops?\b|\bnautilus\b",
    ):
        group = "molluscs"
    elif _matches(
        text,
        r"\bcrustaceans?\b|\bdecapods?\b|\bkrill\b|\bcopepods?\b|\bbarnacles?\b|"
        r"\bshrimps?\b|\bcrabs?\b|\blobsters?\b|\bcrayfish\b|\bamphipods?\b",
    ):
        group = "crustaceans"
    elif _matches(
        text,
        r"\bcnidarians?\b|\bjellyfish\b|\bjellies\b|\bcorals?\b|\banemones?\b|"
        r"\bsiphonophores?\b|\bhydrozoans?\b|\bmedusae\b|\baurelia\b",
    ):
        group = "cnidarians"
    elif _matches(
        text,
        r"\bechinoderms?\b|\bstarfish\b|\bsea stars?\b|\burchins?\b|"
        r"\bsea cucumbers?\b|\bbrittle stars?\b|\bcrinoidea\b|\basteroidea\b",
    ):
        group = "echinoderms"
    elif _matches(
        text,
        r"\bsponges?\b|\btunicates?\b|\bascidians?\b|\bbryozoans?\b|\bannelids?\b|"
        r"\bpolychaetes?\b|\bworms?\b|\bbrachiopods?\b|\brotifers?\b|\bforaminifera\b",
    ):
        group = "other-invertebrates"
    elif _matches(
        text,
        r"\bactinopterygii\b|\bteleostei\b|\bosteichthyes\b|\bray-finned\b|"
        r"\bbony fish\b|\bfish\b",
    ):
        group = "bony-fish"

    if group is None:
        # The lead sentence is a reliable fallback when categories are sparse.
        lead_text = lead[:320].lower()
        if _matches(
            lead_text,
            r"\b(marine mammal|whale|dolphin|porpoise|seal|sea lion|walrus|"
            r"manatee|dugong|sea otter)\b",
        ):
            group = "marine-mammals"
        elif _matches(lead_text, r"\b(seabird|penguin|albatross|petrel|puffin)\b"):
            group = "seabirds"
        elif _matches(lead_text, r"\b(sea turtle|sea snake|marine iguana)\b"):
            group = "marine-reptiles"
        elif _matches(lead_text, r"\b(octopus|squid|cuttlefish|clam|oyster|mussel|scallop)\b"):
            group = "molluscs"
        elif _matches(lead_text, r"\b(crab|shrimp|lobster|krill|copepod|barnacle)\b"):
            group = "crustaceans"
        elif _matches(lead_text, r"\b(jellyfish|coral|sea anemone|anemone)\b"):
            group = "cnidarians"
        elif _matches(lead_text, r"\b(sea star|starfish|sea urchin|sea cucumber)\b"):
            group = "echinoderms"
        elif _matches(lead_text, r"\b(seagrass|sea grass)\b"):
            group = "seagrasses"
        elif _matches(lead_text, r"\b(seaweed|kelp|algae|alga)\b"):
            group = "algae"
        elif _matches(lead_text, r"\b(ray-finned|bony fish|fish|fishes)\b"):
            group = "bony-fish"
        else:
            group = "other-invertebrates" if habitat == "marine" else "fishes"

    groups = [group]
    if habitat in {"freshwater", "both"} and group in FISH_GROUPS:
        groups.append("freshwater-life")
    elif habitat in {"freshwater", "both"} and group == "marine-mammals" and (
        "river" in text or "freshwater" in text
    ):
        groups.append("freshwater-life")
    elif habitat in {"freshwater", "both"} and group == "marine-reptiles" and (
        "river" in text or "freshwater" in text
    ):
        groups.append("freshwater-life")

    # Groups that are overwhelmingly marine can carry that label when the
    # source text never states a habitat.  Bony fishes are not defaulted:
    # freshwater and marine species are both common.
    if habitat == "unknown":
        if group in {
            "sharks-rays",
            "marine-mammals",
            "seabirds",
            "marine-reptiles",
            "seagrasses",
        }:
            habitat = "marine"
        elif group == "fishes" and title.strip().lower() == "fish":
            habitat = "both"

    # Deduplicate while keeping the primary group first.
    seen: list[str] = []
    for key in groups:
        if key in GROUP_BY_KEY and key not in seen:
            seen.append(key)

    return {
        "group": seen[0],
        "groups": seen,
        "habitat": habitat,
    }
