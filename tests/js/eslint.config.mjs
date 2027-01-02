import js from "@eslint/js";
import globals from "globals";

const own = ["MtgBox", "MtgLayers", "MtgMenu", "MtgNative", "MtgText"];
const pages = ["MtgCardMenu", "MtgDropdowns", "MtgPrefs", "MtgPrintPick", "MtgSearchPanel", "ScanGeometry"];

const measured = ["all", "ask", "bad", "box", "drawn", "em", "line", "near", "one", "row", "wait", "words"];

export const judged = {
  "src/mtg_gateway/scan/static/scan.js": [
    "require-atomic-updates state.scanning",
    "require-atomic-updates status.textContent",
    "require-atomic-updates panel.textContent"
  ],
  "src/mtg_gateway/static/cards/printings-card.html": [
    "no-unused-vars oracleId"
  ],
  "src/mtg_gateway/static/deck.js": [
    "no-unused-vars phone",
    "no-unused-vars CUSTOM_LOCK"
  ],
  "src/mtg_gateway/static/feedback.js": [
    "no-unused-vars overlaps"
  ],
  "src/mtg_gateway/static/proposals.js": [
    "no-redeclare on"
  ],
  "src/mtg_gateway/static/search.js": [
    "no-unused-vars $$"
  ],
  "src/mtg_gateway/static/searchpanel.js": [
    "no-unused-vars folded"
  ],
  "src/mtg_gateway/static/topbar.js": [
    "no-unused-vars need"
  ],
  "tests/script_patterns.py": [
    "parse -"
  ],
  "tests/test_android_shell_rules.py": [
    "no-undef w",
    "no-undef widthShare"
  ],
  "tests/test_card_browser.py": [
    "no-undef approve",
    "no-undef reject"
  ],
  "tests/test_check_plants_browser.py": [
    "no-undef placeHolds",
    "no-undef wordsWidth",
    "no-undef hintFault"
  ],
  "tests/test_comment_check_plants.py": [
    "no-undef JS"
  ],
  "tests/test_deck_views_browser.py": [
    "no-undef __s",
    "no-undef __ev"
  ],
  "tests/test_fix_pass.py": [
    "no-undef app"
  ],
  "tests/test_kept_android_notifyservice_mainactivity.py": [
    "no-undef events",
    "no-undef tabs"
  ],
  "tests/test_kept_decks_folderview.py": [
    "parse -"
  ],
  "tests/test_kept_scan_3_browser.py": [
    "require-atomic-updates window.fetch"
  ],
  "tests/test_kept_scan_geometry_browser.py": [
    "no-undef __sheet",
    "no-undef __box"
  ],
  "tests/test_kept_searchpanel_select_browser.py": [
    "no-undef live",
    "no-undef was",
    "no-undef q",
    "no-undef white",
    "no-undef s",
    "no-undef b"
  ],
  "tests/test_kept_suggest_browser.py": [
    "parse -"
  ],
  "tests/test_kept_theme_5_browser.py": [
    "no-undef blocked"
  ],
  "tests/test_kept_watchlist_page_ui.py": [
    "parse -"
  ],
  "tests/test_member_words.py": [
    "no-undef s"
  ],
  "tests/test_nav_round2.py": [
    "no-undef barEnd",
    "no-undef pad"
  ],
  "tests/test_no_code_comments.py": [
    "parse /* eslint-disable no-var */"
  ],
  "tests/test_redesign_shell.py": [
    "no-undef app"
  ],
  "tests/test_scan_handoff_browser.py": [
    "no-undef APP_PHOTO",
    "no-undef url"
  ],
  "tests/test_site_checks_browser.py": [
    "no-undef BACK_PENDING_JS",
    "require-atomic-updates window.name",
    "no-undef STILL_JS",
    "no-undef BOX_RULES_JS",
    "no-undef atTitleLimit",
    "no-undef placeNameFault",
    "no-undef keepsOwnSize",
    "no-undef titleOf"
  ],
  "tests/test_text_fitter_browser.py": [
    "no-undef out"
  ],
  "tests/test_text_fitter_pages_browser.py": [
    "no-irregular-whitespace -"
  ],
  "tests/test_ui_popups_browser.py": [
    "no-undef n",
    "no-undef row"
  ],
  "tests/test_watchlist.py": [
    "no-undef card",
    "no-undef priceButton"
  ],
  "tests/test_word_list.py": [
    "parse -"
  ],
  "tests/ui_box_rules.js": [
    "no-undef FIELD_HINTS"
  ],
  "tests/ui_matrix.py": [
    "no-undef pictures",
    "no-undef boxButton",
    "no-undef lineHolds",
    "no-undef stacked",
    "no-undef hintFault"
  ],
  "tests/ui_popups.js": [
    "no-undef pictures",
    "no-undef boxButton",
    "no-undef SWITCHES",
    "no-undef lineHolds",
    "no-undef stacked",
    "require-atomic-updates b.scrollTop",
    "no-undef titleOf",
    "no-undef barName",
    "no-undef nameInPlace",
    "no-undef wordsWhole",
    "no-undef wordFillsTitle",
    "no-undef atTitleLimit",
    "no-undef placeNameFault",
    "no-undef keepsOwnSize",
    "no-undef hintFault",
    "no-undef barNameFaults",
    "require-atomic-updates own",
    "require-atomic-updates res.seen",
    "require-atomic-updates res.lost",
    "require-atomic-updates res.bars",
    "require-atomic-updates res.boxes",
    "require-atomic-updates res.dead"
  ]
};
export const toFix = {};

export default [
  { linterOptions: { noInlineConfig: true, reportUnusedDisableDirectives: "off" } },
  js.configs.recommended,
  {
    files: ["**"],
    languageOptions: {
      ecmaVersion: 2024,
      sourceType: "script",
      globals: { ...globals.browser, ...Object.fromEntries(own.map((name) => [name, "readonly"])) },
    },
    rules: {
      "no-empty": ["error", { allowEmptyCatch: true }],
      "no-unused-vars": ["error", { args: "none", caughtErrors: "none" }],
      "no-useless-assignment": "off",
      "no-useless-escape": "off",
      "require-atomic-updates": "error",
    },
  },
  {
    files: ["**/scan-art.js.js", "**/scan_art_harness.js.js", "**/test_owed_reject_js.py.js",
      "**/test_kept_android_notifyservice_mainactivity.py.js", "**/test_kept_scan_4_browser.py.js"],
    languageOptions: { globals: globals.node },
  },
  {
    files: ["*/tests/**"],
    languageOptions: { globals: Object.fromEntries(pages.map((name) => [name, "readonly"])) },
    rules: { "no-unused-vars": "off" },
  },
  {
    files: ["**/test_round8_g3_*_browser.py*.js"],
    languageOptions: { globals: Object.fromEntries(measured.map((name) => [name, "readonly"])) },
  },
];
