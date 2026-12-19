import pytest

from tests import assert_result_within_score_range
from presidio_analyzer.predefined_recognizers import SgFinRecognizer


@pytest.fixture(scope="module")
def recognizer():
    return SgFinRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["SG_NRIC_FIN"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions, expected_score_ranges",
    [
        # fmt: off
        ## Medium match
        # Valid check letters score 1.0
        # Test with valid NRIC/FIN starting with S
        ("S2740116C", 1, [(0, 9)], [(1.0, 1.0)]),
        # Test with valid NRIC/FIN starting with T
        ("T1234567J", 1, [(0, 9)], [(1.0, 1.0)]),
        # Test with valid NRIC/FIN starting with F
        ("F2346401L", 1, [(0, 9)], [(1.0, 1.0)]),
        # Test with valid NRIC/FIN starting with G
        ("G1122144R", 1, [(0, 9)], [(1.0, 1.0)]),
        # Test that the check letter is case-insensitive
        ("s2740116c", 1, [(0, 9)], [(1.0, 1.0)]),
        # Published S0000001I to S0000007H (Wikipedia, National Registration
        # Identity Card), which cover several check-letter table positions
        ("S0000001I", 1, [(0, 9)], [(1.0, 1.0)]),
        ("S0000002G", 1, [(0, 9)], [(1.0, 1.0)]),
        ("S0000003E", 1, [(0, 9)], [(1.0, 1.0)]),
        ("S0000004C", 1, [(0, 9)], [(1.0, 1.0)]),
        ("S0000005A", 1, [(0, 9)], [(1.0, 1.0)]),
        ("S0000006Z", 1, [(0, 9)], [(1.0, 1.0)]),
        ("S0000007H", 1, [(0, 9)], [(1.0, 1.0)]),
        # Test with multiple valid NRIC/FINs
        ("S9108268C T7572225C", 2, [(0, 9), (10, 19)], [(1.0, 1.0)] * 2),
        # Test with valid NRIC/FIN in a sentence
        ("NRIC S2740116C was processed", 1, [(5, 14)], [(1.0, 1.0)]),

        # M prefix has no published check letter: score is unchanged
        ("M4332674T", 1, [(0, 9)], [(0.5, 0.5)]),

        # ## Weak match
        # Test with invalid NRIC/FIN starting with A
        ("A1234567Z", 1, [(0, 9)], [(0, 0.3)]),
        # # Test with invalid NRIC/FIN starting with B
        ("B1234567Z", 1, [(0, 9)], [(0, 0.3)]),
        
        ## Wrong check letter: not returned
        ("S0000001A", 0, [], []),
        ("S2740116D", 0, [], []),
        ("T1234567Z", 0, [], []),
        ("F2346401A", 0, [], []),
        ("G1122144L", 0, [], []),

        ## No match
        # Test with invalid length
        ("PA12348L", 0, [], []),
        # Test with empty string
        ("", 0, [], []),
        # fmt: on
    ],
)
def test_when_sgfins_in_text_then_all_sg_fins_found(
    text,
    expected_len,
    expected_positions,
    expected_score_ranges,
    recognizer,
    entities,
    max_score,
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len

    for result, (start_pos, end_pos), (start_score, end_score) in zip(
        results, expected_positions, expected_score_ranges
    ):
        import logging
        logging.info(f"result: {result}")
        # Adjust end_score if it's marked with a placeholder value that indicates it should be considered as max_score
        if end_score == "max":
            end_score = max_score

        # Assuming assert_result_within_score_range checks the position and verifies the score is within the specified range
        assert_result_within_score_range(
            result, entities[0], start_pos, end_pos, start_score, end_score
        )

