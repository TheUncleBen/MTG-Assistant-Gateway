from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Rule:
    id: str
    problem: str
    checks: tuple[str, ...] = ()
    human: str = ""
    covers: tuple[str, ...] = field(default=())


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
    Rule(
        "IR-52",
        "A word, value or identifier is broken mid-word while its row has room for it whole (A1)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_every_card_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_pass4_checks_find_what_they_are_for",
            "tests/test_loop_round_shared.py::test_a_tag_wraps_whole_words_at_every_width",
        ),
        covers=("mid-word, on pages and cards",),
    ),
    Rule(
        "IR-53",
        "Needed text is cut with “…” or dropped where it could show whole (A2)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_pass4_checks_find_what_they_are_for",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
        ),
        covers=("cut-short",),
    ),
    Rule(
        "IR-54",
        "A chart's last bar, axis label or row text is cut at the right edge (A3)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_pass4_checks_find_what_they_are_for",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
            "tests/test_loop_pass4_browser.py::test_chart_labels_keep_eight_pixels_apart",
        ),
        covers=("chart-cut",),
    ),
    Rule(
        "IR-55",
        "A dialog or sheet body at 200% is too small for a field and its label, or a field is cut with no "
        "fade (A4)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_pass4_checks_find_what_they_are_for",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
            "tests/test_loop_pass4_browser.py::test_new_deck_and_package_sheets_hold_no_empty_band",
            "tests/test_loop_pass4_browser.py::test_a_filter_sheet_scrolls_its_last_control_clear_of_its_foot",
        ),
        covers=("sheet-body",),
    ),
    Rule(
        "IR-56",
        "A list row or group head loses its main action (chevron, Open, Review) at 200% (A5)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_pass4_checks_find_what_they_are_for",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
        ),
        covers=("lost-action",),
    ),
    Rule(
        "IR-57",
        "A text column is squeezed to a word or two a line beside empty room (A6)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_pass4_checks_find_what_they_are_for",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
            "tests/test_loop_pass4_browser.py::test_deck_settings_rows_fill_and_keep_one_order",
        ),
        covers=("squeezed-text",),
    ),
    Rule(
        "IR-58",
        "The printings card grid leaves pictures cut or columns uneven (A7)",
        ("tests/test_ui_matrix_browser.py::test_every_card_meets_the_ui_standard",),
        covers=("card printings",),
    ),
    Rule(
        "IR-59",
        "The deck-detail card hides details below a fixed overlay's fold with no cue (A8)",
        ("tests/test_ui_matrix_browser.py::test_every_card_meets_the_ui_standard",),
        covers=("card deck-detail",),
    ),
    Rule(
        "IR-60",
        "The side rail at 200% draws its links as pills or cuts them (A9)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_pass4_checks_find_what_they_are_for",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
        ),
        covers=("rail-pill",),
    ),
    Rule(
        "IR-61",
        "The bottom bar's icons and words stay at 100% at 200% (A10)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_pass4_checks_find_what_they_are_for",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
        ),
        covers=("no-grow",),
    ),
    Rule(
        "IR-62",
        "A desktop at 200% shows “More ▾” in the top bar instead of the rail (A11)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_pass4_checks_find_what_they_are_for",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
        ),
        covers=("topbar-more",),
    ),
    Rule(
        "IR-63",
        "A dialog or menu collides with the top bar or runs past the screen (A12)",
        ("tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",),
        covers=("overlap, overflow",),
    ),
    Rule(
        "IR-64",
        "Icons and small controls stay at their 100% size at 200% (A13)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_pass4_checks_find_what_they_are_for",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
        ),
        covers=("no-grow",),
    ),
    Rule(
        "IR-65",
        "A button, pill or tile's words wrap inside it or lose its padding (A14)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
        ),
        covers=("two-line-btn, tall-chip",),
    ),
    Rule(
        "IR-66",
        "A button keeps a px height at 200% (A15)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_pass4_checks_find_what_they_are_for",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
        ),
        covers=("no-grow",),
    ),
    Rule(
        "IR-67",
        "A button is drawn in a second look (A16)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_loop_round_shared.py::test_a_tag_wraps_whole_words_at_every_width",
        ),
        covers=("one look",),
    ),
    Rule(
        "IR-68",
        "A chip or label is drawn off the standard look (A17)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_loop_pass4_browser.py::test_the_report_keeps_one_set_of_columns_and_one_left_edge",
        ),
        covers=("filled labels and tags",),
    ),
    Rule(
        "IR-69",
        "Filter chips wrap onto several rows (A18)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_pass4_checks_find_what_they_are_for",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
        ),
        covers=("chip-wrap",),
    ),
    Rule(
        "IR-70",
        "A compact switch is stretched, at a second size, or cut (A19)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_pass4_checks_find_what_they_are_for",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
            "tests/test_loop_pass4_browser.py::test_a_chart_choice_is_the_compact_switch_under_its_label",
        ),
        covers=("seg-width",),
    ),
    Rule(
        "IR-71",
        "A control is left alone on its row, at neither edge nor centred (A20)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_pass4_checks_find_what_they_are_for",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
            "tests/test_loop_pass4_browser.py::test_goldfish_buttons_share_a_line_and_cards_fill_their_cells",
        ),
        covers=("stranded, off-centre-group",),
    ),
    Rule(
        "IR-72",
        "A Copy button kept beside its box squeezes the box (A21)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
        ),
        covers=("copy-cut, squeezed",),
    ),
    Rule(
        "IR-73",
        "A page head is off the Type standard (A22)",
        ("tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",),
        covers=("no-h1, h1-look",),
    ),
    Rule(
        "IR-74",
        "A list heading's count or capsule sits on a line of its own (A23)",
        ("tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",),
        covers=("stranded",),
    ),
    Rule(
        "IR-75",
        "A row's trailing control wraps alone onto a line (A24)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
        ),
        covers=("row-trail",),
    ),
    Rule(
        "IR-76",
        "A field or row value is split over lines or cut (A25)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_longest_text_browser.py::test_the_longest_real_text_fits_at_100_and_200_percent",
        ),
        covers=("mid-word, clipped",),
    ),
    Rule(
        "IR-77",
        "The search field and the sort control differ in size or place (A26)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_loop_pass4_browser.py::test_the_results_bar_keeps_one_order_and_one_place_for_the_card_size",
        ),
        covers=("results bar",),
    ),
    Rule(
        "IR-78",
        "The Deck stats panel loses its padding at 200% (A27)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_loop_pass4_browser.py::test_deck_stats_columns_end_together",
        ),
        covers=("deck stats",),
    ),
    Rule(
        "IR-79",
        "Table view columns are lost at 200% with no stand-in (A28)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
        ),
        covers=("column-lost",),
    ),
    Rule(
        "IR-80",
        "A touch target is under 44 px, on a touch screen or off it (A29)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_pass4_checks_find_what_they_are_for",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
        ),
        covers=("target on every screen",),
    ),
    Rule(
        "IR-81",
        "Scroll view card rows misalign (A30)",
        ("tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",),
        covers=("scroll view",),
    ),
    Rule(
        "IR-82",
        "The proposal decision box and side panel collide (A31)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_loop_pass4_browser.py::test_the_proposal_bar_keeps_not_now_on_a_phone",
        ),
        covers=("proposals",),
    ),
    Rule(
        "IR-83",
        "Compare leaves an empty band in “Other deck” (A32)",
        ("tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",),
        covers=("compare",),
    ),
    Rule(
        "IR-84",
        "Pieces touch or overlap (A33)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_every_card_meets_the_ui_standard",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
            "tests/test_loop_pass4_browser.py::test_the_alert_icon_stays_inside_its_circle",
        ),
        covers=("overlap, icon-touch",),
    ),
    Rule(
        "IR-85",
        "Card and list frames are misaligned (A34)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_loop_pass4_browser.py::test_a_collection_tile_lines_up_its_name_with_its_lines",
            "tests/test_loop_pass4_browser.py::test_the_card_viewer_title_starts_at_its_left_edge",
        ),
        covers=("frames",),
    ),
    Rule(
        "IR-86",
        "A card picture is broken, blank or invisible (A35)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_every_card_meets_the_ui_standard",
            "tests/test_loop_pass4_browser.py::test_lists_rows_and_boxes_line_up",
        ),
        covers=("stand-ins",),
    ),
    Rule(
        "IR-87",
        "One piece is drawn two ways (A36)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_loop_pass4_browser.py::test_the_folds_are_the_one_capsule",
            "tests/test_loop_pass4_browser.py::test_the_binder_has_one_order_one_count_look_and_one_hint",
        ),
        covers=("one look",),
    ),
    Rule(
        "IR-88",
        "An empty list is not the shared empty state (A37)",
        ("tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",),
        covers=("empty",),
    ),
    Rule(
        "IR-89",
        "A panel sits inside a panel, or a box edge is off the standard (A38)",
        ("tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",),
        covers=("panels",),
    ),
    Rule(
        "IR-90",
        "The Deck stats chip rows are cut hard, with no fade, by a pixel too (A39)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
        ),
        covers=("chip-wrap",),
    ),
    Rule(
        "IR-91",
        "A place switch's fade covers the chosen part (A40)",
        ("tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",),
        covers=("seg",),
    ),
    Rule(
        "IR-92",
        "The account avatar is filled blue (A41)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
        ),
        covers=("link-blue",),
    ),
    Rule(
        "IR-93",
        "The page column is off the one centred column (A42)",
        ("tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",),
        covers=("column",),
    ),
    Rule(
        "IR-94",
        "Platform fit: a raw address or value in body text (A43)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
        ),
        covers=("raw-value",),
    ),
    Rule(
        "IR-95",
        "The page shots stop before the page's end, so a review never sees page bottoms",
        ("tests/test_ui_matrix_browser.py::test_the_page_shots_reach_the_page_end",),
        covers=("the matrix's shots",),
    ),
    Rule(
        "IR-96",
        "The in-chat cards are captured in a host frame narrower than the chat, or not at all",
        (
            "tests/test_ui_matrix_browser.py::test_every_card_meets_the_ui_standard",
            "tests/test_pass4_answers.py::test_chat_cards_fill_the_chat_width",
        ),
        covers=("every card",),
    ),
    Rule(
        "IR-97",
        "A lone word on a paragraph's last line (owner's pass-4 answer Q5)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_answer_checks_find_what_they_are_for",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
        ),
        covers=("lone-word",),
    ),
    Rule(
        "IR-98",
        "A card's main action in a sentence as a capsule, or an in-sentence link drawn as a capsule (Q6)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_answer_checks_find_what_they_are_for",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
            "tests/test_loop_pass4_browser.py::test_one_page_underlines_its_links_in_one_colour",
        ),
        covers=("cap-in-text",),
    ),
    Rule(
        "IR-99",
        "A form's Save on the wrong side (Q14: right; top right in the Android app)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_answer_checks_find_what_they_are_for",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
        ),
        covers=("save-left",),
    ),
    Rule(
        "IR-100",
        "A control's boundary or state under 3:1 (WCAG 1.4.11, Q13), light and dark",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_ui_matrix_browser.py::test_the_answer_checks_find_what_they_are_for",
            "tests/test_loop_pass4_browser.py::test_the_pass4_class_is_gone_where_it_was_found",
            "tests/test_pass4_answers.py::test_tick_boxes_and_switches_stand_out_at_three_to_one",
        ),
        covers=("ctl-contrast",),
    ),
    Rule(
        "IR-101",
        "A strip of numbers leaves one alone on a row, or its rows off the first row's columns; a group "
        "heading, footnote or button row off the box's edge (settled 40)",
        ("tests/test_loop_pass4_browser.py::test_the_report_keeps_one_set_of_columns_and_one_left_edge",),
        covers=("every .tiles strip (static/topbar.js), report groups",),
    ),
    Rule(
        "IR-102",
        "A list numbered to 10 or more puts its numbers on the panel edge; a row's label off centre; a "
        "number box set in from its label; a stand-in name cut; one list mixing two row layouts (settled 41)",
        ("tests/test_loop_pass4_browser.py::test_lists_rows_and_boxes_line_up",),
        covers=("ol, .ygrp rows, .bn-num, .ph, wide-word lists",),
    ),
    Rule(
        "IR-103",
        "Tiles left mostly empty beside long ones (settled 42)",
        ("tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",),
        covers=("Reports tiles",),
    ),
    Rule(
        "IR-104",
        "An option (check every change) shows on some screens and not others (settled 43)",
        ("tests/test_loop_pass4_browser.py::test_the_check_every_change_box_is_on_every_screen",),
        covers=("Proposals",),
    ),
    Rule(
        "IR-105",
        "Links on one page underlined in two colours (settled 44)",
        ("tests/test_loop_pass4_browser.py::test_one_page_underlines_its_links_in_one_colour",),
        covers=("setup pages",),
    ),
    Rule(
        "IR-106",
        "Admin tiles: a count split from its unit, labels in uneven rows, a tile with no button, sparklines "
        "on different baselines (settled 46)",
        ("tests/test_loop_pass4_browser.py::test_admin_tiles_keep_their_counts_rows_and_baselines",),
        covers=("Admin overview, metrics",),
    ),
    Rule(
        "IR-107",
        "A setting's control and words disagree; a locked switch's ring; a hint's number written unlike its "
        "box's; badges beside or under the name by row; a name squeezed beside a wide box (settled 47)",
        (
            "tests/test_loop_pass4_browser.py::test_settings_rows_say_their_state_and_give_the_name_the_room",
            "tests/test_settings_page.py::test_the_page_lists_every_setting_and_locks_the_deployments",
        ),
        covers=("Admin settings",),
    ),
    Rule(
        "IR-108",
        "Binder: the head's buttons in two orders, a count pill only on the chosen part, one hint in two "
        "wordings (settled 49)",
        ("tests/test_loop_pass4_browser.py::test_the_binder_has_one_order_one_count_look_and_one_hint",),
        covers=("Binder, card search",),
    ),
    Rule(
        "IR-109",
        "A hyphenated card name breaks at its hyphen (Q4: U+2011 inside hyphenated card names); a pick "
        "list's value, a profile picker or the scan's count cut with \"…\" (Q3)",
        (
            "tests/test_hyphenated_names_browser.py::test_a_hyphenated_card_name_never_breaks_at_its_hyphen",
            "tests/test_loop_round_shared.py::test_a_pick_lists_value_shows_in_full",
        ),
        covers=("card names", "pick lists"),
    ),
    Rule(
        "IR-110",
        "A check that cannot see the fault it is named for (12-24 T18): each widened page check finds "
        "its planted fault and passes the sound page",
        (
            "tests/test_check_plants_browser.py::test_a_planted_fault_is_found_and_the_sound_page_passes",
            "tests/test_check_plants_browser.py::test_a_word_is_broken_only_where_it_is_longer_than_its_line",
            "tests/test_ui_matrix_browser.py::test_the_opened_phone_search_is_checked_for_a_cut_hint",
        ),
        covers=("page matrix",),
    ),
    Rule(
        "IR-111",
        "The page check misses a page, a screen or a state (12-24 T17): the matrix lists every page, "
        "the 940 px window and the empty, waiting and broken states",
        (
            "tests/test_ui_matrix_browser.py::test_the_matrix_lists_every_page_and_screen",
            "tests/test_ui_matrix_browser.py::test_the_package_box_is_checked_with_no_packages",
            "tests/test_ui_matrix_browser.py::test_the_comments_panel_is_checked_with_no_comments",
            "tests/test_ui_matrix_browser.py::test_the_collection_is_checked_with_broken_pictures",
        ),
        covers=("page matrix",),
    ),
    Rule(
        "IR-112",
        "A round measured in another font than GitHub's (12-24 T25): the browser draws the app's first font",
        (
            "tests/test_font_browser.py::test_the_browser_draws_the_apps_first_font",
            "tests/test_font_browser.py::test_the_font_check_sees_another_font",
        ),
        covers=("fonts",),
    ),
    Rule(
        "IR-113",
        "A pop-up is not read to its end, or large text cuts, drops or resizes something in it "
        "(12-24): planted faults are found and sound pages stay silent",
        (
            "tests/test_ui_popups_browser.py::test_each_planted_fault_is_found",
            "tests/test_ui_popups_browser.py::test_each_sound_page_stays_silent",
            "tests/test_ui_popups_browser.py::test_a_button_that_changes_the_page_is_pressed_again_on_the_next_page",
            "tests/test_ui_matrix_browser.py::test_every_pop_up_is_read_to_its_end_and_large_text_keeps_everything",
        ),
        covers=(
            "pop-ups",
            "menus",
        ),
    ),
    Rule(
        "IR-114",
        "A box's x lies on words while the box scrolls, or a box's main button is out of its window "
        "(12-27): the pop-up sweep reads both at each step",
        (
            "tests/test_ui_popups_browser.py::test_each_planted_fault_is_found",
            "tests/test_box_pictures_browser.py::test_the_checks_leave_a_scrolled_box_where_it_is_and_its_buttons_can_be_reached",
        ),
        covers=("pop-ups",),
    ),
    Rule(
        "IR-115",
        "A page gets one of two looks by chance (12-27): ten loads, half of them on a slow computer",
        (
            "tests/test_same_look_browser.py::test_a_page_looks_the_same_on_every_load",
            "tests/test_same_look_browser.py::test_a_small_switch_stands_in_a_row_wherever_the_row_fits",
        ),
        covers=("page load",),
    ),
    Rule(
        "IR-116",
        "A change that arrived is called unchanged because its answer was lost (12-27)",
        (
            "tests/test_lost_answer_browser.py::test_a_save_whose_answer_is_lost_is_not_called_unchanged",
            "tests/test_lost_answer_browser.py::test_only_the_shared_reader_words_a_lost_connection",
        ),
        covers=("saving",),
    ),
    Rule(
        "IR-117",
        "A button or label holds an empty picture: its room is there, nothing is drawn (12-31)",
        (
            "tests/test_ui_matrix_browser.py::test_every_page_meets_the_ui_standard",
            "tests/test_join_second_check_browser.py::test_a_box_written_into_the_page_has_no_empty_picture",
        ),
        covers=("no-pic",),
    ),
]
