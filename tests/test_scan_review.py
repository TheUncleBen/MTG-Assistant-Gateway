from __future__ import annotations

from mtg_gateway.scan.service import ScanService, as_changes


def _item(name: str, *, status: str = "exact", foil: bool | None = None, qty: int = 1, **card) -> dict:
    return {
        "card": {"name": name, **card} if status != "not_found" else None,
        "status": status,
        "quantity": qty,
        "foil": foil,
        "input": {"name": name},
    }


def test_a_foil_asked_for_on_a_name_match_stays_foil() -> None:
    delver = "Delver of Secrets // Insectile Aberration"
    out = as_changes([_item(delver, foil=True)])
    assert out == [{"action": "add", "card_name": delver, "foil": True, "quantity": 1}]
    out = as_changes([_item("Sol Ring", foil=True), _item("Sol Ring", qty=2)])
    assert out == [
        {"action": "add", "card_name": "Sol Ring", "foil": True, "quantity": 1},
        {"action": "add", "card_name": "Sol Ring", "quantity": 2},
    ]
    pinned = _item("Sol Ring", status="printing", foil=False, set="cmr", collector_number="472")
    assert as_changes([pinned]) == [
        {
            "action": "add",
            "card_name": "Sol Ring",
            "set_code": "cmr",
            "collector_number": "472",
            "foil": False,
            "quantity": 1,
        }
    ]


def test_a_saved_session_lists_only_cards_it_found() -> None:
    row = {
        "id": "scan_x",
        "name": "TEST",
        "status": "open",
        "source": "text",
        "created_at": 1,
        "updated_at": 1,
        "items": [
            _item("Sol Ring", set="cmr", collector_number="472"),
            _item("Xyzzy Plugh", status="not_found"),
        ],
    }
    out = ScanService.describe_session(row)
    assert "Xyzzy Plugh" not in out["decklist_text"], out["decklist_text"]
    assert "Sol Ring" in out["decklist_text"]
    assert out["unresolved"] == 1


def test_the_printings_note_is_true_without_a_card() -> None:
    from mtg_gateway.scan.tools import PRINTINGS_NOTE

    assert PRINTINGS_NOTE.startswith("In an app that shows cards,")


def test_every_printing_in_the_list_is_added_as_that_printing() -> None:
    def ring(set_code: str, number: str, **kw) -> dict:
        return _item("Sol Ring", set=set_code, collector_number=number, **{"status": "printing", **kw})

    def add(quantity: int, **kw) -> dict:
        return {"action": "add", "card_name": "Sol Ring", **kw, "quantity": quantity}

    cmr, c21 = {"set_code": "cmr", "collector_number": "472"}, {"set_code": "c21", "collector_number": "263"}
    assert as_changes([ring("cmr", "472"), ring("c21", "263"), ring("cmr", "472", qty=2)]) == [
        add(3, **cmr),
        add(1, **c21),
    ]
    assert as_changes([ring("c21", "263"), ring("cmr", "472", status="exact")]) == [add(1, **c21), add(1)]
    assert as_changes([ring("cmr", "472", foil=True), ring("cmr", "472", foil=False, qty=100)]) == [
        add(1, **cmr, foil=True),
        add(99, **cmr, foil=False),
        add(1, **cmr, foil=False),
    ]
