import js from "@eslint/js";
import globals from "globals";

const own = ["MtgBox", "MtgLayers", "MtgMenu", "MtgNative", "MtgText"];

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
  "src/mtg_gateway/static/decksettings.js": [
    "no-unused-vars now"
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
    "no-unused-vars need",
    "no-unused-vars t",
    "no-empty -"
  ],
  "tests/test_android_shell_rules.py": [
    "no-undef w",
    "no-undef widthShare"
  ],
  "tests/test_card_browser.py": [
    "no-undef approve",
    "no-undef reject"
  ],
  "tests/test_deck_views_browser.py": [
    "no-undef __s",
    "no-undef __ev"
  ],
  "tests/test_fix_pass.py": [
    "no-undef app",
    "no-undef CM",
    "no-undef items"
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
    "require-atomic-updates window.name"
  ],
  "tests/test_watchlist.py": [
    "no-undef card",
    "no-undef priceButton"
  ],
  "tests/test_word_list.py": [
    "parse -"
  ]
};
export const toFix = {
  "src/mtg_gateway/scan/static/scan.js": [
    "require-atomic-updates ta.value",
    "require-atomic-updates state.dirty",
    "require-atomic-updates state.sessionId",
    "require-atomic-updates state.sessionName"
  ]
};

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
    files: ["**/scan-art.js.js", "**/scan_art_harness.js.js", "**/test_owed_reject_js.py.js"],
    languageOptions: { globals: globals.node },
  },
  { files: ["*/tests/**"], rules: { "no-unused-vars": "off" } },
];
