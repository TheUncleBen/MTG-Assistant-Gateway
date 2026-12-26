PRAGMA user_version=24;
BEGIN TRANSACTION;
CREATE TABLE account_prefs (
            sub TEXT NOT NULL,
            name TEXT NOT NULL,
            value_json TEXT NOT NULL,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY (sub, name)
        );
INSERT INTO "account_prefs" VALUES('member-1','deck_view','"stacks"',1798039900);
INSERT INTO "account_prefs" VALUES('admin-1','test-account_prefs-name-1','{"made_up": "account_prefs.value_json.1"}',4000000001);
CREATE TABLE archidekt_links (
    sub TEXT PRIMARY KEY,
    archidekt_username TEXT NOT NULL,
    archidekt_user_id TEXT,
    secret_enc TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    created_at INTEGER NOT NULL,
    refreshed_at INTEGER NOT NULL,
    last_used_at INTEGER
);
INSERT INTO "archidekt_links" VALUES('member-1','test-archidekt_links-archidekt_username-0','test-archidekt_links-archidekt_user_id-0','test-archidekt_links-secret_enc-0','active',4000000000,4000000000,4000000000);
INSERT INTO "archidekt_links" VALUES('admin-1','test-archidekt_links-archidekt_username-1','test-archidekt_links-archidekt_user_id-1','test-archidekt_links-secret_enc-1','active',4000000001,4000000001,4000000001);
CREATE TABLE assistant_modes (
            sub TEXT NOT NULL,
            assistant TEXT NOT NULL,
            mode TEXT,
            set_at INTEGER,
            first_seen_at INTEGER NOT NULL,
            opened_at INTEGER,
            PRIMARY KEY (sub, assistant)
        );
INSERT INTO "assistant_modes" VALUES('member-1','test-assistant_modes-assistant-0','test-assistant_modes-mode-0',4000000000,4000000000,4000000000);
INSERT INTO "assistant_modes" VALUES('admin-1','test-assistant_modes-assistant-1','test-assistant_modes-mode-1',4000000001,4000000001,4000000001);
CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at INTEGER NOT NULL,
    sub TEXT,
    client_id TEXT,
    event TEXT NOT NULL,
    detail_json TEXT
);
INSERT INTO "audit_log" VALUES(1,4000000000,'member-1','test-audit_log-client_id-0','test-audit_log-event-0','{"made_up": "audit_log.detail_json.0"}');
INSERT INTO "audit_log" VALUES(2,4000000001,'admin-1','test-audit_log-client_id-1','test-audit_log-event-1','{"made_up": "audit_log.detail_json.1"}');
CREATE TABLE auth_codes (
    code_hash TEXT PRIMARY KEY,
    client_id TEXT NOT NULL,
    data_json TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    used_family TEXT
);
INSERT INTO "auth_codes" VALUES('test-auth_codes-code_hash-0','test-auth_codes-client_id-0','{"made_up": "auth_codes.data_json.0"}',4000000000,'test-auth_codes-used_family-0');
INSERT INTO "auth_codes" VALUES('test-auth_codes-code_hash-1','test-auth_codes-client_id-1','{"made_up": "auth_codes.data_json.1"}',4000000001,'test-auth_codes-used_family-1');
CREATE TABLE backup_deletes (
            snapshot_id TEXT PRIMARY KEY,
            sub TEXT NOT NULL,
            archidekt_user_id TEXT,
            backup_deck_id TEXT NOT NULL,
            deck_id TEXT NOT NULL,
            proposal_id TEXT,
            due_at INTEGER NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            queued_at INTEGER NOT NULL,
            expect_json TEXT
        );
INSERT INTO "backup_deletes" VALUES('test-backup_deletes-snapshot_id-0','member-1','test-backup_deletes-archidekt_user_id-0','test-backup_deletes-backup_deck_id-0','test-backup_deletes-deck_id-0','test-backup_deletes-proposal_id-0',4000000000,4000000000,4000000000,'{"made_up": "backup_deletes.expect_json.0"}');
INSERT INTO "backup_deletes" VALUES('test-backup_deletes-snapshot_id-1','admin-1','test-backup_deletes-archidekt_user_id-1','test-backup_deletes-backup_deck_id-1','test-backup_deletes-deck_id-1','test-backup_deletes-proposal_id-1',4000000001,4000000001,4000000001,'{"made_up": "backup_deletes.expect_json.1"}');
CREATE TABLE binder_reads (
            sub TEXT PRIMARY KEY,
            seen_at INTEGER,
            read_at INTEGER,
            records INTEGER NOT NULL DEFAULT 0,
            complete INTEGER NOT NULL DEFAULT 0
        );
INSERT INTO "binder_reads" VALUES('member-1',4000000000,4000000000,1,1);
INSERT INTO "binder_reads" VALUES('admin-1',4000000001,4000000001,2,2);
CREATE TABLE binder_records (
            sub TEXT NOT NULL,
            rid INTEGER NOT NULL,
            scryfall_id TEXT NOT NULL DEFAULT '',
            name TEXT NOT NULL DEFAULT '',
            finish TEXT NOT NULL DEFAULT 'nonfoil',
            quantity INTEGER NOT NULL DEFAULT 0,
            row_json TEXT NOT NULL DEFAULT '{}',
            PRIMARY KEY (sub, rid)
        );
INSERT INTO "binder_records" VALUES('member-1',1,'','','nonfoil',1,'{}');
INSERT INTO "binder_records" VALUES('admin-1',2,'','','nonfoil',2,'{}');
CREATE TABLE browser_sessions (
    id_hash TEXT PRIMARY KEY,
    sub TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);
INSERT INTO "browser_sessions" VALUES('test-browser_sessions-id_hash-0','member-1',4000000000,4000000000);
INSERT INTO "browser_sessions" VALUES('test-browser_sessions-id_hash-1','admin-1',4000000001,4000000001);
CREATE TABLE card_models (
            card_key TEXT NOT NULL,
            name TEXT NOT NULL,
            model_json TEXT NOT NULL CHECK (length(CAST(model_json AS BLOB)) <= 4096),
            sim_version TEXT,
            oracle_hash TEXT,
            added_by TEXT NOT NULL,
            added_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY (card_key, added_by)
        );
INSERT INTO "card_models" VALUES('sol-ring','Sol Ring','{"note": "mana rock"}',NULL,NULL,'member-1',4000000000,4000000000);
INSERT INTO "card_models" VALUES('test-card_models-card_key-1','test-card_models-name-1','{"made_up": "card_models.model_json.1"}','test-card_models-sim_version-1','test-card_models-oracle_hash-1','test-card_models-added_by-1',4000000001,4000000001);
CREATE TABLE cimd_clients (
    client_id TEXT PRIMARY KEY,
    info_json TEXT NOT NULL,
    fetched_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
, signed_in_at INTEGER);
INSERT INTO "cimd_clients" VALUES('test-cimd_clients-client_id-0','{"made_up": "cimd_clients.info_json.0"}',4000000000,4000000000,4000000000);
INSERT INTO "cimd_clients" VALUES('test-cimd_clients-client_id-1','{"made_up": "cimd_clients.info_json.1"}',4000000001,4000000001,4000000001);
CREATE TABLE deck_covers (
            deck_id TEXT PRIMARY KEY,
            scryfall_uid TEXT NOT NULL,
            card_name TEXT NOT NULL DEFAULT '',
            updated_at INTEGER NOT NULL
        , owner_sub TEXT);
INSERT INTO "deck_covers" VALUES('test-deck_covers-deck_id-0','test-deck_covers-scryfall_uid-0','',4000000000,'member-1');
INSERT INTO "deck_covers" VALUES('test-deck_covers-deck_id-1','test-deck_covers-scryfall_uid-1','',4000000001,'admin-1');
CREATE TABLE deck_values (
            sub TEXT NOT NULL,
            deck_id TEXT NOT NULL,
            day TEXT NOT NULL,
            usd REAL,
            eur REAL,
            cards INTEGER NOT NULL DEFAULT 0,
            priced INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (sub, deck_id, day)
        );
INSERT INTO "deck_values" VALUES('member-1','test-deck_values-deck_id-0','test-deck_values-day-0',1.0,1.0,1,1);
INSERT INTO "deck_values" VALUES('admin-1','test-deck_values-deck_id-1','test-deck_values-day-1',2.0,2.0,2,2);
CREATE TABLE gateway_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sub TEXT NOT NULL,
            event TEXT NOT NULL,
            title TEXT NOT NULL,
            message TEXT NOT NULL,
            path TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            seen_at INTEGER
        , kind TEXT NOT NULL DEFAULT '', subject TEXT NOT NULL DEFAULT '', read_at INTEGER, dismissed_at INTEGER, ukey TEXT);
INSERT INTO "gateway_alerts" VALUES(1,'member-1','price','Price alert','Sol Ring went down','/watchlist',1798039900,NULL,'price','',NULL,NULL,NULL);
INSERT INTO "gateway_alerts" VALUES(2,'admin-1','test-gateway_alerts-event-1','test-gateway_alerts-title-1','test-gateway_alerts-message-1','test-gateway_alerts-path-1',4000000001,4000000001,'','',4000000001,4000000001,'test-gateway_alerts-ukey-1');
CREATE TABLE idp_grants (
                holder TEXT PRIMARY KEY,
                sub TEXT NOT NULL,
                refresh_enc TEXT NOT NULL DEFAULT '',
                access_enc TEXT NOT NULL DEFAULT '',
                access_expires_at INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL,
                checked_at INTEGER
            );
INSERT INTO "idp_grants" VALUES('test-idp_grants-holder-0','member-1','','',4000000000,4000000000,4000000000);
INSERT INTO "idp_grants" VALUES('test-idp_grants-holder-1','admin-1','','',4000000001,4000000001,4000000001);
CREATE TABLE job_runs (
            name TEXT PRIMARY KEY,
            day TEXT NOT NULL,
            at INTEGER NOT NULL,
            detail_json TEXT
        );
INSERT INTO "job_runs" VALUES('test-job_runs-name-0','test-job_runs-day-0',4000000000,'{"made_up": "job_runs.detail_json.0"}');
INSERT INTO "job_runs" VALUES('test-job_runs-name-1','test-job_runs-day-1',4000000001,'{"made_up": "job_runs.detail_json.1"}');
CREATE TABLE list_cards (
            sub TEXT NOT NULL,
            scryfall_id TEXT NOT NULL,
            finish TEXT NOT NULL DEFAULT 'nonfoil',
            name TEXT NOT NULL DEFAULT '',
            list_name TEXT NOT NULL,
            added_at INTEGER NOT NULL,
            PRIMARY KEY (sub, scryfall_id, finish)
        );
INSERT INTO "list_cards" VALUES('member-1','test-list_cards-scryfall_id-0','nonfoil','','test-list_cards-list_name-0',4000000000);
INSERT INTO "list_cards" VALUES('admin-1','test-list_cards-scryfall_id-1','nonfoil','','test-list_cards-list_name-1',4000000001);
CREATE TABLE login_sessions (
    id TEXT PRIMARY KEY,
    client_id TEXT NOT NULL,
    params_json TEXT NOT NULL,
    oidc_nonce TEXT NOT NULL,
    oidc_code_verifier TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    binding_hash TEXT
, source_hash TEXT);
INSERT INTO "login_sessions" VALUES('test-login_sessions-id-0','test-login_sessions-client_id-0','{"made_up": "login_sessions.params_json.0"}','test-login_sessions-oidc_nonce-0','test-login_sessions-oidc_code_verifier-0',4000000000,'test-login_sessions-binding_hash-0','test-login_sessions-source_hash-0');
INSERT INTO "login_sessions" VALUES('test-login_sessions-id-1','test-login_sessions-client_id-1','{"made_up": "login_sessions.params_json.1"}','test-login_sessions-oidc_nonce-1','test-login_sessions-oidc_code_verifier-1',4000000001,'test-login_sessions-binding_hash-1','test-login_sessions-source_hash-1');
CREATE TABLE metrics (
            day TEXT NOT NULL,
            sub TEXT NOT NULL DEFAULT '',
            kind TEXT NOT NULL,
            name TEXT NOT NULL,
            n INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (day, sub, kind, name)
        );
INSERT INTO "metrics" VALUES('test-metrics-day-0','member-1','test-metrics-kind-0','test-metrics-name-0',1);
INSERT INTO "metrics" VALUES('test-metrics-day-1','admin-1','test-metrics-kind-1','test-metrics-name-1',2);
CREATE TABLE notify_prefs (
            sub TEXT PRIMARY KEY,
            ntfy_on INTEGER NOT NULL DEFAULT 0,
            ntfy_topic TEXT UNIQUE,
            on_proposals INTEGER NOT NULL DEFAULT 1,
            on_reports INTEGER NOT NULL DEFAULT 1,
            on_prices INTEGER NOT NULL DEFAULT 1,
            summary_every TEXT NOT NULL DEFAULT 'off',
            summary_sent_day TEXT,
            updated_at INTEGER NOT NULL
        );
INSERT INTO "notify_prefs" VALUES('member-1',1,'test-notify_prefs-ntfy_topic-0',1,4000000000,1,'off','test-notify_prefs-summary_sent_day-0',4000000000);
INSERT INTO "notify_prefs" VALUES('admin-1',2,'test-notify_prefs-ntfy_topic-1',2,4000000001,2,'off','test-notify_prefs-summary_sent_day-1',4000000001);
CREATE TABLE oauth_clients (
    client_id TEXT PRIMARY KEY,
    info_json TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
INSERT INTO "oauth_clients" VALUES('test-oauth_clients-client_id-0','{"made_up": "oauth_clients.info_json.0"}',4000000000);
INSERT INTO "oauth_clients" VALUES('test-oauth_clients-client_id-1','{"made_up": "oauth_clients.info_json.1"}',4000000001);
CREATE TABLE owned_decks (
            sub TEXT NOT NULL,
            deck_id TEXT NOT NULL,
            deck_name TEXT NOT NULL DEFAULT '',
            cards_json TEXT NOT NULL DEFAULT '[]',
            read_at INTEGER NOT NULL,
            PRIMARY KEY (sub, deck_id)
        );
INSERT INTO "owned_decks" VALUES('member-1','test-owned_decks-deck_id-0','','[]',4000000000);
INSERT INTO "owned_decks" VALUES('admin-1','test-owned_decks-deck_id-1','','[]',4000000001);
CREATE TABLE price_points (
            scryfall_id TEXT NOT NULL,
            day TEXT NOT NULL,
            usd REAL,
            usd_foil REAL,
            usd_etched REAL,
            eur REAL,
            eur_foil REAL,
            PRIMARY KEY (scryfall_id, day)
        );
INSERT INTO "price_points" VALUES('test-price_points-scryfall_id-0','test-price_points-day-0',1.0,1.0,1.0,1.0,1.0);
INSERT INTO "price_points" VALUES('test-price_points-scryfall_id-1','test-price_points-day-1',2.0,2.0,2.0,2.0,2.0);
CREATE TABLE proposal_links (
            proposal_id TEXT NOT NULL REFERENCES proposals(id) ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK (kind IN ('depends_on', 'replaces')),
            other_id TEXT NOT NULL REFERENCES proposals(id) ON DELETE CASCADE,
            created_at INTEGER NOT NULL,
            PRIMARY KEY (proposal_id, kind, other_id)
        );
INSERT INTO "proposal_links" VALUES('test-proposals-id-0','depends_on','test-proposals-id-0',4000000000);
INSERT INTO "proposal_links" VALUES('test-proposals-id-1','depends_on','test-proposals-id-1',4000000001);
CREATE TABLE proposal_versions (
            proposal_id TEXT NOT NULL REFERENCES proposals(id) ON DELETE CASCADE,
            version INTEGER NOT NULL,
            changes_json TEXT NOT NULL,
            rows_json TEXT,
            diff_text TEXT NOT NULL,
            made_by_client TEXT,
            made_at INTEGER NOT NULL,
            what_changed TEXT,
            PRIMARY KEY (proposal_id, version)
        );
INSERT INTO "proposal_versions" VALUES('test-proposals-id-0',1,'{"made_up": "proposal_versions.changes_json.0"}','{"made_up": "proposal_versions.rows_json.0"}','test-proposal_versions-diff_text-0','test-proposal_versions-made_by_client-0',4000000000,'test-proposal_versions-what_changed-0');
INSERT INTO "proposal_versions" VALUES('test-proposals-id-1',2,'{"made_up": "proposal_versions.changes_json.1"}','{"made_up": "proposal_versions.rows_json.1"}','test-proposal_versions-diff_text-1','test-proposal_versions-made_by_client-1',4000000001,'test-proposal_versions-what_changed-1');
CREATE TABLE proposals (
    id TEXT PRIMARY KEY,
    owner_sub TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'edit',
    deck_id TEXT NOT NULL,
    deck_name TEXT,
    baseline_fingerprint TEXT NOT NULL,
    changes_json TEXT NOT NULL,
    diff_text TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending',
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    applied_at INTEGER,
    snapshot_id TEXT,
    result_json TEXT,
    created_by_client TEXT
, rows_json TEXT, version INTEGER NOT NULL DEFAULT 1, amended_at INTEGER, amended_by_client TEXT, version_note TEXT, status TEXT, status_reason TEXT, status_at INTEGER, board_no INTEGER, archidekt_user_id TEXT, risk TEXT, card_seqs TEXT, deck_after_json TEXT);
INSERT INTO "proposals" VALUES('test-proposals-id-0','member-1','edit','test-proposals-deck_id-0','test-proposals-deck_name-0','test-proposals-baseline_fingerprint-0','{"made_up": "proposals.changes_json.0"}','test-proposals-diff_text-0','pending',4000000000,4000000000,4000000000,'test-proposals-snapshot_id-0','{"made_up": "proposals.result_json.0"}','test-proposals-created_by_client-0','{"made_up": "proposals.rows_json.0"}',1,4000000000,'test-proposals-amended_by_client-0','test-proposals-version_note-0','test-proposals-status-0','test-proposals-status_reason-0',4000000000,1,'test-proposals-archidekt_user_id-0','test-proposals-risk-0','test-proposals-card_seqs-0','{"made_up": "proposals.deck_after_json.0"}');
INSERT INTO "proposals" VALUES('test-proposals-id-1','admin-1','edit','test-proposals-deck_id-1','test-proposals-deck_name-1','test-proposals-baseline_fingerprint-1','{"made_up": "proposals.changes_json.1"}','test-proposals-diff_text-1','pending',4000000001,4000000001,4000000001,'test-proposals-snapshot_id-1','{"made_up": "proposals.result_json.1"}','test-proposals-created_by_client-1','{"made_up": "proposals.rows_json.1"}',2,4000000001,'test-proposals-amended_by_client-1','test-proposals-version_note-1','test-proposals-status-1','test-proposals-status_reason-1',4000000001,2,'test-proposals-archidekt_user_id-1','test-proposals-risk-1','test-proposals-card_seqs-1','{"made_up": "proposals.deck_after_json.1"}');
CREATE TABLE session_ends (
            id_hash TEXT PRIMARY KEY,
            reason TEXT NOT NULL,
            ended_at INTEGER NOT NULL
        );
INSERT INTO "session_ends" VALUES('test-session_ends-id_hash-0','test-session_ends-reason-0',4000000000);
INSERT INTO "session_ends" VALUES('test-session_ends-id_hash-1','test-session_ends-reason-1',4000000001);
CREATE TABLE settings (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL,
            updated_at INTEGER NOT NULL,
            updated_by TEXT
        );
INSERT INTO "settings" VALUES('auto_apply_max_rows','7',1798039900,'admin-1');
INSERT INTO "settings" VALUES('proposal_expiry_days','3',1798039900,'admin-1');
CREATE TABLE snapshots (
    id TEXT PRIMARY KEY,
    owner_sub TEXT NOT NULL,
    deck_id TEXT NOT NULL,
    proposal_id TEXT,
    taken_at INTEGER NOT NULL,
    fingerprint TEXT NOT NULL,
    deck_json TEXT NOT NULL
, backup_deck_id TEXT, backup_url TEXT, deck_name TEXT, card_count INTEGER, deck_owner_id TEXT, archidekt_user_id TEXT);
INSERT INTO "snapshots" VALUES('test-snapshots-id-0','member-1','test-snapshots-deck_id-0','test-snapshots-proposal_id-0',4000000000,'test-snapshots-fingerprint-0','{"made_up": "snapshots.deck_json.0"}','test-snapshots-backup_deck_id-0','test-snapshots-backup_url-0','test-snapshots-deck_name-0',1,'test-snapshots-deck_owner_id-0','test-snapshots-archidekt_user_id-0');
INSERT INTO "snapshots" VALUES('test-snapshots-id-1','admin-1','test-snapshots-deck_id-1','test-snapshots-proposal_id-1',4000000001,'test-snapshots-fingerprint-1','{"made_up": "snapshots.deck_json.1"}','test-snapshots-backup_deck_id-1','test-snapshots-backup_url-1','test-snapshots-deck_name-1',2,'test-snapshots-deck_owner_id-1','test-snapshots-archidekt_user_id-1');
CREATE TABLE tokens (
    token_hash TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('access', 'refresh')),
    client_id TEXT NOT NULL,
    sub TEXT NOT NULL,
    scopes_json TEXT NOT NULL,
    resource TEXT,
    family TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    auth_time INTEGER
);
INSERT INTO "tokens" VALUES('test-tokens-token_hash-0','access','test-tokens-client_id-0','member-1','{"made_up": "tokens.scopes_json.0"}','test-tokens-resource-0','test-tokens-family-0',4000000000,1,4000000000,4000000000);
INSERT INTO "tokens" VALUES('test-tokens-token_hash-1','access','test-tokens-client_id-1','admin-1','{"made_up": "tokens.scopes_json.1"}','test-tokens-resource-1','test-tokens-family-1',4000000001,2,4000000001,4000000001);
CREATE TABLE users (
    sub TEXT PRIMARY KEY,
    email TEXT,
    name TEXT,
    preferred_username TEXT,
    groups_json TEXT NOT NULL DEFAULT '[]',
    first_login_at INTEGER NOT NULL,
    last_login_at INTEGER NOT NULL
, disabled_at INTEGER, last_seen_at INTEGER, idp_issuer TEXT, approval_mode TEXT);
INSERT INTO "users" VALUES('member-1','member1@example.invalid','Test Member','member1','["THG-MTG-MCP-Users"]',1798039900,1798039900,NULL,1798039900,NULL,'semi');
INSERT INTO "users" VALUES('admin-1','admin1@example.invalid','Test Admin','admin1','["THG-MTG-MCP-Admins"]',1798039900,1798039900,NULL,1798039900,NULL,NULL);
CREATE TABLE watch_cards (
            id TEXT PRIMARY KEY,
            sub TEXT NOT NULL,
            name TEXT NOT NULL,
            set_code TEXT NOT NULL DEFAULT '',
            collector_number TEXT NOT NULL DEFAULT '',
            finish TEXT NOT NULL DEFAULT 'nonfoil',
            scryfall_id TEXT,
            alert_pct REAL,
            alert_above REAL,
            alert_below REAL,
            created_at INTEGER NOT NULL, oracle_id TEXT, cheapest_id TEXT, cheapest_set TEXT, cheapest_cn TEXT, list_name TEXT NOT NULL DEFAULT '', added_price REAL, added_currency TEXT, alert_drop_pct REAL, alert_rise_pct REAL, uses_defaults INTEGER NOT NULL DEFAULT 0,
            UNIQUE (sub, name, set_code, collector_number, finish)
        );
INSERT INTO "watch_cards" VALUES('test-watch_cards-id-0','member-1','test-watch_cards-name-0','','','nonfoil','test-watch_cards-scryfall_id-0',1.0,1.0,1.0,4000000000,'test-watch_cards-oracle_id-0','test-watch_cards-cheapest_id-0','test-watch_cards-cheapest_set-0','test-watch_cards-cheapest_cn-0','',1.0,'test-watch_cards-added_currency-0',1.0,1.0,4000000000);
INSERT INTO "watch_cards" VALUES('test-watch_cards-id-1','admin-1','test-watch_cards-name-1','','','nonfoil','test-watch_cards-scryfall_id-1',2.0,2.0,2.0,4000000001,'test-watch_cards-oracle_id-1','test-watch_cards-cheapest_id-1','test-watch_cards-cheapest_set-1','test-watch_cards-cheapest_cn-1','',2.0,'test-watch_cards-added_currency-1',2.0,2.0,4000000001);
CREATE TABLE watch_decks (
            sub TEXT NOT NULL,
            deck_id TEXT NOT NULL,
            deck_name TEXT NOT NULL DEFAULT '',
            cards_json TEXT NOT NULL DEFAULT '[]',
            refreshed_at INTEGER,
            created_at INTEGER NOT NULL,
            PRIMARY KEY (sub, deck_id)
        );
INSERT INTO "watch_decks" VALUES('member-1','test-watch_decks-deck_id-0','','[]',4000000000,4000000000);
INSERT INTO "watch_decks" VALUES('admin-1','test-watch_decks-deck_id-1','','[]',4000000001,4000000001);
CREATE TABLE watch_lists (
            sub TEXT NOT NULL,
            name TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            PRIMARY KEY (sub, name)
        );
INSERT INTO "watch_lists" VALUES('member-1','test-watch_lists-name-0',4000000000);
INSERT INTO "watch_lists" VALUES('admin-1','test-watch_lists-name-1',4000000001);
CREATE INDEX tokens_family ON tokens(family);
CREATE INDEX tokens_sub ON tokens(sub);
CREATE INDEX proposals_owner ON proposals(owner_sub);
CREATE INDEX snapshots_owner ON snapshots(owner_sub);
CREATE INDEX audit_log_sub ON audit_log(sub, id);
CREATE INDEX proposals_owner_state ON proposals(owner_sub, state, created_at);
CREATE INDEX audit_log_event ON audit_log(event, id);
CREATE INDEX audit_log_at ON audit_log(at);
CREATE INDEX browser_sessions_sub ON browser_sessions(sub);
CREATE INDEX browser_sessions_expires ON browser_sessions(expires_at);
CREATE INDEX tokens_expires ON tokens(expires_at);
CREATE INDEX snapshots_owner_taken ON snapshots(owner_sub, taken_at);
CREATE INDEX snapshots_owner_deck ON snapshots(owner_sub, deck_id, taken_at);
CREATE INDEX login_sessions_client ON login_sessions(client_id);
CREATE INDEX login_sessions_binding ON login_sessions(binding_hash);
CREATE INDEX deck_covers_owner ON deck_covers(owner_sub);
CREATE INDEX watch_cards_sub ON watch_cards(sub);
CREATE INDEX price_points_day ON price_points(day);
CREATE INDEX proposals_state_expires ON proposals(state, expires_at);
CREATE INDEX proposal_links_other ON proposal_links(other_id, kind);
CREATE INDEX backup_deletes_due ON backup_deletes(due_at);
CREATE INDEX backup_deletes_sub ON backup_deletes(sub);
CREATE INDEX idx_card_models_added_by ON card_models(added_by);
CREATE INDEX idp_grants_sub ON idp_grants(sub);
CREATE INDEX session_ends_at ON session_ends(ended_at);
CREATE INDEX gateway_alerts_sub ON gateway_alerts (sub, id);
CREATE INDEX list_cards_list ON list_cards (sub, list_name);
CREATE UNIQUE INDEX gateway_alerts_ukey ON gateway_alerts (sub, ukey) WHERE ukey IS NOT NULL;
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('gateway_alerts',2);
INSERT INTO "sqlite_sequence" VALUES('audit_log',2);
COMMIT;
