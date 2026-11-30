import pytest

from tests import assert_result
from presidio_analyzer.predefined_recognizers import EmailRecognizer


@pytest.fixture(scope="module")
def recognizer():
    return EmailRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["EMAIL_ADDRESS"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        # fmt: off
        # valid email addresses
        ("info@presidio.site", 1, ((0, 18),),),
        ("my email address is info@presidio.site", 1, ((20, 38),),),
        ("try one of these emails: info@presidio.site or anotherinfo@presidio.site",
            2,
         ((25, 43), (47, 72),),),
        # valid internationalized (IDN / RFC 3490 punycode) email addresses
        ("user@xn--80ak6aa92e.com", 1, ((0, 23),),),
        ("a@xn--d1acufc.xn--p1ai", 1, ((0, 22),),),
        ("my email is user@xn--80ak6aa92e.com today", 1, ((12, 35),),),
        # invalid email address
        ("my email is info@presidio.", 0, ()),
        # non-email text is still not matched
        ("this is not an email: hello-world here", 0, ()),
        # fmt: on
    ],
)
def test_when_all_email_addresses_then_succeed(
    text, expected_len, expected_positions, recognizer, entities, max_score
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos) in zip(results, expected_positions):
        assert_result(res, entities[0], st_pos, fn_pos, max_score)


@pytest.mark.parametrize(
    "text, expected_positions",
    [
        # fmt: off
        # email followed directly by Korean, Japanese or Chinese text
        ("메일 kim999@mail.net입니다", ((3, 18),)),
        ("メール kim@example.comです", ((4, 19),)),
        ("邮箱 kim@example.com请联系", ((3, 18),)),
        ("연락처 user.name@sub.example.co.kr로 보내주세요", ((4, 31),)),
        # raw IDN domain labels are still matched whole
        ("메일 user@도메인.한국 입니다", ((3, 14),)),
        # fmt: on
    ],
)
def test_when_email_is_followed_by_cjk_text_then_succeed(
    text, expected_positions, recognizer, entities, max_score
):
    results = recognizer.analyze(text, entities)
    assert len(results) == len(expected_positions)
    for res, (st_pos, fn_pos) in zip(results, expected_positions):
        assert_result(res, entities[0], st_pos, fn_pos, max_score)


@pytest.mark.parametrize(
    "text, expected_positions",
    [
        # fmt: off
        # "/" is allowed in the local part (RFC 5322 atext)
        ("a/b@example.com", ((0, 15),)),
        ("mail x/y.z@example.org now", ((5, 22),)),
        # fmt: on
    ],
)
def test_when_local_part_has_a_slash_then_succeed(
    text, expected_positions, recognizer, entities, max_score
):
    results = recognizer.analyze(text, entities)
    assert len(results) == len(expected_positions)
    for res, (st_pos, fn_pos) in zip(results, expected_positions):
        assert_result(res, entities[0], st_pos, fn_pos, max_score)
