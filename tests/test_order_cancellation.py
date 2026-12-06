from copy import deepcopy
from datetime import datetime, timedelta

import pytest

import main
from orders import (
    build_order_report,
    cancel_order,
    change_order_status,
    validate_order_cancellation,
)


def make_order(
    order_id="ORD-0100",
    status="NEW",
    payment_method="CARD",
    created_at="2026-12-06T12:00:00",
):
    return {
        "id": order_id,
        "customer_id": "CUS-001",
        "created_at": created_at,
        "status": status,
        "payment_method": payment_method,
        "delivery_method": "COURIER",
        "items": [
            {"product_id": "PRD-001", "quantity": 1, "unit_price": 329.90},
        ],
        "total": 329.90,
    }


def test_cancels_new_order_without_time_limit_and_preserves_history():
    created = datetime(2026, 12, 1, 10, 0, 0)
    now = created + timedelta(days=5)
    order = make_order(status="NEW", payment_method="CARD", created_at=created.isoformat())
    snapshot = deepcopy(order)

    result = cancel_order(order, current_time=now)

    assert result["status"] == "CANCELLED"
    assert result["previous_status"] == "NEW"
    assert result["manual_refund_required"] is True
    assert order["status"] == "CANCELLED"
    for field in (
        "id",
        "customer_id",
        "created_at",
        "payment_method",
        "delivery_method",
        "items",
        "total",
    ):
        assert order[field] == snapshot[field]


@pytest.mark.parametrize(
    "status,minutes,seconds",
    [
        ("PAID", 30, 0),
        ("PROCESSING", 15, 0),
    ],
)
def test_allows_cancellation_at_exact_time_boundary(status, minutes, seconds):
    created = datetime(2026, 12, 6, 12, 0, 0)
    now = created + timedelta(minutes=minutes, seconds=seconds)
    order = make_order(status=status, created_at=created.isoformat())

    result = cancel_order(order, current_time=now)

    assert result["status"] == "CANCELLED"
    assert order["status"] == "CANCELLED"


@pytest.mark.parametrize(
    "status,minutes,seconds",
    [
        ("PAID", 30, 1),
        ("PROCESSING", 15, 1),
    ],
)
def test_rejects_cancellation_one_second_after_limit(status, minutes, seconds):
    created = datetime(2026, 12, 6, 12, 0, 0)
    now = created + timedelta(minutes=minutes, seconds=seconds)
    order = make_order(status=status, created_at=created.isoformat())

    with pytest.raises(ValueError, match="Przekroczono dopuszczalny czas"):
        cancel_order(order, current_time=now)

    assert order["status"] == status


@pytest.mark.parametrize("status", ["SHIPPED", "DELIVERED"])
def test_rejects_shipped_and_delivered_orders(status):
    order = make_order(status=status)

    with pytest.raises(ValueError, match=status):
        cancel_order(order, current_time=datetime(2026, 12, 6, 12, 1, 0))

    assert order["status"] == status


def test_rejects_already_cancelled_order():
    order = make_order(status="CANCELLED")

    with pytest.raises(ValueError, match="już anulowane"):
        cancel_order(order, current_time=datetime(2026, 12, 6, 12, 1, 0))

    assert order["status"] == "CANCELLED"


def test_rejects_none_order():
    with pytest.raises(ValueError, match="Nie znaleziono"):
        validate_order_cancellation(None)


def test_rejects_invalid_or_future_created_at():
    now = datetime(2026, 12, 6, 12, 0, 0)
    bad_order = make_order(status="PAID", created_at="not-a-date")
    future_order = make_order(
        status="PROCESSING",
        created_at=(now + timedelta(minutes=1)).isoformat(),
    )

    with pytest.raises(ValueError):
        cancel_order(bad_order, current_time=now)
    with pytest.raises(ValueError):
        cancel_order(future_order, current_time=now)

    assert bad_order["status"] == "PAID"
    assert future_order["status"] == "PROCESSING"


@pytest.mark.parametrize(
    "payment_method,expected_refund",
    [
        ("CARD", True),
        ("TRANSFER", True),
        ("CASH_ON_DELIVERY", False),
    ],
)
def test_payment_method_controls_manual_refund_flag(payment_method, expected_refund):
    created = datetime(2026, 12, 6, 12, 0, 0)
    order = make_order(
        status="PAID",
        payment_method=payment_method,
        created_at=created.isoformat(),
    )

    result = cancel_order(order, current_time=created + timedelta(minutes=5))

    assert result["manual_refund_required"] is expected_refund


def test_cli_cancels_after_confirmation_and_shows_refund_notice(monkeypatch, capsys):
    order = make_order(order_id="ORD-0101", status="NEW", payment_method="TRANSFER")
    orders = [order]
    saved = []
    inputs = iter(["ORD-0101", "t"])

    monkeypatch.setattr(main, "load_orders", lambda: orders)
    monkeypatch.setattr(main, "save_orders", lambda data: saved.append(deepcopy(data)))
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))

    main.handle_order_cancellation()
    output = capsys.readouterr().out

    assert order["status"] == "CANCELLED"
    assert len(saved) == 1
    assert "ręczny zwrot środków" in output


def test_cli_cash_on_delivery_has_no_refund_notice(monkeypatch, capsys):
    order = make_order(
        order_id="ORD-0102",
        status="NEW",
        payment_method="CASH_ON_DELIVERY",
    )
    orders = [order]
    saved = []
    inputs = iter(["ORD-0102", "tak"])

    monkeypatch.setattr(main, "load_orders", lambda: orders)
    monkeypatch.setattr(main, "save_orders", lambda data: saved.append(deepcopy(data)))
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))

    main.handle_order_cancellation()
    output = capsys.readouterr().out

    assert order["status"] == "CANCELLED"
    assert len(saved) == 1
    assert "zwrot środków" not in output


def test_cli_aborts_when_confirmation_declined(monkeypatch, capsys):
    order = make_order(order_id="ORD-0103", status="NEW", payment_method="CARD")
    orders = [order]
    saved = []
    inputs = iter(["ORD-0103", "n"])

    monkeypatch.setattr(main, "load_orders", lambda: orders)
    monkeypatch.setattr(main, "save_orders", lambda data: saved.append(data))
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))

    main.handle_order_cancellation()
    output = capsys.readouterr().out

    assert order["status"] == "NEW"
    assert saved == []
    assert "przerwane" in output


def test_cli_handles_unknown_order_and_invalid_id(monkeypatch, capsys):
    saved = []
    monkeypatch.setattr(main, "load_orders", lambda: [])
    monkeypatch.setattr(main, "save_orders", lambda data: saved.append(data))

    inputs = iter(["BAD", "ORD-9999"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))

    main.handle_order_cancellation()
    out_invalid = capsys.readouterr().out
    main.handle_order_cancellation()
    out_missing = capsys.readouterr().out

    assert "ORD-0001" in out_invalid
    assert "Nie znaleziono zamówienia o ID ORD-9999" in out_missing
    assert saved == []


def test_regression_existing_status_change_and_report():
    delivered = make_order(order_id="ORD-0201", status="DELIVERED")
    cancelled = make_order(order_id="ORD-0202", status="CANCELLED")

    change_order_status(delivered, "NEW")
    assert delivered["status"] == "NEW"

    with pytest.raises(ValueError):
        change_order_status(cancelled, "NEW")

    report = build_order_report([delivered, cancelled])
    assert report["order_count"] == 2
    assert report["status_counts"]["CANCELLED"] == 1
    assert report["status_values"]["CANCELLED"] == 329.90
