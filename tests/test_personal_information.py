import pytest

from agent.personal_information import mask_personal_information


# 주민등록번호·카드번호·전화번호·계좌번호를 종류 이름으로 가리는지 확인
@pytest.mark.parametrize(
    ("question", "masked_text", "kind"),
    [
        ("제 번호는 900101-1234567 입니다", "제 번호는 [주민등록번호] 입니다", "주민등록번호"),
        ("카드 1234123412341234 정지", "카드 [카드번호] 정지", "카드번호"),
        ("010-1234-5678로 연락 주세요", "[전화번호]로 연락 주세요", "전화번호"),
        ("계좌 110-234-567890 이자", "계좌 [계좌번호] 이자", "계좌번호"),
    ],
)
def test_mask_personal_information(question, masked_text, kind):
    masked_question = mask_personal_information(question)

    assert masked_question.text == masked_text
    assert masked_question.detected_kinds == [kind]


# 날짜와 금액은 개인정보가 아니므로 그대로 두는지 확인
def test_mask_keeps_dates_and_amounts():
    question = "2026-01-15에 입금한 100,000,000원의 2026.07.15 만기 이자는?"

    assert mask_personal_information(question).text == question
