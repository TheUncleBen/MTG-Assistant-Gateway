from __future__ import annotations

from mtg_gateway.merge import merge, put_back


def test_a_field_changed_elsewhere_is_kept() -> None:
    got = put_back({"name": "A", "power": "2"}, {"name": "B", "power": "2"}, {"name": "B", "power": "7"})
    assert got.values == {"name": "A", "power": "7"}
    assert got.changed == ["name"] and got.clashes == []


def test_the_same_field_changed_elsewhere_is_named_and_left() -> None:
    got = put_back({"name": "A"}, {"name": "B"}, {"name": "C"})
    assert got.values == {"name": "C"} and got.clashes == ["name"] and got.changed == []


def test_an_old_page_only_saves_what_was_changed_on_it() -> None:
    known = {"below": None, "drop": 10}
    got = merge(known, {"below": None, "drop": 15}, {"below": 2.5, "drop": 10})
    assert got.values == {"below": 2.5, "drop": 15} and got.clashes == []


def test_what_is_stored_already_is_no_clash() -> None:
    got = merge({"name": "A"}, {"name": "B"}, {"name": "B"})
    assert got.values == {"name": "B"} and got.clashes == [] and got.changed == []


def test_counts_move_by_the_difference_and_never_below_none() -> None:
    assert put_back({"qty": 1}, {"qty": 2}, {"qty": 5}, counts=("qty",)).values == {"qty": 4}
    assert put_back({"qty": 1}, {"qty": 4}, {"qty": 2}, counts=("qty",)).values == {"qty": 0}
    assert put_back({"qty": 1}, {"qty": 2}, {"qty": 1}, counts=("qty",)).values == {"qty": 0}


def test_undo_and_redo_any_number_of_times_keep_the_other_change() -> None:
    was = {"qty": 1, "tag": None, "note": ""}
    made = {"qty": 2, "tag": "Buy", "note": ""}
    stored = {"qty": 5, "tag": "Buy", "note": "mine"}
    for _ in range(4):
        undone = put_back(was, made, stored, counts=("qty",)).values
        assert undone == {"qty": 4, "tag": None, "note": "mine"}
        stored = put_back(made, was, undone, counts=("qty",)).values
        assert stored == {"qty": 5, "tag": "Buy", "note": "mine"}


def test_a_field_that_was_not_there_goes_away_again() -> None:
    got = put_back({}, {"rule": True}, {"rule": True, "name": "A"})
    assert got.values == {"name": "A"} and got.changed == ["rule"]
