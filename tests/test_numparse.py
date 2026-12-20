from decimal import Decimal

from pramaan.numparse import (detect_unit_statement, find_date, find_numbers, find_rating, fmt_value, indian_group,
                              precision_of, rating_rank, to_canonical)


def nums(text):
    return [t.value for t in find_numbers(text)]


def test_indian_grouping_and_decimals():
    assert nums("Revenue 3,488.72 and 45,71,350 shares") == [Decimal("3488.72"), Decimal("4571350")]


def test_bracket_negative_and_hyphen_range():
    assert nums("Loss (12.50)") == [Decimal("-12.50")]
    assert nums("Price band 412-433") == [Decimal("412"), Decimal("433")]
    assert nums("change -3.4") == [Decimal("-3.4")]


def test_percent_canonical():
    t = find_numbers("RoNW 13.16%")[0]
    assert t.is_pct
    v, unit, unc = to_canonical(t, "pct", None)
    assert v == Decimal("0.1316") and not unc


def test_page_unit_statement_applies_to_inr():
    mult, label = detect_unit_statement("(₹ in million)")
    assert mult == Decimal("1000000")
    t = find_numbers("Revenue 3,488.72")[0]
    v, _, unc = to_canonical(t, "inr", mult)
    assert v == Decimal("3488720000") and not unc


def test_inr_without_unit_is_uncertain():
    t = find_numbers("Revenue 3,488.72")[0]
    _, _, unc = to_canonical(t, "inr", None)
    assert unc


def test_inline_unit_word_wins():
    t = find_numbers("Fresh issue of ₹4,000.00 million")[0]
    v, _, _ = to_canonical(t, "inr", Decimal("10000000"))
    assert v == Decimal("4000000000")


def test_precision_is_half_last_digit():
    t = find_numbers("3,488.72")[0]
    assert precision_of(t, "inr", Decimal("1000000")) == Decimal("5000")


def test_dates_and_ratings():
    assert str(find_date("Bid opens on October 15, 2026")[0]) == "2026-10-15"
    assert str(find_date("as on 30.09.2026")[0]) == "2026-09-30"
    g, outlook, _ = find_rating("rated DR A- (Stable) by the agency")
    assert (g, outlook) == ("A-", "Stable")
    assert rating_rank("A-") < rating_rank("BBB-")  # rank 0 = best


def test_formatting():
    assert indian_group(Decimal("4571350")) == "45,71,350"
    assert fmt_value(Decimal("40000000000"), "inr") == "₹ 4,000.00 crore"
    assert fmt_value(Decimal("0.1316"), "pct") == "13.16%"
