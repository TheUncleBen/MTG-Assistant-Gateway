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
| `src/mtg_gateway/decks.py`: `_entries_missing` | Where Archidekt puts a card that is added without a category: whether it stays without one or Archidekt files it itself | After an unreadable answer such a card is looked for by printing and count only, so it is not sent twice |
| `src/mtg_gateway/decks.py`: `visibility` | A deck marked both private and unlisted is taken as private. Archidekt keeps both marks; which one a visitor meets is not known | Nothing; if unlisted wins, the gateway names such a deck wrongly |
| `src/mtg_gateway/decks.py`: `_apply_clone`, `_add_own_customs` | A copied deck that holds another member's custom card, which the gateway leaves out and names. What a copy does with card notes | The copy is read back row by row, color tags and custom cards included, and a difference is named. Card notes are not compared |
| `src/mtg_gateway/archidekt.py`: `update_category`; `src/mtg_gateway/decks.py`: `_apply_restore`; `tests/test_deck_categories.py`: `test_cards_that_do_not_follow_a_rename_are_reported` | A renamed category keeps its place and its cards follow the new name. What Archidekt does with a name the deck already has is not known, so the gateway never sends one | Read back; a restore moves the cards itself when they didn't follow |
| `src/mtg_gateway/decks.py`: `category_mismatches` | Giving a default category without a record (such as Maybeboard) its first record: Archidekt may add a second category of that name | Reported as a mismatch |
| `src/mtg_gateway/decks.py`: `commander_surprise` | Whether a category new to the deck takes the commander flag from the member's category template of that name | The apply ends as a mismatch and names its snapshot |
| `src/mtg_gateway/decks.py`: `custom_card_entry` | A custom card with a picture, one marked as companion or showing its back face, and changing one of two rows of the same custom card (the gateway sends that change to Archidekt's page) | Read back; custom cards stay out of every other card change |
| `src/mtg_gateway/archidekt.py`: `delete_deck_relation` | Clearing a removed card's leftover row for good | Read back |

## Archidekt: folders, tags, comments

| Where | Not tried, or not known | What catches it |
| --- | --- | --- |
| `src/mtg_gateway/decks.py`: `move_folder`, `delete_folder` | Moving a folder, and deleting one that holds decks. Deleting an empty folder is settled | Read back |
| `src/mtg_gateway/archidekt.py`: `add_deck_tag`, `remove_deck_tag` | A deck's tags were read from Archidekt's site code | Read back |
| `src/mtg_gateway/archidekt.py`: `vote_deck`, `vote_comment`, `bookmark_deck`, `follow_user`, `comment_create`, `comment_update`, `comment_delete` | Likes, votes, bookmarks, follows and comments, read from the site's code | The member sees Archidekt's answer; comments are read back |

## Archidekt: the Binder and the account's lists

| Where | Not tried, or not known | What catches it |
| --- | --- | --- |
| `src/mtg_gateway/archidekt.py`: `collection_add`, `collection_set` | Setting an entry's finish, condition, language or purchase price to something else. Adding, changing the quantity, tagging and removing are settled | Read back |
| `src/mtg_gateway/collection.py`: `_apply_tags` | More than two entries tagged at once, and what Archidekt answers when it refuses a tag | Read back from the Binder's listing |
| `src/mtg_gateway/archidekt_account.py`: `create_collection_tag`, `update_collection_tag` | Whether a Binder tag's name can be longer than 32 characters, the most the gateway sends. 32 work | Nothing; a longer name is refused before it is sent |
| `src/mtg_gateway/collection_tags.py`: `tag_of` | Archidekt's own way to filter the Binder by tag. Its name for it was not found, so the gateway filters by itself | Nothing; the two were not compared |
| `src/mtg_gateway/account_lists.py`: `_custom_by_name`, `_found_on_archidekt` | Whether Archidekt's search ever learns a renamed custom card's new name. 6 minutes and 42 seconds after a rename it knew only the first one | The gateway reads the member's whole list first and searches only when the list is too long to read |
| `src/mtg_gateway/archidekt_account.py`: `clear_collection` | Clearing the whole Binder | Read back |
| `src/mtg_gateway/archidekt_account.py`: `create_template`, `set_default_categories`, `create_color_tag`, `pin_cards`, `upload_image`, `create_package`, `create_deck_help`, `report`, `registration_pdf`, `patch_user_private`, `notifications`, `contest_submit` | Everything on My lists except Binder tags and custom cards without a picture, packages, deck help, reports, the registration PDF, profile and site preferences, Archidekt's bell and contest entries. All read from the site's scripts on 2026-10-22 | Read back, except a report, which can't be read |

## Archidekt: reading and searching

| Where | Not tried, or not known | What catches it |
| --- | --- | --- |
| `src/mtg_gateway/archidekt.py`: `record_search_limit` | How many deck searches in a row Archidekt accepts. On 2026-12-26 it refused after 10 to 14, and still took deck reads and saves right after | Only deck lists and searches pause, for the time Archidekt asks |
| `src/mtg_gateway/archidekt.py`: `_brackets_down` | Whether the decks of one bracket keep their order from page to page, whether an owner with more than one page of decks is read in the right order, and whether decks without a bracket also come last, low to high, with an owner, a commander or colors | A list that holds another bracket fails with a message; a deck that moved between pages can show twice or not at all |
| `src/mtg_gateway/archidekt.py`: `search_decks`; `tests/test_overflow_sweep_browser.py`: `LONGUSER` | The longest username Archidekt allows. The gateway sends up to 120 characters | Nothing; a longer name finds no decks |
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
| `username_listing_hides_private` | Listing decks by username may leave out the owner's private decks; both ways can be tested |
| `category_create_duplicates`, `category_rename_leaves_cards`, `category_flags_ignored`, `premier_templates` | Switches for what Archidekt might do with categories; a test turns each on to see that the gateway notices |
| `_category_write` | A rename keeps the cards; a partial request and a name already used are refused |
| `timed` | The times on a copied deck and on its later changes |
| `owned_count` | A deck's `owned` number counts every printing of the card in the reader's collection |
| `_bad_record_tags`, `_bad_collection_enum` | A Binder entry's tags, condition and language are sent as numbers, and text is refused |
| `search_limit` | A search by bracket stops at 1,000 decks too, and its pages keep one order |
| `tag_creates`, `featured` | A member can't create a deck tag or set Archidekt's automatic cover (answered with 403) |
| `add_rows_lose_label` | A card added with a color tag and a mana value keeps them |

`tests/test_packages.py`: `test_a_new_package_saved_in_other_words_or_read_late_is_applied` also
guesses Archidekt's answer for a new package.

## Settled

Tried on Archidekt itself with test decks. Entries 1 to 3 were read back and compared by a test
run; entries 4 and 5 were tried by hand, and the date is the day the result was written down.
Entries 6 to 11 were made by the gateway's own code and read back:

1. **2026-10-05:** adding, removing and changing the quantity of a card, one card per request
   (`src/mtg_gateway/archidekt.py`: `modify_card`; `src/mtg_gateway/decks.py`: `build_payload`),
   creating a private deck, and copying the member's own deck into the backups folder.
2. **2026-10-05:** changing only a card's category, and choosing another commander.
3. **2026-10-05:** changing a deck's name and description, and setting and clearing its bracket.
4. **2026-10-13:** adding and removing a deck's collaborator, and making a new folder
   (`src/mtg_gateway/archidekt.py`: `add_deck_editor`, `remove_deck_editor`, `create_folder`).
5. **2026-10-19:** setting a custom mana value.
6. **2026-12-26:** marking a card as companion and showing its other face, taking a custom mana
   value off again, and putting a color tag on a card and taking it off
   (`src/mtg_gateway/decks.py`: `_printing_entries`).
7. **2026-12-26:** a new deck ignores the folder in the create request, so the gateway's own move
   is needed and works (`src/mtg_gateway/decks.py`: `_apply_create`). Moving a deck to a folder,
   deleting a deck and deleting an empty folder (`src/mtg_gateway/archidekt.py`: `mass_update`,
   `delete_deck`).
8. **2026-12-26:** changing a deck's format, and turning private and unlisted on and off, both at
   once included (`src/mtg_gateway/decks.py`: `propose_deck_details`).
9. **2026-12-26:** copying another person's public deck and a precon. Archidekt leaves a copy
   without the description, the bracket, the custom mana values and the back faces shown. It takes the
   description when it is sent afterwards (`src/mtg_gateway/decks.py`:
   `_apply_clone`, `_backup_copy`).
10. **2026-12-26:** searching decks the other way for each order. Archidekt lists decks without a
    bracket first when brackets go down, so the gateway asks for one bracket at a time; asked by name
    and format, each first page held only that bracket
    (`src/mtg_gateway/archidekt.py`: `_brackets_down`). The layout of a profile page (`find_user`)
    and of a deck's change log, which holds only the 100 newest changes (`deck_logs`, `log_entry`).
    Archidekt answers a second page with the same 100, so the page has no older or newer links.
11. **2026-12-26:** Binder tags, custom cards and what a copy keeps.
    - Adding a Binder entry, with its tag in the same request too, changing its quantity and
      removing it. Making, renaming, recoloring and deleting a Binder tag, up to 32 characters
      long: Archidekt calls its fields `tagname` and `tagcolor`. Putting a tag on two entries at
      once and taking it off. The answer to a Binder save never lists the tags, the listing does
      (`src/mtg_gateway/archidekt.py`: `collection_add`, `collection_set`, `collection_delete`;
      `src/mtg_gateway/archidekt_account.py`: `create_collection_tag`, `update_collection_tag`,
      `delete_collection_tag`).
    - Making, renaming, editing and deleting a custom card, one with two sides included, and adding,
      changing and removing it in a deck: count, category, color tag and mana value. A removed one
      leaves no row behind
      (`src/mtg_gateway/archidekt_account.py`: `create_custom_card`;
      `src/mtg_gateway/archidekt.py`: `CustomDeckCard`; `src/mtg_gateway/decks.py`:
      `custom_card_entry`). The change log names it (`src/mtg_gateway/archidekt.py`: `log_entry`).
    - Archidekt's copy leaves out custom cards and another person's color tags. The gateway puts the
      member's own custom cards back, two rows of one card included, and the color tags (126 of 126);
      the settings of a category that only a custom card uses come along. The bracket, the custom mana
      values, the back faces and the description are kept when they are sent right after the copy.
      A backup copy keeps the same except the description, where the gateway writes its own note;
      it doesn't read these back to compare
      (`src/mtg_gateway/decks.py`: `copy_marks`, `_mark_copy`, `_backup_customs`).
    - Decks by bracket, high to low, in the right order on pages 1 and 2 and across a change of bracket
      on page 14, on pages 1 and 2 with colors, and for an owner whose decks fit on one page
      (`src/mtg_gateway/archidekt.py`: `_brackets_down`).
