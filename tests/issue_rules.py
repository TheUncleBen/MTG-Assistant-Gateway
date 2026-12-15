"""Every kind of problem the owner has reported, as a permanent rule with the checks that hold it.

A reported problem is fixed as a CLASS, not as the one place it was seen: the fix goes everywhere the
same kind of problem can appear, and a check is added that fails if it ever comes back anywhere
(written first, failing on the code before the fix). This list is the memory of that: one rule per
kind of problem, in plain words, with the checks that hold it. tests/test_issue_rules.py fails if a
check named here no longer exists, so a rule cannot quietly lose its check.

A rule a script cannot judge (a word that reads wrong, a feature in a place that does not make
sense) says so in ``human``: those are what a person still looks at, and nothing else is.

To add a rule: a new ``Rule`` with the next id, the problem in the owner's words, and the checks
(``tests/file.py::test_name``, or ``tool:`` for a step of the review loop that is not a pytest).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Rule:
    id: str
    problem: str
    checks: tuple[str, ...] = ()
    human: str = ""  # what of it only a person can judge
    covers: tuple[str, ...] = field(default=())  # where it applies: every page, every screen, ...


RULES: list[Rule] = [
    Rule(
        "IR-01",
        "A page scrolls sideways, or a control is cut off at the edge, on some screen",
        (
            "tests/test_overflow_sweep_browser.py::test_no_page_scrolls_sideways_or_clips_a_control",
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
        ),
        covers=("every page", "phone, Fold, tablet, laptop, desktop", "hostile long names"),
    ),
    Rule(
        "IR-02",
        "Words broken in the middle, or headings hyphenated",
        (
            "tests/test_text_scales.py::test_no_stylesheet_hyphenates",
            "tests/test_text_scales.py::test_no_stylesheet_breaks_every_word",
            "tests/test_text_zoom_browser.py::test_names_and_headings_keep_whole_words_at_200_percent_on_narrow_phones",
        ),
        covers=("every stylesheet", "names and headings at 200% text"),
    ),
    Rule(
        "IR-03",
        "A button, link or menu item that does nothing when pressed",
        ("tests/test_ui_clicks_browser.py::test_no_control_is_dead_or_broken",),
        human="whether what it does is what its words promise",
        covers=("every control on every page and in every menu and box it opens",),
    ),
    Rule(
        "IR-04",
        "A task does the wrong thing: a card added twice, saved to the wrong place, or shown but not saved",
        (
            "tests/test_tasks_browser.py::test_add_a_card_to_a_category",
            "tests/test_tasks_browser.py::test_change_copies_then_remove_a_card",
            "tests/test_tasks_browser.py::test_move_a_card_to_another_category",
            "tests/test_tasks_browser.py::test_read_and_clear_notifications",
            "tests/test_tasks_browser.py::test_change_a_wants_copies_and_note",
        ),
        covers=("phone, Fold, laptop", "the store, the page after a reload, and a second page"),
    ),
    Rule(
        "IR-05",
        "Pages that look like different apps: a part (title, heading, button, chip, panel, box, menu) "
        "drawn its own way on one page",
        (
            "tests/test_ui_cohesion_browser.py::test_every_page_draws_each_role_in_the_standards_looks",
            "tests/test_ui_layers_browser.py::test_every_box_and_menu_has_the_one_look",
            "tests/test_shared_parts.py::test_no_file_draws_more_of_its_own_parts_than_before",
        ),
        human="taste: whether the one look is the right look",
        covers=("every page", "every box and menu a page opens", "every page's stylesheet and script"),
    ),
    Rule(
        "IR-06",
        "A change made in one place and left behind in the others (the website changed, the app, the "
        "cards, the tools or the docs not)",
        (
            "tests/test_impact_map.py::test_a_place_the_map_lists_and_the_change_left_is_a_miss",
            "tool:impact_map check",
        ),
        human="the impact map itself: that every place the request reaches is on it",
        covers=("web, Android, Claude and ChatGPT cards, assistant tools, plugin and skill, docs",),
    ),
    Rule(
        "IR-07",
        "A change reaches a page it should not have, or does more than was asked",
        (
            "tests/test_impact_map.py::test_a_file_the_map_does_not_list_is_scope_creep",
            "tool:shot_diff run",
        ),
        human="reviewing the pictures of the pages that were expected to change",
        covers=("every page on phone, Fold and laptop",),
    ),
    Rule(
        "IR-08",
        "Text too faint to read, in light or dark",
        (
            "tests/test_text_contrast.py::test_site_text_tokens_pass_in_light_and_dark",
            "tests/test_text_contrast.py::test_words_on_pictures_and_picture_stand_ins_pass",
        ),
        covers=("every colour token, light and dark",),
    ),
    Rule(
        "IR-09",
        "Pages fall apart with large text (200%)",
        ("tests/test_text_zoom_browser.py::test_main_pages_hold_together_at_200_percent_text",),
        covers=("the main pages at 200% text",),
    ),
    Rule(
        "IR-10",
        "A filter sheet's foot covers its last control",
        ("tests/test_ui_matrix_browser.py::test_a_filter_sheets_foot_never_covers_its_last_control",),
        covers=("every filter sheet",),
    ),
    Rule(
        "IR-11",
        "A feature in a place that does not make sense (Card models under More instead of Account)",
        ("tests/test_shell_polish.py::test_card_models_are_a_row_on_the_account_page_not_in_more",),
        human="where a new feature belongs: put to the owner when no existing pattern decides it",
        covers=("the one placement the owner set",),
    ),
    Rule(
        "IR-12",
        "A control that is there but has no purpose (the Sign-in line on This app)",
        ("tests/test_ui_clicks_browser.py::test_no_control_is_dead_or_broken",),
        human="whether a control that does something is worth having",
        covers=("controls that do nothing; a purposeless one that does something is a person's call",),
    ),
    Rule(
        "IR-13",
        "A control smaller than a finger (under 44 px) on a touch screen",
        ("tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",),
        covers=("every page on every touch screen",),
    ),
    # -- the 0.7.48 round-2 review's classes (C1-C18), each fixed once in the shared part and rolled
    # out to every page; the matrix kinds are proved by the fixture test, the pages by the screen test
    Rule(
        "IR-14",
        "The Android app's download is offered inside the Android app, or to an iPhone, iPad or computer",
        (
            "tests/test_android_offer.py::test_no_page_offers_the_android_app_to_who_cannot_install_it",
            "tests/test_android_offer.py::test_an_android_browser_is_offered_the_app",
            "tests/test_android_offer.py::test_the_guide_calls_the_app_this_app_inside_it",
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_checks_find_each_kind_of_problem",
        ),
        covers=("every page that offers the app", "inside the app, iOS, Windows, Android browser"),
    ),
    Rule(
        "IR-15",
        "Blue on things that are not links (labels, notices, chips, banners)",
        (
            "tests/test_no_blue.py::test_nothing_but_a_chart_is_painted_blue",
            "tests/test_no_blue.py::test_no_status_label_is_blue",
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
        ),
        covers=("every stylesheet, script and in-chat card", "every page, light and dark"),
    ),
    Rule(
        "IR-16",
        "One thing under several names (Clone / Clone deck, My Decks / My decks, Sort: / Sort by, "
        "Back to … / the destination, two names for one setting)",
        (
            "tests/test_one_name.py::test_retired_names_are_gone_from_every_page",
            "tests/test_one_name.py::test_the_deck_actions_say_the_same_words_on_every_screen",
            # pass 3, R3: a card's condition, "NM" on the phone, "Near Mint (NM)" in the table
            "tests/test_loop_pass3.py::test_a_condition_has_one_name_on_every_line",
        ),
        human="a new name for an existing thing: the every-page eye review",
        covers=("every page's source",),
    ),
    Rule(
        "IR-17",
        "On a wide screen a page's content hugs the left edge, or a grid runs past its column",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_off_centre_sees_a_column_at_the_left_under_a_full_width_heading",
        ),
        covers=("every page at 1280 and 1920 px",),
    ),
    Rule(
        "IR-18",
        "A control stranded alone on its row with empty space beside it",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_checks_find_each_kind_of_problem",
            "tests/test_ui_matrix_browser.py::test_stranded_sees_a_lone_control_pushed_to_the_far_side",
        ),
        covers=(
            "every page",
            "phone, Fold, tablet, laptop, 1920 desktop",
            "100% and 200% text",
            "side panels and dialogs",
        ),
    ),
    Rule(
        "IR-19",
        "A disabled control with no reason beside it",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_checks_find_each_kind_of_problem",
        ),
        covers=(
            "every page",
            "phone, Fold, tablet, laptop, 1920 desktop",
            "100% and 200% text",
            "side panels and dialogs",
        ),
    ),
    Rule(
        "IR-20",
        "A name cut short while there is room for it",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_checks_find_each_kind_of_problem",
        ),
        covers=(
            "every page",
            "phone, Fold, tablet, laptop, 1920 desktop",
            "100% and 200% text",
            "side panels and dialogs",
        ),
    ),
    Rule(
        "IR-21",
        "Technical text (a server address) as a page's main content",
        ("tests/test_round2_pages.py::test_the_connection_tile_shows_no_server_address_as_its_content",),
        human="whether any other value on a page reads as a program's (the eye review)",
        covers=("Home's connection tile; the eye review for the rest",),
    ),
    Rule(
        "IR-22",
        "A page whose title is not its page title (no visible h1, or a switch standing in for it)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_checks_find_each_kind_of_problem",
        ),
        covers=(
            "every page",
            "phone, Fold, tablet, laptop, 1920 desktop",
            "100% and 200% text",
            "side panels and dialogs",
        ),
    ),
    Rule(
        "IR-23",
        "A segmented switch or a row of tabs that wraps onto a second line, or a part's words that wrap",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_checks_find_each_kind_of_problem",
        ),
        covers=(
            "every page",
            "phone, Fold, tablet, laptop, 1920 desktop",
            "100% and 200% text",
            "side panels and dialogs",
        ),
    ),
    Rule(
        "IR-24",
        "An empty group of rows drawn as a heading over nothing",
        ("tests/test_round2_pages.py::test_an_empty_group_of_rows_is_not_drawn_on_any_page",),
        covers=("every inset grouped list",),
    ),
    Rule(
        "IR-25",
        "Icons that stay small beside text at 200%",
        ("tests/test_icons_scale.py::test_every_icon_size_grows_with_the_text",),
        human="the tab bar keeps its icon size (platform convention)",
        covers=("every stylesheet",),
    ),
    Rule(
        "IR-26",
        "A settings row's trailing value wraps under its icon or pushes its chevron off the line",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_checks_find_each_kind_of_problem",
        ),
        covers=(
            "every page",
            "phone, Fold, tablet, laptop, 1920 desktop",
            "100% and 200% text",
            "side panels and dialogs",
        ),
    ),
    Rule(
        "IR-27",
        "The computer's top bar breaks onto two rows at large text",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_checks_find_each_kind_of_problem",
        ),
        covers=("every page on laptop and desktop at 200% text",),
    ),
    Rule(
        "IR-28",
        "One status label role drawn in several looks (outlined beside filled)",
        (
            "tests/test_no_blue.py::test_no_status_label_is_blue",
            "tests/test_ui_cohesion_browser.py::test_every_page_draws_each_role_in_the_standards_looks",
        ),
        human="that a label's colour says the same thing on every page",
        covers=("every status label",),
    ),
    Rule(
        "IR-29",
        "An inline action drawn as bare text or a one-off look instead of the capsule",
        (
            "tests/test_ui_cohesion_browser.py::test_every_page_draws_each_role_in_the_standards_looks",
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
        ),
        human="whether an action reads as one (the eye review)",
        covers=("every page's inline and row actions",),
    ),
    Rule(
        "IR-30",
        "A pick list drawn as uneven wrapping pills instead of list rows",
        (
            "tests/test_ui_cohesion_browser.py::test_every_page_draws_each_role_in_the_standards_looks",
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
        ),
        human="whether a new pick list uses the inset list rows (the eye review)",
        covers=("every pick list of decks, snapshots or pages",),
    ),
    Rule(
        "IR-31",
        "A toolbar that moves its rows or grows when a choice inside it changes (View as)",
        ("tests/test_deck_toolbar_rows_browser.py::test_the_toolbar_keeps_its_rows_when_the_view_changes",),
        human="that the deck toolbar stays still while switching views",
        covers=("the deck page toolbar in every view",),
    ),
    Rule(
        "IR-32",
        "A sort box's chosen order wrapping onto two lines on a 360 px phone",
        (
            "tests/test_collection_page_browser.py::"
            "test_the_first_card_is_on_the_first_phone_screen_and_every_control_still_reaches",
        ),
        human="that a phone's sort box reads on one line",
        covers=("the shared sort piece on every search panel",),
    ),
    Rule(
        "IR-33",
        "The deck's Stacks view (no matrix page) with a hole beside a short stack or a word broken in two",
        ("tests/test_ui_matrix_browser.py::test_the_stacks_view_leaves_no_hole_and_breaks_no_word",),
        human="the Stacks view by eye at 200% text",
        covers=("the deck page's Stacks view",),
    ),
    Rule(
        "IR-34",
        "A control alone on a line with the rest of the line empty, at either side",
        (
            "tests/test_loop_pass1_browser.py::test_the_pass1_class_is_gone_where_it_was_found",
            "tests/test_loop_pass2_browser.py::test_the_pass2_class_is_gone_where_it_was_found",
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
        ),
        human="that a wrapped row of buttons reads as one group (the eye review)",
        covers=("every row of controls, the results bar and open boxes",),
    ),
    Rule(
        "IR-35",
        "A banner or toolbar button worded differently by screen width",
        (
            "tests/test_loop_pass1_browser.py::test_the_deck_banner_says_the_same_words_on_a_phone_and_a_laptop",
            "tests/test_one_name.py::test_retired_names_are_gone_from_every_page",
        ),
        human="that a button's words read the same on the phone and the computer",
        covers=("the deck banner's buttons",),
    ),
    Rule(
        "IR-36",
        "A list's sort box outside the shared sort piece",
        ("tests/test_loop_pass1_browser.py::test_every_lists_sort_box_is_the_shared_sort_piece",),
        human="that every list sorts with the one sort piece",
        covers=("every list page's sort box",),
    ),
    Rule(
        "IR-37",
        "A toolbar box that changes place when the view changes",
        ("tests/test_deck_toolbar_rows_browser.py::test_the_toolbar_keeps_its_rows_when_the_view_changes",),
        human="that the deck toolbar's boxes stay still while switching views",
        covers=("the deck page toolbar in every view",),
    ),
    Rule(
        "IR-38",
        "A row's chevron drawn in a button box",
        (
            "tests/test_loop_pass1_browser.py::test_the_pass1_class_is_gone_where_it_was_found",
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
        ),
        human="that a row's open chevron looks the same in every list",
        covers=("every list row's main action",),
    ),
    Rule(
        "IR-39",
        "A name or value cut while its row has room, or a field squeezed instead of wrapped",
        (
            "tests/test_loop_pass1_browser.py::test_the_pass1_class_is_gone_where_it_was_found",
            "tests/test_loop_pass2_browser.py::test_the_chatgpt_description_box_shows_its_whole_value",
            "tests/test_loop_pass2_browser.py::test_a_switch_row_gives_its_words_the_room_and_ends_with_the_switch",
            "tests/test_loop_pass2_browser.py::test_the_odds_tables_columns_stay_in_view",
            "tests/test_loop_pass2_browser.py::test_the_pass2_class_is_gone_where_it_was_found",
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
        ),
        human="whether a cut name has room to show (the eye review)",
        covers=("folder tiles, copy boxes and the selects of every box",),
    ),
    Rule(
        "IR-40",
        "A button that drops its words, or an icon that touches its words, at 200% text",
        (
            "tests/test_loop_pass1_browser.py::test_the_scanners_buttons_keep_their_words_at_large_text",
            "tests/test_icons_scale.py::test_every_icon_size_grows_with_the_text",
            "tests/test_loop_pass1_browser.py::test_the_pass1_class_is_gone_where_it_was_found",
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
        ),
        human="the rail and the scanner by eye at 200% text",
        covers=("every button with an icon, the rail and the scanner's controls",),
    ),
    Rule(
        "IR-41",
        # loop pass 2, Q5: one third of what it is pinned in (was 60%), at every text size
        "A pinned part taller than one third of the panel or window it is pinned in",
        (
            "tests/test_loop_pass1_browser.py::test_the_proposal_panels_answer_box_covers_nothing_at_large_text",
            "tests/test_loop_pass1_browser.py::test_the_pass1_class_is_gone_where_it_was_found",
            "tests/test_loop_pass2_browser.py::test_the_answer_buttons_leave_the_change_list_in_view_at_125_percent",
            "tests/test_loop_pass2_browser.py::test_the_answer_buttons_stay_pinned_at_100_percent",
            "tests/test_loop_pass2_browser.py::test_the_pass2_class_is_gone_where_it_was_found",
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
        ),
        human="the proposal side panel at 125%, 150% and 175% text",
        covers=("every sticky box inside a scrolling panel and the phone's pinned answer bar",),
    ),
    Rule(
        "IR-42",
        "A button's words on two lines, uneven lines of buttons, or a tile row ending in one stretched tile",
        (
            "tests/test_loop_pass1_browser.py::test_the_pass1_class_is_gone_where_it_was_found",
            "tests/test_loop_pass2_browser.py::test_the_reports_buttons_are_even_lines_of_whole_words",
            "tests/test_loop_pass2_browser.py::test_the_pass2_class_is_gone_where_it_was_found",
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
        ),
        human="tile rows and button rows at 200% text",
        covers=("every button row and every tile row",),
    ),
    Rule(
        "IR-43",
        "Text covered by a badge, or the same label twice in a row, at 200% text",
        (
            "tests/test_loop_pass1_browser.py::test_the_text_views_rows_stay_one_line_at_large_text",
            "tests/test_loop_pass1_browser.py::test_the_pass1_class_is_gone_where_it_was_found",
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
        ),
        human="the Stacks and Text views by eye at 200% text",
        covers=("badges over names and table rows' labels",),
    ),
    Rule(
        "IR-44",
        "A menu item without an icon among items that have one; a bare dash as a value",
        (
            "tests/test_loop_pass1_browser.py::test_every_card_menu_item_has_its_icon",
            "tests/test_loop_pass1_browser.py::test_the_pass1_class_is_gone_where_it_was_found",
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
        ),
        human="that an empty value says so in words",
        covers=("the card menu and every value on every page",),
    ),
    Rule(
        "IR-45",
        "A settings row stacked though its value fits the line",
        (
            "tests/test_loop_pass1_browser.py::test_the_steps_for_drop_down_keeps_its_chevron_at_the_end",
            "tests/test_loop_pass1_browser.py::test_the_pass1_class_is_gone_where_it_was_found",
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
        ),
        human="settings rows on a 360 px phone",
        covers=("every settings row and the Steps for drop-down",),
    ),
    Rule(
        "IR-46",
        "A page's purpose line over two lines on a phone at 100% text",
        (
            "tests/test_loop_pass1_browser.py::test_the_pass1_class_is_gone_where_it_was_found",
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
        ),
        human="that a purpose line reads in two lines on a phone",
        covers=("every page's purpose line",),
    ),
    Rule(
        "IR-47",
        "A toolbar grid line with empty columns beside its fields",
        (
            "tests/test_loop_pass2_browser.py::test_the_deck_toolbar_is_one_row_with_the_selects_in_place_in_every_view",
            "tests/test_loop_pass2_browser.py::test_the_pass2_class_is_gone_where_it_was_found",
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_checks_find_each_kind_of_problem",
        ),
        human="the deck toolbar on a laptop and a desktop in each view",
        covers=("every grid of fields (toolbars, filter rows)",),
    ),
    Rule(
        "IR-48",
        "A table column folded away with nothing in its row standing in for it",
        (
            "tests/test_loop_pass2_browser.py::test_the_pass2_class_is_gone_where_it_was_found",
            "tests/test_round2_pages.py::test_no_page_hides_a_tables_stand_in_lines",
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_checks_find_each_kind_of_problem",
        ),
        human="the Admin tables between 600 px and their own fold",
        covers=("every .ui-table row's sm-hide and md-hide cells",),
    ),
    Rule(
        "IR-49",
        "Rows of one list drawn two ways (icons, labels, chevrons, trailing or stacked values)",
        (
            "tests/test_loop_pass2_browser.py::test_every_count_in_the_binder_trails_its_label_at_large_text",
            "tests/test_loop_pass2_browser.py::test_the_pass2_class_is_gone_where_it_was_found",
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_checks_find_each_kind_of_problem",
        ),
        human="Account, Binder and Lists at 200% text",
        covers=("every settings group (.ygrp .rows)",),
    ),
    Rule(
        "IR-50",
        "A browser check measures a page before it has finished loading (Playwright's network idle "
        'returned with the document still loading, or on the Archidekt "being read" frame)',
        (
            "tests/test_page_ready_rule.py::test_every_page_load_in_the_tests_waits_for_the_finished_page",
            "tests/test_page_ready_rule.py::test_the_rule_sees_each_kind_of_wait",
            "tests/test_page_ready_browser.py::test_open_page_returns_on_the_styled_page_when_the_browser_is_slow",
            "tests/test_page_ready_browser.py::test_open_page_waits_out_the_being_read_frame",
        ),
        covers=("every browser test and the UI tools (matrix, clicks, shot diff, census, layers)",),
    ),
    Rule(
        "IR-51",
        "A timing budget that cannot allow for a busy runner (a fixed ms, or a share of a "
        "calibration that does not grow with the load)",
        (
            "tests/test_loop_pass3.py::test_the_row_relayout_budget_allows_for_a_busy_runner",
            "tests/test_responsiveness_browser.py::test_a_change_in_one_deck_row_relays_out_its_stack_alone",
        ),
        covers=("every timing budget in tests/test_responsiveness_browser.py",),
    ),
]
