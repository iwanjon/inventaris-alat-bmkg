# Graph Report - backend  (2026-11-28)

## Corpus Check
- 177 files · ~66,515 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 6 file(s) not represented in the graph (top: .example 2, .ini 2, (none) 1)

## Summary
- 2048 nodes · 5531 edges · 88 communities (59 shown, 29 thin omitted)
- Extraction: 95% EXTRACTED · 5% INFERRED · 0% AMBIGUOUS · INFERRED: 251 edges (avg confidence: 0.9)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `921b581c`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- sqlalchemy
- sqlalchemy_orm
- handover_service.py
- borrow_service.py
- OfficerService
- reminder_service.py
- BorrowerService
- MaintenanceService
- schemas/borrow.py
- DashboardRepository
- test_serial_numbers.py
- Upt
- test_performance_fixes.py
- User
- stop_scheduler
- inventory_excel.py
- Api
- maintenance_service.py
- InventoryService
- borrow_extension_service.py
- success
- Session
- Session
- test_inventory.py
- BorrowRepository
- Session
- upload.py
- helpers.py
- day
- test_security.py
- activity_logs.py
- endpoints/auth.py
- test_master_data.py
- test_documents_and_reminders.py
- conftest.py
- seed.py
- .create_component
- schemas/return_.py
- UserService
- Return
- Session
- User
- documents.py
- scalar
- test_known_issues.py
- ActivityLogService
- asyncio
- return_repository.py
- ReturnService
- logging_config.py
- borrow_extensions.py
- UptService
- scheduler.py
- create_upt
- test_handover_and_maintenance.py
- mail.py
- user_service.py
- upload_signed_document
- test_auth_and_access.py
- config.py
- run_cleanup
- upload_signed_document
- security_headers.py
- BaseRepository
- compression.py
- schemas/inventory.py
- .update_item
- zz1a2b3c4d5e_add_transaction_numbering_snapshot_softdelete.py
- UserRepository
- u6v7w8x9y0z1_add_dihapuskan_and_item_history.py
- ._apply_conditions
- list_statuses
- upload_file
- bk1c2d3e4f5a_allow_new_return_after_rejection.py
- clear_all
- CLAUDE.md

## God Nodes (most connected - your core abstractions)
1. `User` - 146 edges
2. `success()` - 79 edges
3. `InventoryService` - 62 edges
4. `BorrowTransaction` - 48 edges
5. `BorrowService` - 44 edges
6. `scalar()` - 42 edges
7. `ReturnService` - 41 edges
8. `InventoryItem` - 35 edges
9. `Api` - 34 edges
10. `ActivityLogService` - 33 edges

## Surprising Connections (you probably didn't know these)
- `test_documents_summarise_items_without_serials()` --calls--> `_serial_rows()`  [EXTRACTED]
  tests/test_serial_numbers.py → app/core/documents.py
- `test_handover_document_keeps_the_quantity()` --calls--> `_handover_rows()`  [EXTRACTED]
  tests/test_serial_numbers.py → app/core/documents.py
- `test_s15_unexpected_import_error_is_hidden()` --uses--> `InventoryService`  [INFERRED]
  tests/test_security.py → app/services/inventory_service.py
- `_upt_exists()` --uses--> `Upt`  [INFERRED]
  seed.py → app/models/upt.py
- `seed_inventory_statuses()` --uses--> `InventoryStatus`  [INFERRED]
  seed.py → app/models/inventory_status.py

## Import Cycles
- None detected.

## Communities (88 total, 29 thin omitted)

### Community 0 - "sqlalchemy"
Cohesion: 0.03
Nodes (46): upgrade(), downgrade(), upgrade(), downgrade(), upgrade(), upgrade(), upgrade(), upgrade() (+38 more)

### Community 1 - "sqlalchemy_orm"
Cohesion: 0.07
Nodes (9): ActivityLog, BorrowDetail, BorrowDetailItem, HandoverItem, InventoryStatus, MaintenanceItem, RefreshToken, TransactionCounter (+1 more)

### Community 2 - "handover_service.py"
Cohesion: 0.05
Nodes (21): cancel_handover(), complete_handover(), create_handover(), delete_handover(), download_document(), get_handover(), list_handovers(), update_handover() (+13 more)

### Community 3 - "borrow_service.py"
Cohesion: 0.06
Nodes (21): BorrowStatus, ExtensionStatus, HandoverStatus, HistorySource, ItemStatus, ItemStatusId, ReturnStatus, lock_row() (+13 more)

### Community 4 - "OfficerService"
Cohesion: 0.07
Nodes (11): create_officer(), delete_officer(), get_officer(), list_officers(), update_officer(), OfficerRepository, RejectsNullFields, OfficerCreate (+3 more)

### Community 5 - "reminder_service.py"
Cohesion: 0.09
Nodes (17): BorrowTransaction, _build_item_rows(), _describe_notification(), _due_notification_type(), format_date_id(), get_active_admin_users(), _log_alert_activity(), prepare_alert_email_content() (+9 more)

### Community 6 - "BorrowerService"
Cohesion: 0.10
Nodes (11): bulk_delete_borrowers(), BulkDeleteRequest, create_borrower(), get_borrower(), list_borrowers(), update_borrower(), BorrowerCreate, BorrowerResponse (+3 more)

### Community 7 - "MaintenanceService"
Cohesion: 0.08
Nodes (11): Maintenance, _apply_filters(), MaintenanceRepository, MaintenanceResponse, MaintenanceService, _require_status(), _borrower_data(), _component_data() (+3 more)

### Community 8 - "schemas/borrow.py"
Cohesion: 0.13
Nodes (13): ApprovalUpdate, BorrowDetailCreate, BorrowDetailResponse, BorrowDetailUpdate, BorrowerBrief, BorrowTransactionCreate, BorrowTransactionListResponse, BorrowTransactionUpdate (+5 more)

### Community 9 - "DashboardRepository"
Cohesion: 0.09
Nodes (4): get_charts(), get_summary(), DashboardRepository, DashboardService

### Community 10 - "test_serial_numbers.py"
Cohesion: 0.12
Nodes (32): alembic(), body(), cable(), edit(), import_sheet(), saved(), serials(), test_add_items_to_a_unit_with_serials_needs_numbers() (+24 more)

### Community 12 - "test_performance_fixes.py"
Cohesion: 0.10
Nodes (16): _inventory_costs(), _overdue(), _picture(), _statements(), test_perf01_waiting_requests_hold_no_connection(), scenario(), request(), test_perf02_emails_are_sent_a_few_at_a_time() (+8 more)

### Community 13 - "User"
Cohesion: 0.18
Nodes (7): delete_return(), _claims_from_token(), get_current_user(), get_current_user_optional(), _password_unchanged(), _user_from_claims(), User

### Community 14 - "stop_scheduler"
Cohesion: 0.14
Nodes (7): stop_scheduler(), health_check(), _ping_database(), shutdown_event(), startup_event(), test_perf13_cleanup_runs_even_without_email(), scenario()

### Community 15 - "inventory_excel.py"
Cohesion: 0.06
Nodes (19): _add_list_validation(), build_template(), _check_serial_numbers(), _check_without_serial(), _clean_label(), _duplicates_text(), _find_serial_start_row(), ImportFileError (+11 more)

### Community 17 - "maintenance_service.py"
Cohesion: 0.10
Nodes (15): create_maintenance(), get_maintenance(), get_maintenance_snapshot(), list_maintenance(), update_maintenance(), MaintenanceStatus, ComponentBrief, MaintenanceCreate (+7 more)

### Community 18 - "InventoryService"
Cohesion: 0.11
Nodes (16): add_items(), create_component(), delete_component(), delete_item(), download_template(), get_component(), get_item_history(), import_components() (+8 more)

### Community 19 - "borrow_extension_service.py"
Cohesion: 0.21
Nodes (4): BorrowExtension, BorrowExtensionCreate, BorrowExtensionResponse, BorrowExtensionService

### Community 20 - "success"
Cohesion: 0.08
Nodes (13): list_transactions(), download_document(), get_return(), get_return_snapshot(), list_returns(), reject_return(), verify_return(), parse_optional_date() (+5 more)

### Community 21 - "Session"
Cohesion: 0.13
Nodes (5): BorrowTransactionResponse, BorrowService, _iter_detail_items(), _selected_item_ids(), _with_reason()

### Community 22 - "Session"
Cohesion: 0.10
Nodes (4): ComponentResponse, _fit(), _insert_items(), InventoryService

### Community 23 - "test_inventory.py"
Cohesion: 0.10
Nodes (15): active_items(), counts(), _filled_template(), _image(), test_component_required_fields_cannot_be_null(), test_downloaded_template_can_be_imported(), test_import_reports_bad_sheets_and_keeps_good_ones(), test_increase_quantity_requires_serials_and_saves_nothing_on_error() (+7 more)

### Community 26 - "upload.py"
Cohesion: 0.17
Nodes (10): compress_image(), _downscale(), _encode(), _get_ext(), _has_transparency(), inspect_image(), _public_url(), read_limited() (+2 more)

### Community 27 - "helpers.py"
Cohesion: 0.18
Nodes (13): captured_sql(), selects(), _create_activity(), test_perf02_reminder_reads_do_not_grow_with_borrows(), reads(), _query_counts(), test_p1_list_queries_do_not_grow_with_data(), test_p1_simple_lookups_stay_cheap() (+5 more)

### Community 28 - "day"
Cohesion: 0.11
Nodes (14): day(), statuses(), test_approval_reason_is_logged(), test_borrow_and_return_flow(), test_edit_pending_borrow_swaps_items(), test_extension_flow(), test_finished_borrow_keeps_old_names(), test_invalid_borrow_requests() (+6 more)

### Community 29 - "test_security.py"
Cohesion: 0.10
Nodes (30): clear_data(), import_file(), log_in(), me(), pending_borrow(), picture(), refresh(), test_old_session_is_only_a_visitor_on_public_pages() (+22 more)

### Community 30 - "activity_logs.py"
Cohesion: 0.09
Nodes (7): get_log(), list_logs(), _parse_filter_datetime(), _serialize_log(), ActivityLogRepository, ActivityLogResponse, UserBrief

### Community 31 - "endpoints/auth.py"
Cohesion: 0.06
Nodes (21): _get_client_ip(), get_me(), login(), _login_and_record(), login_json(), logout(), refresh_token(), verify_current_password() (+13 more)

### Community 33 - "test_master_data.py"
Cohesion: 0.13
Nodes (13): query(), scalar(), _logs_after(), names(), test_borrower_search_respects_the_type_filter(), test_edits_are_logged_with_the_acting_admin(), test_failed_actions_are_not_logged(), test_officer_filters_can_be_combined() (+5 more)

### Community 34 - "test_documents_and_reminders.py"
Cohesion: 0.11
Nodes (16): exclusive_lock(), _overdue_borrow(), _record_with_document(), _stored(), test_deleting_a_record_removes_its_document(), test_document_survives_when_saving_fails(), test_due_scan_sends_once_per_day(), test_failed_email_is_recorded() (+8 more)

### Community 35 - "conftest.py"
Cohesion: 0.12
Nodes (8): api(), client(), database_schema(), db(), Mailbox, mailbox(), _read_test_env(), _require_safe_database()

### Community 36 - "seed.py"
Cohesion: 0.14
Nodes (11): hash_password(), Role, main(), seed_admin_user(), _seed_by_id(), seed_inventory_statuses(), seed_roles(), seed_upts() (+3 more)

### Community 37 - ".create_component"
Cohesion: 0.20
Nodes (5): clean_serial(), reject_duplicate_serials(), require_no_serials(), require_quantity_within_limit(), require_serials()

### Community 38 - "schemas/return_.py"
Cohesion: 0.13
Nodes (7): update_return(), ReturnDetailCreate, ReturnDetailItemCreate, ReturnDetailItemResponse, ReturnDetailResponse, ReturnListResponse, ReturnUpdate

### Community 41 - "Session"
Cohesion: 0.12
Nodes (8): approve_transaction(), bulk_delete_transactions(), cancel_transaction(), download_document(), get_transaction(), get_transaction_snapshot(), reject_transaction(), update_transaction()

### Community 42 - "User"
Cohesion: 0.14
Nodes (5): create_user(), delete_user(), get_user(), list_users(), update_user()

### Community 43 - "documents.py"
Cohesion: 0.09
Nodes (22): _article(), BASTPDF, _borrow_rows(), _borrower_dict(), _component_columns(), _draw_attachment(), _format_date_id(), generate_borrow_document() (+14 more)

### Community 45 - "scalar"
Cohesion: 0.13
Nodes (11): run_together(), holders(), test_approve_and_reject_cannot_both_happen(), test_borrow_handover_and_maintenance_compete_for_one_item(), test_duplicate_master_data_is_rejected_cleanly(), test_first_transactions_of_the_day_get_unique_numbers(), test_handover_completes_once(), test_one_item_can_only_be_borrowed_once() (+3 more)

### Community 46 - "test_known_issues.py"
Cohesion: 0.27
Nodes (16): known_bug(), rejected(), test_borrow_with_pending_return_cannot_be_cancelled(), test_deleted_item_cannot_be_restored_by_status_change(), test_deleted_officer_cannot_be_used(), test_deleting_a_borrow_removes_its_document(), test_editing_a_return_to_a_late_date_needs_a_reason(), test_extension_of_returned_borrow_cannot_be_approved() (+8 more)

### Community 47 - "ActivityLogService"
Cohesion: 0.16
Nodes (5): get_handover_snapshot(), Borrower, BorrowerRepository, ActivityLogService, TransactionSnapshotService

### Community 48 - "asyncio"
Cohesion: 0.11
Nodes (10): get_email_reminder_status(), list_email_logs_endpoint(), _mask_password(), send_transaction_alert_endpoint(), _serialize_email_log(), test_smtp_endpoint(), TestSmtpRequest, trigger_due_check_endpoint() (+2 more)

### Community 49 - "return_repository.py"
Cohesion: 0.16
Nodes (4): BorrowerType, ReturnDetailItem, ReturnDetail, ReturnRepository

### Community 51 - "logging_config.py"
Cohesion: 0.11
Nodes (9): _content_extension(), discard_if_rejected(), read_signed_document(), receive_signed_document(), store_signed_document(), get_logger(), setup_logging(), delete_upload() (+1 more)

### Community 52 - "borrow_extensions.py"
Cohesion: 0.19
Nodes (4): approve_extension(), list_extensions(), reject_extension(), request_extension()

### Community 53 - "UptService"
Cohesion: 0.41
Nodes (3): UptResponse, _describe(), UptService

### Community 54 - "scheduler.py"
Cohesion: 0.13
Nodes (11): _request_queue(), _add_cleanup_job(), _add_reminder_job(), _run_cleanup(), _run_daily_due_reminders(), scheduled_cleanup_job(), scheduled_daily_due_reminder_job(), start_scheduler() (+3 more)

### Community 55 - "create_upt"
Cohesion: 0.13
Nodes (7): create_upt(), delete_upt(), get_upt(), list_upts(), update_upt(), UptCreate, UptUpdate

### Community 56 - "test_handover_and_maintenance.py"
Cohesion: 0.18
Nodes (7): statuses(), test_cancel_or_delete_draft_releases_items(), test_handover_flow_reduces_quantity(), test_maintenance_complete_makes_items_available(), test_maintenance_items_must_belong_to_the_unit(), test_maintenance_rejects_invalid_status_on_create(), test_unit_status_is_the_same_on_screen_and_in_database()

### Community 57 - "mail.py"
Cohesion: 0.19
Nodes (3): send_email_async(), database_exception_handler(), unhandled_exception_handler()

### Community 60 - "test_auth_and_access.py"
Cohesion: 0.13
Nodes (6): execute(), test_anonymous_access_matches_the_agreed_list(), test_expired_refresh_token_is_rejected(), test_expires_in_follows_the_configuration(), test_login_rejects_wrong_credentials(), test_email_log_details_are_valid_json()

### Community 61 - "config.py"
Cohesion: 0.18
Nodes (5): Settings, Config, save_thumbnail(), thumbnail_path(), make_missing_thumbnails()

### Community 62 - "run_cleanup"
Cohesion: 0.27
Nodes (7): delete_dead_refresh_tokens(), _delete_in_batches(), delete_old_logs(), run_cleanup(), _old_rows(), test_perf13_dead_tokens_are_removed_and_logs_kept_by_default(), test_perf13_old_logs_are_removed_when_a_period_is_set()

### Community 64 - "security_headers.py"
Cohesion: 0.29
Nodes (3): security_headers(), SecurityHeadersMiddleware, send_with_headers()

### Community 65 - "BaseRepository"
Cohesion: 0.07
Nodes (5): InventoryComponent, Officer, BaseRepository, _apply_filters(), InventoryComponentRepository

### Community 67 - "schemas/inventory.py"
Cohesion: 0.17
Nodes (5): AddItemsRequest, ComponentBrief, ComponentCreate, ItemListResponse, ItemSerialUpdate

### Community 68 - ".update_item"
Cohesion: 0.27
Nodes (3): InventoryItem, ItemResponse, _status_name()

### Community 70 - "zz1a2b3c4d5e_add_transaction_numbering_snapshot_softdelete.py"
Cohesion: 0.80
Nodes (4): downgrade(), _has_column(), _has_table(), upgrade()

### Community 76 - "bk1c2d3e4f5a_allow_new_return_after_rejection.py"
Cohesion: 0.83
Nodes (3): downgrade(), _indexes_on_borrow_id(), upgrade()

### Community 77 - "clear_all"
Cohesion: 0.50
Nodes (3): clear_all(), confirm_database(), main()

## Knowledge Gaps
- **29 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `User` connect `User` to `sqlalchemy_orm`, `handover_service.py`, `borrow_service.py`, `OfficerService`, `reminder_service.py`, `BorrowerService`, `MaintenanceService`, `maintenance_service.py`, `InventoryService`, `borrow_extension_service.py`, `success`, `Session`, `BorrowRepository`, `Session`, `activity_logs.py`, `endpoints/auth.py`, `conftest.py`, `seed.py`, `schemas/return_.py`, `UserService`, `Session`, `User`, `.get_transactions`, `asyncio`, `ReturnService`, `borrow_extensions.py`, `create_upt`, `upload_signed_document`, `upload_signed_document`, `BaseRepository`, `UserRepository`, `._apply_conditions`, `upload_file`, `clear_all`?**
  _High betweenness centrality (0.187) - this node is a cross-community bridge._
- **Are the 29 inferred relationships involving `User` (e.g. with `get_log()` and `list_logs()`) actually correct?**
  _`User` has 29 INFERRED edges - model-reasoned connections that need verification._
- **Should `sqlalchemy` be split into smaller, more focused modules?**
  _Cohesion score 0.027871148459383755 - nodes in this community are weakly interconnected._
- **Why does `InventoryService` connect `Session` to `BaseRepository`, `schemas/inventory.py`, `.update_item`, `.create_component`, `borrow_service.py`, `MaintenanceService`, `test_known_issues.py`, `inventory_excel.py`, `maintenance_service.py`, `InventoryService`, `ReturnService`, `test_handover_and_maintenance.py`, `Session`, `test_security.py`?**
  _High betweenness centrality (0.063) - this node is a cross-community bridge._
- **Are the 4 inferred relationships involving `InventoryService` (e.g. with `InventoryComponentRepository` and `MaintenanceService`) actually correct?**
  _`InventoryService` has 4 INFERRED edges - model-reasoned connections that need verification._
- **Should `sqlalchemy_orm` be split into smaller, more focused modules?**
  _Cohesion score 0.06680080482897384 - nodes in this community are weakly interconnected._
- **Why does `Api` connect `Api` to `conftest.py`, `scalar`?**
  _High betweenness centrality (0.047) - this node is a cross-community bridge._