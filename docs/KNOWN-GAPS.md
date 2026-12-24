# Known gaps: what is built but not proven

Some parts of the gateway rest on something read from another site's code, inferred, or left
unexplained. This list names each one. Nothing here is known to be broken.

- **If you use or run the gateway:** these features are built, and most are tested against a
  stand-in for the other site, but they haven't been tried on the site itself. The last column says
  what you would see if an assumption is wrong. If you see it, please open an issue.
- **If you work on the code:** the first column is the file and function each one lives in.

"Read back" means the gateway reads the deck, list or record from Archidekt again after the change
and reports any difference as a mismatch, so a wrong assumption shows as an error and never as a
success.

**To settle an entry:** do it once on an account and a deck made for testing (named "TEST …"),
compare with archidekt.com, then move the entry to [Settled](#settled) with the date. When you add
something built on an assumption, add it here in the same pull request.

## Archidekt: deck changes

| Where | Not tried, or not known | What catches it |
| --- | --- | --- |
| `src/mtg_gateway/archidekt.py`: `modify_cards` | Several cards in one request, the way Archidekt's editor sends a pasted list. One card per request is settled | Read back; a list Archidekt refuses is sent one card at a time |
| `src/mtg_gateway/decks.py`: `_printing_entries` | Marking a card as companion, and showing its other face (`flippedDefault`) | Read back |
| `src/mtg_gateway/decks.py`: `_printing_entries` | Taking a custom mana value off again (sent as `null`). Setting one is settled | Read back |
| `src/mtg_gateway/decks.py`: `_printing_entries` | Putting a color tag on a card and taking it off (sent as an empty tag, `NO_LABEL`) | Read back |
| `src/mtg_gateway/decks.py`: `_apply_create` | Whether a new deck lands in the chosen folder from the create request alone (`parentFolder`) | The gateway moves the deck there itself when it isn't |
| `src/mtg_gateway/decks.py`: `propose_deck_details`; `src/mtg_gateway/archidekt.py`: `update_deck` | Changing the format to one other than Commander, and turning private and unlisted on and off. Name, description and bracket are settled | Read back, field by field |
| `src/mtg_gateway/decks.py`: `visibility`; `tests/test_track_a_formatting.py`: `test_full_auto_waits_for_a_move_to_unlisted_or_public` | A deck marked both private and unlisted is taken as private | Nothing; if Archidekt lets unlisted win, the gateway names such a deck wrongly |
| `src/mtg_gateway/decks.py`: `propose_clone` | Copying another person's public deck or a precon. Copying the member's own deck is settled, with the same request | Read back |
| `src/mtg_gateway/archidekt.py`: `update_category`; `src/mtg_gateway/decks.py`: `_apply_restore`; `tests/test_deck_categories.py`: `test_cards_that_do_not_follow_a_rename_are_reported` | A renamed category keeps its place and its cards follow the new name. What Archidekt does with a name the deck already has is not known, so the gateway never sends one | Read back; a restore moves the cards itself when they didn't follow |
| `src/mtg_gateway/decks.py`: `category_mismatches` | Giving a default category without a record (such as Maybeboard) its first record: Archidekt may add a second category of that name | Reported as a mismatch |
| `src/mtg_gateway/decks.py`: `commander_surprise` | Whether a category new to the deck takes the commander flag from the member's category template of that name | The apply ends as a mismatch and names its snapshot |
| `src/mtg_gateway/archidekt.py`: `CustomDeckCard`; `tests/test_deck_custom_cards.py`: `test_add_your_own_custom_card_then_count_then_remove` | How a deck lists its custom cards, and adding, changing and removing one | Read back; custom cards stay out of every other card change |
| `src/mtg_gateway/archidekt.py`: `delete_deck_relation` | Clearing a removed card's leftover row for good | Read back |
| `src/mtg_gateway/archidekt.py`: `deck_logs` | The layout of a deck's change log. The reader takes a list or a page and the fields it knows | An unknown layout shows no entries |

## Archidekt: folders, tags, comments

| Where | Not tried, or not known | What catches it |
| --- | --- | --- |
| `src/mtg_gateway/decks.py`: `move_folder`, `delete_folder` | Moving and deleting a folder | Read back |
| `src/mtg_gateway/archidekt.py`: `delete_deck`, `mass_update`, `add_deck_tag`, `remove_deck_tag` | Deleting a deck, moving one to a folder, and a deck's tags were read from Archidekt's site code | Read back |
| `src/mtg_gateway/archidekt.py`: `vote_deck`, `vote_comment`, `bookmark_deck`, `follow_user`, `comment_create`, `comment_update`, `comment_delete` | Likes, votes, bookmarks, follows and comments, read from the site's code | The member sees Archidekt's answer; comments are read back |

## Archidekt: the Binder and the account's lists

| Where | Not tried, or not known | What catches it |
| --- | --- | --- |
| `src/mtg_gateway/archidekt.py`: `collection_add`, `collection_set`, `collection_delete` | The write requests, read from the site's Binder page code. Reading the Binder is settled | Read back |
| `src/mtg_gateway/collection_tags.py`: `tag_of`; `src/mtg_gateway/archidekt_account.py`: `create_collection_tag`, `update_collection_tag`, `delete_collection_tag` | Binder tags: the create and edit requests (copied from the color tag list's), how an entry carries its tags, how the listing shows them, and the longest tag name (32 is the color tags' limit) | Read back |
| `src/mtg_gateway/archidekt_account.py`: `clear_collection` | Clearing the whole Binder | Read back |
| `src/mtg_gateway/archidekt_account.py`: `create_template`, `set_default_categories`, `create_color_tag`, `pin_cards`, `create_custom_card`, `upload_image`, `create_package`, `create_deck_help`, `report`, `registration_pdf`, `patch_user_private`, `notifications`, `contest_submit` | Everything on My lists, packages, deck help, reports, the registration PDF, profile and site preferences, Archidekt's bell and contest entries. All read from the site's scripts on 2026-10-22 | Read back, except a report, which can't be read |

## Archidekt: reading and searching

| Where | Not tried, or not known | What catches it |
| --- | --- | --- |
| `src/mtg_gateway/archidekt.py`: `search_decks`; `src/mtg_gateway/browse.py`: `DIRECTIONS` | Sorting a deck search the other way (the order without its leading "-") | Nothing; a wrong direction shows the usual order |
| `src/mtg_gateway/archidekt.py`: `search_decks`; `tests/test_overflow_sweep_browser.py`: `LONGUSER` | The longest username Archidekt allows. The gateway sends up to 120 characters | Nothing; a longer name finds no decks |
| `src/mtg_gateway/archidekt.py`: `user_by_page`, `find_user` | The layout of a profile page. The gateway looks for the member anywhere in it | The name reads as not found |
| `src/mtg_gateway/forum.py`: `sections`, `threads`, `thread` | The layout of the forum's pages, and whether a thread can be read without being signed in | A page that can't be read shows a plain message with a link to Archidekt's forum |
| `src/mtg_gateway/sync.py`: `DeckSync` | Whether Archidekt moves a deck's "updated" time on every card change (also in [OPERATIONS.md](OPERATIONS.md)) | Apply reads the deck again before sending anything |

## Other sites and apps

| Where | Not tried, or not known | What catches it |
| --- | --- | --- |
| `src/mtg_gateway/export_formats.py`: `_edh_lead` | EDHPlay accepting a non-legendary creature as a Pauper EDH commander | Nothing; the member sees EDHPlay's own message |
| `src/mtg_gateway/app_signin.py`: `intent_url` | Browsers other than Chrome opening only the named app from an `intent:` link (also in [ANDROID.md](ANDROID.md)) | The page names the app it opens; the code works only with the app's own secret |
| `src/mtg_gateway/plugin_page.py`: `CONNECTOR_ICON_MAX_BYTES` | Where ChatGPT's 10 KB icon limit comes from: it was seen in its form, not in OpenAI's documents | The icon is kept under it (a test checks) |
| `src/mtg_gateway/report_view.py`: `SHORTCUT_PUSH` | Which way each solo test shortcut pushes the numbers. Read from what the shortcut does, not measured | Nothing; it only words a hint |

## The Android app

| Where | Not tried, or not known | What catches it |
| --- | --- | --- |
| `android/app/src/main/kotlin/local/mtgassistantgateway/app/AppUpdate.kt`: `sameSigner` | A new signing key made with Android's key rotation is not handled. The app would not offer that update | Members install it once from the gateway's setup page |
| `android/scripts/push-test.sh`: `in_recents` | When the emulator ignores the swipe, a test hook removes the app from Recents instead. By Android's source that takes the same path; not compared on a phone, where a swipe may also end the app's process | The test's output says which way was used |
| `.github/workflows/android-push-test.yml`: `push-test` | A 24 hour battery test on a real phone | Nothing |

## The tests themselves

| Where | Not known | Meanwhile |
| --- | --- | --- |
| `tests/e2e/conftest.py`: `authentik_sign_in` | Twice in CI, Authentik refused a correct password it had accepted seconds earlier for the same user. The cause was never found | The password is offered up to three times, and each refusal is recorded with Authentik's own answer |
| `tests/test_printing_picker_browser.py`: `WHY_CLOSED` | Once in CI (0.7.29), a filter's list closed before its option was clicked. It could not be reproduced | The test records what closed the list and prints it if it happens again |
| `scripts/ci_measure_forge.sh`: `docker run` | Forge's memory is measured without swap; a machine with swap was not measured | Nothing |

`tests/fake_archidekt.py` plays Archidekt in the tests. Where Archidekt's own behavior wasn't seen,
it does what the site's code suggests, so a test that passes there proves the gateway's side only:

| In `tests/fake_archidekt.py` | Assumed |
| --- | --- |
| `create_honours_folder` | A new deck ignores the folder in the create request, so the gateway's own move is tested |
| `username_listing_hides_private` | Listing decks by username may leave out the owner's private decks; both ways can be tested |
| `category_create_duplicates`, `category_rename_leaves_cards`, `category_flags_ignored`, `premier_templates` | Switches for what Archidekt might do with categories; a test turns each on to see that the gateway notices |
| `_category_write` | A rename keeps the cards; a partial request and a name already used are refused |
| `timed` | The times on a copied deck and on its later changes |
| `owned_count` | A deck's `owned` number counts every printing of the card in the reader's collection |
| `_bad_record_tags`, `_bad_collection_enum` | A Binder entry's tags, condition and language are sent as numbers, and text is refused |
| `_site_page` | The layout of a profile page |
| `deck_logs` | The layout of a deck's change log |
| `tag_creates`, `customFeatured` | A member can't create a deck tag or set Archidekt's automatic cover (answered with 403) |
| `add_rows_lose_label` | A card added with a color tag and a mana value keeps them |

`tests/test_packages.py`: `test_a_new_package_saved_in_other_words_or_read_late_is_applied` also
guesses Archidekt's answer for a new package.

## Settled

Tried on Archidekt itself with test decks. Entries 1 to 3 were read back and compared by a test
run; entries 4 and 5 were tried by hand, and the date is the day the result was written down:

1. **2026-10-05:** adding, removing and changing the quantity of a card, one card per request
   (`src/mtg_gateway/archidekt.py`: `modify_card`; `src/mtg_gateway/decks.py`: `build_payload`),
   creating a private deck, and copying the member's own deck into the backups folder.
2. **2026-10-05:** changing only a card's category, and choosing another commander.
3. **2026-10-05:** changing a deck's name and description, and setting and clearing its bracket.
4. **2026-10-13:** adding and removing a deck's collaborator, and making a new folder
   (`src/mtg_gateway/archidekt.py`: `add_deck_editor`, `remove_deck_editor`, `create_folder`).
5. **2026-10-19:** setting a custom mana value.
