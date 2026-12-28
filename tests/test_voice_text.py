import pytest

from app.voice import fix_employee_ids, speakable


@pytest.mark.parametrize("heard", ["E-102", "e 102", "E 1 0 2", "E one oh two", "E. one zero two", "E102"])
def test_spoken_ids(heard):
    assert fix_employee_ids(f"How many days does {heard} have left?") == "How many days does E102 have left?"


def test_other_text_is_untouched():
    text = "Employee one has two laptops. Take one or two days."
    assert fix_employee_ids(text) == text


def test_speakable():
    assert speakable("E102 gets INR 15,000 [1].") == "E 1 0 2 gets 15000 rupees."
