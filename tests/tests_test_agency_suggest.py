import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
from core.name_matching import suggest_agency_names as s

NAMES = ["Sharma Medical Agency", "Gupta Pharma", "Medilife Pharmaceuticals", "Rajesh Traders", "Sharma Drug House 2"]


def test_half_name_suggests_the_full_one():
    assert s("Rajesh", ["Rajesh Gupta Traders", "Gupta Pharma"]) == ["Rajesh Gupta Traders"]     # first word only
    assert s("Gupta", ["Rajesh Gupta Traders"]) == ["Rajesh Gupta Traders"]
    assert s("Medi", NAMES) == ["Medilife Pharmaceuticals"]
    assert s("Rajes", NAMES) == ["Rajesh Traders"]


def test_already_matching_name_gets_no_suggestion():
    assert s("Sharma", NAMES) == []                    # Pharma / Medical / Agency are only extra words: matched at save
    assert s("Sharma Medical", NAMES) == []
    assert s("GUPTA PHARMA PVT LTD", NAMES) == []


def test_generic_or_tiny_words_never_suggest():
    assert s("Pharma", NAMES) == [] and s("Medical Agency", NAMES) == [] and s("Sh", NAMES) == [] and s("", NAMES) == []


def test_contradicting_generic_word_or_number_is_skipped():
    assert s("Sharma Pharma", ["Sharma Medical Agency"]) == []
    assert s("Sharma 3", NAMES) == []


def test_unrelated_name_gets_nothing_and_limit_works():
    assert s("Zenith", NAMES) == []
    many = [f"Sharma Store{i} Agency" for i in range(6)]
    assert len(s("Shar", many, limit=3)) == 3
