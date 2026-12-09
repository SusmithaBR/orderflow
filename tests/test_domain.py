"""Unit tests for pure business rules (boundary values and state machine coverage)."""
from decimal import Decimal

import pytest

from app import domain


@pytest.mark.parametrize("cur,new", [("CREATED", "PAID"), ("CREATED", "CANCELLED"), ("PAID", "SHIPPED"),
                                     ("PAID", "CANCELLED"), ("SHIPPED", "DELIVERED")])
def test_valid_transitions(cur, new):
    domain.check_transition(cur, new)


@pytest.mark.parametrize("cur,new", [("CREATED", "SHIPPED"), ("SHIPPED", "CANCELLED"), ("DELIVERED", "PAID"),
                                     ("CANCELLED", "PAID"), ("PAID", "CREATED"), ("BOGUS", "PAID")])
def test_invalid_transitions(cur, new):
    with pytest.raises(domain.InvalidTransition):
        domain.check_transition(cur, new)


def test_total_adds_gst():
    assert domain.order_total([(Decimal("100.00"), 2)]) == Decimal("236.00")


def test_discount_boundary_exactly_threshold_gets_no_discount():
    assert domain.order_total([(Decimal("10000.00"), 1)]) == Decimal("11800.00")


def test_discount_just_above_threshold():
    # 10000.01 * 0.95 * 1.18 = 11210.011...
    assert domain.order_total([(Decimal("10000.01"), 1)]) == Decimal("11210.01")


def test_rounding_half_up():
    assert domain.order_total([(Decimal("0.01"), 1)]) == Decimal("0.01")  # 0.0118 -> 0.01
    assert domain.order_total([(Decimal("0.03"), 1)]) == Decimal("0.04")  # 0.0354 -> 0.04
