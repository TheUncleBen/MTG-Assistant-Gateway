FIXED_WAITS = [
    (
        "tests/test_round8_g6_boxes_browser.py",
        "page.wait_for_timeout(400)",
        "proves that a second press on Clone sends no second request: nothing appears to wait for",
    ),
    (
        "tests/test_round8_g6_cards_browser.py",
        "page.wait_for_timeout(500)",
        "proves that no printing is called missing while the list is still read: nothing appears to wait for",
    ),
    (
        "tests/test_round8_g6_checked_browser.py",
        "page.wait_for_timeout(300)",
        "proves that the late answer of a deletion does not leave the page: nothing appears to wait for",
    ),
    (
        "tests/test_round8_g9_enter_browser.py",
        "page.wait_for_timeout(400)",
        "proves that Enter on a ticked row sends nothing: nothing appears to wait for",
    ),
    (
        "tests/test_round8_g6_drafts_browser.py",
        "page.wait_for_timeout(300)",
        "proves that a late first read does not paint over a press: nothing appears to wait for",
    ),
    (
        "tests/test_round8_g2_browser.py",
        "lost.page.wait_for_timeout(1000)",
        "proves that no late save brings the deleted category back: nothing appears to wait for",
    ),
    (
        "tests/test_round8_g5_browser.py",
        "page.wait_for_timeout(4000)",
        "proves that the page asks only once after a press: no second request may follow",
    ),
    (
        "tests/test_round8_g9_cards_browser.py",
        "page.wait_for_timeout(1200)",
        "proves that the card keeps asking and offers no button: nothing appears to wait for",
    ),
    (
        "tests/test_round8_g9_lookups_browser.py",
        "page.wait_for_timeout(200)",
        "proves that a late answer does not change the count: nothing appears to wait for",
    ),
    (
        "tests/test_round8_g9_lookups_browser.py",
        "page.wait_for_timeout(300)",
        "proves that a late page of decks is not added: nothing appears to wait for",
    ),
    (
        "tests/e2e/authentik_setup.py",
        "time.sleep(3)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/e2e/authentik_setup.py",
        "time.sleep(3)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/e2e/authentik_setup.py",
        "time.sleep(3)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/e2e/authentik_setup.py",
        "time.sleep(3)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/e2e/authentik_setup.py",
        "time.sleep(3)",
        "pause before retrying a password Authentik refused (bounded attempts)",
    ),
    (
        "tests/e2e/conftest.py",
        "await page.wait_for_timeout(500)",
        (
            "Authentik's flow web component can re-render once after load, with no event the page "
            "exposes; the fill loop below then checks the value stuck"
        ),
    ),
    (
        "tests/e2e/conftest.py",
        "await page.wait_for_timeout(250)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/e2e/conftest.py",
        "await page.wait_for_timeout(250)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/e2e/test_01_discovery.py",
        "time.sleep(2)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/e2e/test_03_tokens.py",
        "await page.wait_for_timeout(500)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/e2e/test_04_operations.py",
        "time.sleep(2)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/e2e/test_04_operations.py",
        "time.sleep(2)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/e2e/test_05_decks.py",
        "time.sleep(3)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/e2e/test_07_cimd_and_logout.py",
        "await page.wait_for_timeout(500)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/e2e/test_08_live_membership.py",
        "time.sleep(CHECK_TTL + 1)",
        "past the gateway's membership cache (CHECK_TTL), a timer of the code under test",
    ),
    (
        "tests/test_app_signin_browser.py",
        "page.wait_for_timeout(400)",
        "a negative check: an unmarked page tries no link within 400 ms",
    ),
    (
        "tests/test_app_signin_browser.py",
        "page.wait_for_timeout(300)",
        "a negative check: the reload tries no link within 300 ms",
    ),
    (
        "tests/test_apply_box_browser.py",
        "page.wait_for_timeout(300)",
        (
            "a negative check: the click and the key press that come too soon send no patch and leave "
            "the page within 300 ms"
        ),
    ),
    (
        "tests/test_binder_prices_browser.py",
        "page.wait_for_timeout(100)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_binder_prices_browser.py",
        "page.wait_for_timeout(100)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_card_browser.py",
        "page.wait_for_timeout(900)",
        ("a negative check: past the card's 700 ms arming delay (a timer of the card) no button comes back"),
    ),
    (
        "tests/test_card_browser.py",
        "page.wait_for_timeout(900)",
        ("a negative check: past the card's 700 ms arming delay (a timer of the card) no button comes back"),
    ),
    (
        "tests/test_card_browser.py",
        "page.wait_for_timeout(900)",
        "a negative check: past the card's 700 ms arming delay: still no buttons",
    ),
    (
        "tests/test_card_browser.py",
        "page.wait_for_timeout(900)",
        "a negative check: nothing comes back after the card's 700 ms arming delay",
    ),
    (
        "tests/test_card_browser.py",
        "page.wait_for_timeout(400)",
        "a negative check: no message is posted as the person within 400 ms of the press",
    ),
    (
        "tests/test_card_follows_browser.py",
        "page.wait_for_timeout(1_500)",
        "a negative check: a withdrawn change is read no more within 1.5 s",
    ),
    (
        "tests/test_card_follows_browser.py",
        "page.wait_for_timeout(900)",
        "a negative check: past the card's 700 ms arming delay no Approve comes",
    ),
    (
        "tests/test_card_follows_browser.py",
        "page.wait_for_timeout(1_500)",
        "a negative check: in 1.5 s of 100 ms timed reads, six only (then they stop)",
    ),
    (
        "tests/test_card_follows_browser.py",
        "page.wait_for_timeout(1_000)",
        "a negative check: in 1 s of 100 ms timers no timed read of a replaced change",
    ),
    (
        "tests/test_card_follows_browser.py",
        "page.wait_for_timeout(1_500)",
        "a negative check: in 1.5 s of 100 ms timed reads, six only (then they stop)",
    ),
    (
        "tests/test_card_follows_browser.py",
        "page.wait_for_timeout(300)",
        "a negative check: no further timed read comes in 300 ms (the visit's are spent)",
    ),
    (
        "tests/test_card_menu_suggest_browser.py",
        "page.wait_for_timeout(300)",
        "a negative check: a right-click on a suggestion opens no card menu within 300 ms",
    ),
    (
        "tests/test_card_menu_suggest_browser.py",
        "page.wait_for_timeout(800)",
        "a negative check: a slow slide is no hold: no menu within 800 ms (the hold is 450)",
    ),
    (
        "tests/test_card_menu_suggest_browser.py",
        "page.wait_for_timeout(500)",
        (
            "the hold's lift swallows the next click in the grid for 400 ms (cardmenu.js's swallow "
            "timer, which the page does not show); Enter's click must come after it"
        ),
    ),
    (
        "tests/test_card_menu_suggest_browser.py",
        "page.wait_for_timeout(300)",
        (
            "a negative check: the list's deferred close (a timer of sitesearch.js) does not close it "
            "within 300 ms when the focus came back"
        ),
    ),
    (
        "tests/test_card_search_filters_browser.py",
        "page.wait_for_timeout(700)",
        "a negative check: scrolling loads nothing within 700 ms",
    ),
    (
        "tests/test_card_search_filters_browser.py",
        "page.wait_for_timeout(50)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_card_search_filters_browser.py",
        "page.wait_for_timeout(50)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_card_search_filters_browser.py",
        "page.wait_for_timeout(800)",
        "a negative check: the old page's late answer changes nothing within 800 ms",
    ),
    (
        "tests/test_card_search_filters_browser.py",
        "page.wait_for_timeout(600)",
        (
            "a negative check over the search's 400 ms debounce: no request for the new words' page "
            "goes out within 600 ms"
        ),
    ),
    (
        "tests/test_card_size_browser.py",
        "page.wait_for_timeout(50)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_card_size_browser.py",
        "page.wait_for_timeout(50)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_card_size_browser.py",
        "page.wait_for_timeout(50)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_card_size_browser.py",
        "page.wait_for_timeout(50)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_card_size_browser.py",
        "page.wait_for_timeout(50)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_cards_audit_browser.py",
        "page.wait_for_timeout(20)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_cards_audit_browser.py",
        "page.wait_for_timeout(200)",
        "a negative check: the tap sends no model context update within 200 ms",
    ),
    (
        "tests/test_cards_pickers_browser.py",
        "page.wait_for_timeout(300)",
        "a negative check: looking sends no model context update within 300 ms",
    ),
    (
        "tests/test_cards_pickers_browser.py",
        "page.wait_for_timeout(3_000)",
        (
            "a negative check over a window: in 3 s of pictures loading (and the next batch they ask "
            "for) the card sends no growing series of size reports"
        ),
    ),
    (
        "tests/test_cards_pickers_browser.py",
        "page.wait_for_timeout(200)",
        "a negative check: Back sends no model context update within 200 ms",
    ),
    (
        "tests/test_cardsearch_layout_browser.py",
        "page.wait_for_timeout(250)",
        "a negative check: each scroll loads nothing within 250 ms",
    ),
    (
        "tests/test_cardsearch_layout_browser.py",
        "page.wait_for_timeout(600)",
        "a negative check: one page, nothing more by itself within 600 ms",
    ),
    (
        "tests/test_consent_browser.py",
        "time.sleep(0.1)",
        "poll interval of the start-up loop (100 tries)",
    ),
    (
        "tests/test_consent_browser.py",
        "page.wait_for_timeout(400)",
        "a negative check: the swapped-in click submits nothing within 400 ms",
    ),
    (
        "tests/test_consent_browser.py",
        "page.wait_for_timeout(1000)",
        (
            "past the guard's 800 ms dwell (a timer of clickguard.js the page does not show), so only "
            "the touch is missing"
        ),
    ),
    (
        "tests/test_consent_browser.py",
        "page.wait_for_timeout(1000)",
        "past the guard's 800 ms dwell again after the re-lock (its own timer, not shown)",
    ),
    (
        "tests/test_consent_browser.py",
        "page.wait_for_timeout(100)",
        "a negative check: the unlocking tap's click submits nothing within 100 ms",
    ),
    (
        "tests/test_consent_browser.py",
        "page.wait_for_timeout(1000)",
        "past the guard's 800 ms dwell (a timer of clickguard.js the page does not show)",
    ),
    (
        "tests/test_consent_browser.py",
        "page.wait_for_timeout(300)",
        "a negative check: the unlocking touch's click is swallowed, nothing submits in 300 ms",
    ),
    (
        "tests/test_deck_add_round_browser.py",
        "page.wait_for_timeout(1500)",
        "proves the second part is never sent",
    ),
    (
        "tests/test_deck_add_round_browser.py",
        "page.wait_for_timeout(800)",
        "proves no package request follows",
    ),
    (
        "tests/test_deck_add_round_browser.py",
        "page.wait_for_timeout(800)",
        "proves no Undo is sent",
    ),
    (
        "tests/test_deck_edit_polish_browser.py",
        "page.wait_for_timeout(2500)",
        (
            "a negative check: past the gateway's 0.5 s wait and the page's reads after it, 2.5 s of a "
            "held save bring no Review page link and keep the Saving note"
        ),
    ),
    (
        "tests/test_deck_edit_polish_browser.py",
        "page.wait_for_timeout(50)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_deck_extras_browser.py",
        "page.wait_for_timeout(1500)",
        (
            "the page retries once after Retry-After (1 s) and then stops: 1.5 s proves the retry came "
            "and no third request followed (a timer of the page and a negative check)"
        ),
    ),
    (
        "tests/test_deck_menu_browser.py",
        "time.sleep(0.1)",
        "poll interval of the start-up loop (100 tries)",
    ),
    (
        "tests/test_deck_menu_browser.py",
        "page.wait_for_timeout(500)",
        (
            "the hold's lift swallows the next click for 400 ms (a timer in deck.js the page does not "
            "show); a tap counts only after it"
        ),
    ),
    (
        "tests/test_deck_menu_browser.py",
        "page.wait_for_timeout(600)",
        "proves nothing is sent within 600 ms of Ctrl+Z in a field (a negative check)",
    ),
    (
        "tests/test_deck_views_browser.py",
        "page.wait_for_timeout(50)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_deck_views_browser.py",
        "page.wait_for_timeout(100)",
        "poll interval of a loop with 20 tries",
    ),
    (
        "tests/test_deck_views_browser.py",
        "page.wait_for_timeout(50)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_deck_views_browser.py",
        "page.wait_for_timeout(300)",
        "a negative check: no further save (one back) goes out within 300 ms of Saved",
    ),
    (
        "tests/test_deck_views_browser.py",
        "page.wait_for_timeout(ms)",
        (
            "a negative check: the end state holds for ``ms`` (a later save of the same card, the old "
            "bug, would change it within this time)"
        ),
    ),
    (
        "tests/test_deck_views_browser.py",
        "page.wait_for_timeout(600)",
        "a negative check: nothing is sent within 600 ms of the note going",
    ),
    (
        "tests/test_decks_browser.py",
        "page.wait_for_timeout(50)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_decks_browser.py",
        "page.wait_for_timeout(50)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_disclosure_browser.py",
        "page.wait_for_timeout(300)",
        "a negative check: Link before the detail is open sends no POST within 300 ms",
    ),
    (
        "tests/test_edhplay.py",
        "page.wait_for_timeout(300)",
        "a negative check: the press before the list is ready opens nothing within 300 ms",
    ),
    (
        "tests/test_first_paint_browser.py",
        "time.sleep(0.3)",
        "the delay is the point: the stylesheet lands after the first style",
    ),
    (
        "tests/test_fix_pass_browser.py",
        "page.wait_for_timeout(800)",
        'a negative check: the late answer to "ur" does not replace the list within 800 ms',
    ),
    (
        "tests/test_fix_pass_browser.py",
        "page.wait_for_timeout(300)",
        "a negative check: no search runs within 300 ms of the tick",
    ),
    (
        "tests/test_fix_pass_browser.py",
        "page.wait_for_timeout(200)",
        "a negative check: Esc and the scrim press change nothing within 200 ms",
    ),
    (
        "tests/test_guide_browser.py",
        "time.sleep(0.1)",
        "poll interval of the start-up loop (100 tries)",
    ),
    (
        "tests/test_keyboard_shortcuts_browser.py",
        "page.wait_for_timeout(250)",
        'a negative check: "/" moves no focus to the search within 250 ms',
    ),
    (
        "tests/test_keyboard_shortcuts_browser.py",
        "page.wait_for_timeout(200)",
        "a negative check: the key opens no search within 200 ms",
    ),
    (
        "tests/test_load_more_browser.py",
        "page.wait_for_timeout(50)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_loop_round_browser.py",
        "page.wait_for_timeout(300)",
        "a reload that may not come has no event to wait on",
    ),
    (
        "tests/test_offline_page_browser.py",
        "page.wait_for_timeout(2 * CHECK_EVERY * 1000 + 1500)",
        (
            "a window that counts the page's own timed checks (every CHECK_EVERY s): two or three in "
            "it, and still the offline page"
        ),
    ),
    (
        "tests/test_offline_page_browser.py",
        "page.wait_for_timeout(CHECK_EVERY * 1000 + 1000)",
        "a negative check: no further check in one CHECK_EVERY interval and a second",
    ),
    (
        "tests/test_offline_page_browser.py",
        "page.wait_for_timeout(500)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_offline_page_browser.py",
        "page.wait_for_timeout(2 * (CHECK_EVERY + 1) * 1000 + 2000)",
        "a negative check: no further try within one try's length (the page's timers)",
    ),
    (
        "tests/test_one_live_card_browser.py",
        "page.wait_for_timeout(600)",
        "a negative check: shown again, the card reads nothing more within 600 ms",
    ),
    (
        "tests/test_one_live_card_browser.py",
        "page.wait_for_timeout(800)",
        "a negative check: past RETRY_MAX no further read within 800 ms",
    ),
    (
        "tests/test_printing_picker_browser.py",
        "time.sleep(0.1)",
        "poll interval of the start-up loop (100 tries)",
    ),
    (
        "tests/test_proposal_review_browser.py",
        "page.wait_for_timeout(200)",
        ("a negative check: the first tap moves no focus, scrolls nothing, sends nothing within 200 ms"),
    ),
    (
        "tests/test_reaudit_ui_browser.py",
        "page.wait_for_timeout(100)",
        "a negative check: the lift after the hold does not close the menu within 100 ms",
    ),
    (
        "tests/test_recheck2_0746_browser.py",
        "page.wait_for_timeout(300)",
        "a negative check: within 300 ms the tap neither follows Add cards nor opens its box",
    ),
    (
        "tests/test_responsiveness_browser.py",
        "self.page.wait_for_timeout(50)",
        "poll interval (perf fills as console events land)",
    ),
    (
        "tests/test_responsiveness_browser.py",
        "self.page.wait_for_timeout(50)",
        "poll interval (routes fill as events land)",
    ),
    (
        "tests/test_responsiveness_browser.py",
        "d.page.wait_for_timeout(700)",
        (
            "the measure's window: the long tasks of the first 700 ms after load are what counts (a "
            "time window to measure in, not a guess at a condition)"
        ),
    ),
    (
        "tests/test_responsiveness_browser.py",
        "page.wait_for_timeout(400)",
        "a negative check: no request and no loading look within 400 ms of the control",
    ),
    (
        "tests/test_review_confirm_browser.py",
        "time.sleep(0.1)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_scan_browser.py",
        "time.sleep(0.1)",
        "poll interval of the start-up loop (100 tries)",
    ),
    (
        "tests/test_scan_direction_browser.py",
        "page.wait_for_timeout(300)",
        "a negative check: in the app the page's own camera does not start within 300 ms",
    ),
    (
        "tests/test_scan_layout_browser.py",
        "page.wait_for_timeout(100)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_scan_layout_browser.py",
        "page.wait_for_timeout(100)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_scan_pictures_browser.py",
        "page.wait_for_timeout(1500)",
        "a negative check (nothing more is sent)",
    ),
    (
        "tests/test_scan_pictures_browser.py",
        "page.wait_for_timeout(1500)",
        "a negative check (nothing is added)",
    ),
    (
        "tests/test_select_browser.py",
        "page.wait_for_timeout(500)",
        (
            "a negative check: the tap on the brand under the sheet's scrim does not follow the link "
            "within 500 ms"
        ),
    ),
    (
        "tests/test_settings_pickers_browser.py",
        "page.wait_for_timeout(400)",
        "a negative check : one letter asks nothing within 400 ms",
    ),
    (
        "tests/test_settings_pickers_browser.py",
        "page.wait_for_timeout(600)",
        "a negative check: a refused read opens no list within 600 ms",
    ),
    (
        "tests/test_sheet_history_browser.py",
        "page.wait_for_timeout(100)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_sheet_history_browser.py",
        "page.wait_for_timeout(100)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_sheet_history_browser.py",
        "page.wait_for_timeout(100)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_site_checks_browser.py",
        "page.wait_for_timeout(1500)",
        "the server's busy answer (429/503) asks for a pause before the next try",
    ),
    (
        "tests/test_social_browser.py",
        "time.sleep(0.1)",
        "poll interval of the start-up loop (100 tries)",
    ),
    (
        "tests/test_social_browser.py",
        "page.wait_for_timeout(100)",
        'a negative check: "No" sends no vote within 100 ms',
    ),
    (
        "tests/test_speed_browser.py",
        "time.sleep(0.05)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_suggest_browser.py",
        "time.sleep(0.1)",
        "poll interval of the start-up loop (100 tries)",
    ),
    (
        "tests/test_suggest_browser.py",
        "page.wait_for_timeout(400)",
        ("a negative check over the suggestions' debounce: narrowing asks at most once more within 400 ms"),
    ),
    (
        "tests/test_suggest_browser.py",
        "page.wait_for_timeout(600)",
        'a negative check over the debounce: failed answers never show "no such card" within 600 ms',
    ),
    (
        "tests/test_track_a_cards_browser.py",
        "page.wait_for_timeout(300)",
        "a negative check: nothing is posted as the person (ui/message) within 300 ms",
    ),
    (
        "tests/test_track_a_cards_browser.py",
        "page.wait_for_timeout(300)",
        "a negative check: nothing is posted as the person (ui/message) within 300 ms",
    ),
    (
        "tests/test_track_a_cards_browser.py",
        "page.wait_for_timeout(300)",
        (
            "a negative check: no more model context updates (two only) and nothing posted as the "
            "person within 300 ms"
        ),
    ),
    (
        "tests/test_track_a_pages_browser.py",
        "page.wait_for_timeout(300)",
        "a negative check: the locked press sends nothing within 300 ms",
    ),
    (
        "tests/test_ui_pass_e_browser.py",
        "page.wait_for_timeout(500)",
        (
            "a negative check: the lift's click lands on the sheet's scrim at once; 500 ms (past the "
            "scrim's 400 ms guard, cardmenu.js) proves it leaves the menu open"
        ),
    ),
    (
        "tests/test_ui_pass_e_browser.py",
        "page.wait_for_timeout(50)",
        "poll interval (held fills as CDP events land)",
    ),
    (
        "tests/test_ui_pass_e_browser.py",
        "page.wait_for_timeout(50)",
        "poll interval of the server-side check",
    ),
    (
        "tests/test_ui_pass_e_browser.py",
        "page.wait_for_timeout(50)",
        "poll interval (answered fills as events land)",
    ),
    (
        "tests/test_ui_standard_0746_browser.py",
        "page.wait_for_timeout(300)",
        "a negative check: the lift opens no card view within 300 ms",
    ),
    (
        "tests/test_ui_standard_0746_browser.py",
        "page.wait_for_timeout(600)",
        (
            "the hold's lift swallows a tap in the grid for 400 ms (cardmenu.js's swallow timer, which "
            "the page does not show); the tap below must come after it"
        ),
    ),
    (
        "tests/test_watchlist_select_browser.py",
        "page.wait_for_timeout(300)",
        "a negative check: a right-click on the head of no list opens no menu within 300 ms",
    ),
    (
        "tests/waits.py",
        "page.wait_for_timeout(every)",
        "poll interval of a loop with a deadline",
    ),
    (
        "tests/test_db_lock_jobs.py",
        "time.sleep(float(sys.argv[2]))",
        "holds the write lock for the time the test gives",
    ),
    (
        "tests/test_db_lock_wait.py",
        "time.sleep(float(sys.argv[2]))",
        "holds the write lock for the time the test gives",
    ),
    (
        "tests/test_db_lock_window.py",
        "time.sleep(float(sys.argv[2]))",
        "holds the write lock for the time the test gives",
    ),
    (
        "tests/test_slow_answers_browser.py",
        "scan.wait_for_timeout(300)",
        "the late answer has arrived; the test then checks that it changed nothing",
    ),
    (
        "tests/test_slow_answers_browser.py",
        "scan.wait_for_timeout(300)",
        "the late answer has arrived; the test then checks that it changed nothing",
    ),
    (
        "tests/test_slow_answers_browser.py",
        "scan.wait_for_timeout(300)",
        "the late answer has arrived; the test then checks that it changed nothing",
    ),
    (
        "tests/test_slow_answers_browser.py",
        "scan.wait_for_timeout(300)",
        "the late answer has arrived; the test then checks that it changed nothing",
    ),
    (
        "tests/test_slow_answers_browser.py",
        "scan.wait_for_timeout(300)",
        "the late answer has arrived; the test then checks that it changed nothing",
    ),
    (
        "tests/test_slow_answers_browser.py",
        "gateway.wait_for_timeout(500)",
        "the late answer has arrived; the test then checks that it changed nothing",
    ),
    (
        "tests/test_slow_answers_browser.py",
        "gateway.wait_for_timeout(300)",
        "the late answer has arrived; the test then checks that it changed nothing",
    ),
    (
        "tests/test_slow_answers_browser.py",
        "gateway.wait_for_timeout(500)",
        "the late answer has arrived; the test then checks that it changed nothing",
    ),
    (
        "tests/test_slow_answers_browser.py",
        "gateway.wait_for_timeout(500)",
        "the late answer has arrived; the test then checks that it changed nothing",
    ),
    (
        "tests/test_slow_answers_browser.py",
        "gateway.wait_for_timeout(500)",
        "the late answer has arrived; the test then checks that it changed nothing",
    ),
    (
        "tests/test_slow_answers_browser.py",
        "gateway.wait_for_timeout(500)",
        "the late answer has arrived; the test then checks that it changed nothing",
    ),
    (
        "tests/test_slow_answers_browser.py",
        "gateway.wait_for_timeout(500)",
        "the late answer has arrived; the test then checks that it changed nothing",
    ),
    (
        "tests/test_slow_answers_browser.py",
        "scan.wait_for_timeout(300)",
        "the late answer has arrived; the test then checks that it changed nothing",
    ),
    (
        "tests/test_kept_place_browser.py",
        "page.wait_for_timeout(1000)",
        "proves nothing moves the page in the second in which its script and the browser may still do so",
    ),
    (
        "tests/test_kept_place_browser.py",
        "page.wait_for_timeout(1000)",
        "proves nothing moves the page in the second in which its script and the browser may still do so",
    ),
    (
        "tests/test_kept_place_browser.py",
        "page.wait_for_timeout(1000)",
        "proves nothing moves the page in the second in which its script and the browser may still do so",
    ),
    (
        "tests/test_kept_place_browser.py",
        "page.wait_for_timeout(1000)",
        "proves nothing moves the page in the second in which its script and the browser may still do so",
    ),
    (
        "tests/test_kept_place_browser.py",
        "page.wait_for_timeout(1000)",
        "proves nothing moves the page in the second in which its script and the browser may still do so",
    ),
    (
        "tests/test_kept_place_browser.py",
        "page.wait_for_timeout(1000)",
        "proves nothing moves the page in the second in which its script and the browser may still do so",
    ),
    (
        "tests/test_kept_place_browser.py",
        "page.wait_for_timeout(1000)",
        "proves nothing moves the page in the second in which its script and the browser may still do so",
    ),
    (
        "tests/test_kept_place_browser.py",
        "page.wait_for_timeout(1000)",
        "proves nothing moves the page in the second in which its script and the browser may still do so",
    ),
    (
        "tests/test_kept_place_browser.py",
        "page.wait_for_timeout(1000)",
        "proves nothing moves the page in the second in which its script and the browser may still do so",
    ),
    (
        "tests/test_lost_answers_browser.py",
        "lost.page.wait_for_timeout(600)",
        "passes the pause in which presses of + are gathered, so the count is on its way",
    ),
    (
        "tests/test_lost_answers_browser.py",
        "lost.page.wait_for_timeout(600)",
        "passes the pause in which presses of + are gathered, so the count is on its way",
    ),
    (
        "tests/test_lost_answers_browser.py",
        "lost.page.wait_for_timeout(1500)",
        "proves no later read of the deck takes the note or its button away",
    ),
    (
        "tests/test_lost_answers_browser.py",
        "lost.page.wait_for_timeout(1500)",
        "proves no later read of the deck takes the note or its button away",
    ),
    (
        "tests/test_lost_answers_browser.py",
        "lost.page.wait_for_timeout(700)",
        "passes the pause in which presses of + are gathered, so the count waits in line",
    ),
    (
        "tests/test_lost_answers_browser.py",
        "lost.page.wait_for_timeout(700)",
        "passes the pause in which presses of + are gathered, so the count waits in line",
    ),
    (
        "tests/test_lost_answers_browser.py",
        "lost.page.wait_for_timeout(600)",
        "passes the pause in which presses of + are gathered, so the next change comes after it",
    ),
    (
        "tests/test_lost_answers_browser.py",
        "lost.page.wait_for_timeout(600)",
        "passes the pause in which presses of + are gathered, so the next change comes after it",
    ),
    (
        "tests/test_lost_answers_browser.py",
        "lost.page.wait_for_timeout(600)",
        "passes the pause in which presses of + are gathered, so the next change comes after it",
    ),
    (
        "tests/test_lost_answers_browser.py",
        "lost.page.wait_for_timeout(600)",
        "passes the pause in which presses of + are gathered, so the next change comes after it",
    ),
    (
        "tests/test_lost_answers_browser.py",
        "lost.page.wait_for_timeout(600)",
        "passes the pause in which presses of + are gathered, so the next change comes after it",
    ),
    (
        "tests/test_lost_answers_browser.py",
        "lost.page.wait_for_timeout(600)",
        "passes the pause in which presses of + are gathered, so the next change comes after it",
    ),
    (
        "tests/test_lost_answers_browser.py",
        "lost.page.wait_for_timeout(600)",
        "passes the pause in which presses of + are gathered, so the next change comes after it",
    ),
    (
        "tests/test_lost_answers_browser.py",
        "lost.page.wait_for_timeout(600)",
        "passes the pause in which presses of + are gathered, so the next change comes after it",
    ),
    (
        "tests/test_lost_answers_browser.py",
        "lost.page.wait_for_timeout(600)",
        "passes the pause in which presses of + are gathered, so the next change comes after it",
    ),
    (
        "tests/test_lost_answers_browser.py",
        "lost.page.wait_for_timeout(600)",
        "passes the pause in which presses of + are gathered, so the next change comes after it",
    ),
    (
        "tests/test_lost_answers_browser.py",
        "lost.page.wait_for_timeout(600)",
        "passes the pause in which presses of + are gathered, so the next change comes after it",
    ),
    (
        "tests/test_lost_answers_browser.py",
        "lost.page.wait_for_timeout(600)",
        "passes the pause in which presses of + are gathered, so the next change comes after it",
    ),
    (
        "tests/test_scan_kept_lists_browser.py",
        "copy.wait_for_timeout(2600)",
        "passes the 2 seconds in which a copied tab asks who holds its list, so a late write would show",
    ),
    (
        "tests/test_fixall_g7_scan_browser.py",
        "scan.page.wait_for_timeout(400)",
        "a negative check over the suggestions' debounce: the emptied field opens no list within 400 ms",
    ),
    (
        "tests/test_fixall_g7_scan_browser.py",
        "scan.page.wait_for_timeout(400)",
        "a negative check over the suggestions' debounce: no search starts after Enter within 400 ms",
    ),
    (
        "tests/test_fixall_g7_scan_browser.py",
        "copy.wait_for_timeout(2500)",
        "passes the 2 seconds in which a copied tab asks who holds its list, so an emptied list would show",
    ),
    (
        "tests/test_scan_kept_lists_browser.py",
        "other.wait_for_timeout(500)",
        "proves that a press on an old offer takes no list: nothing appears to wait for",
    ),
    (
        "tests/test_scan_lost_cards_browser.py",
        "scan.page.wait_for_timeout(20)",
        "makes the second tab's list newer by the clock than the first one's",
    ),
    (
        "tests/test_fixall_g2_saves_after_check_browser.py",
        "lost.page.wait_for_timeout(600)",
        "lets the 400 ms in which presses are counted together run out while the first save is still open",
    ),
    (
        "tests/test_fixall_g2_saves_after_check_browser.py",
        "lost.page.wait_for_timeout(1500)",
        "proves that a late answer draws nothing: nothing appears to wait for",
    ),
    (
        "tests/test_fixall_g2_saves_browser.py",
        "lost.page.wait_for_timeout(500)",
        "lets the 400 ms in which presses are counted together run out while the first save is still open",
    ),
    (
        "tests/test_fixall_g2_saves_browser.py",
        "lost.page.wait_for_timeout(900)",
        "proves that nothing is sent while Undo reads the deck: nothing appears to wait for",
    ),
    (
        "tests/test_fixall_g2_third_check_browser.py",
        "lost.page.wait_for_timeout(4000)",
        "proves that no late words are added to the message: nothing appears to wait for",
    ),
    (
        "tests/test_fixall_g2_third_check_browser.py",
        "lost.page.wait_for_timeout(4000)",
        "proves that no late words follow after an Undo: nothing appears to wait for",
    ),
    (
        "tests/test_fixall_g2_undo_adds_browser.py",
        "lost.page.wait_for_timeout(4000)",
        "proves that an undone add says nothing after the next change: nothing appears to wait for",
    ),
    (
        "tests/test_fixall_g2_undo_adds_browser.py",
        "lost.page.wait_for_timeout(10000)",
        "a message goes by itself after nine seconds; this one has to stay longer than that",
    ),
]
