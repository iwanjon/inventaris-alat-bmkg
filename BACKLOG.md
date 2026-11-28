# Unfinished Work

Everything known to be unfixed or unfinished in Sistem Inventaris Alat BMKG, with a recommended
solution for each, as of 28 November 2026.

Nothing in sections A and B has been applied, because each one **changes how the app behaves**.
Tell me which IDs to do.

**How sure is each item?**

- **Tested**: reproduced by a test or a trial run.
- **Code**: seen by reading the code, not reproduced.
- **Knowledge**: based on general knowledge, not checked with a scanner.

This is not a guarantee that no other bugs exist. Only part of the frontend has been tested in a
browser.

**Effort:** S = under 2 hours, M = about half a day, L = a day or more (rough estimates).

---

## Summary

### A. Waiting for your approval

Listed in the order I recommend doing them.

| ID | Problem | Severity | Effort | Proof |
|---|---|---|---|---|
| [BUG-02](#bug-02) | A borrow can be cancelled while its return is pending | High | S | Tested |
| [BUG-01](#bug-01) | Held, transferred or deleted items can be made "Available" | High | S | Tested |
| [BUG-03](#bug-03) | Items of a deleted unit can be transferred or maintained | High | S | Tested |
| [FE-02](#fe-02) | Admin passwords can't be changed on screen | High | S | Code |
| [FE-03](#fe-03) | Some maintenance edits are silently thrown away | High | S | Code |
| [BUG-10](#bug-10) | Deleted officers can still be used | Medium | S | Tested |
| [BUG-04](#bug-04) | Extensions can be approved after the items are returned | Medium | S | Tested |
| [BUG-12](#bug-12) | Times mix UTC and local time | Medium | L | Tested |
| [FE-12](#fe-12) | A short network problem can log the user out | Medium | S | Code |
| [BUG-08](#bug-08) | Maintenance can end before it starts | Low | S | Tested |
| [BUG-09](#bug-09) | A return can be edited to late without a reason | Low | S | Tested |
| [BUG-05](#bug-05) | A fully transferred unit shows two statuses | Low | S | Tested |
| [BUG-15](#bug-15) | Documents stay on disk after borrows are deleted | Low | S | Tested |

### Other sections

- [B. Security](#b-security): see the internal audit report (AUDIT.md, kept out of git on purpose).
- [C. Release and project tasks](#c-release-and-project-tasks): need you or your servers.
- [D. Optional cleanup](#d-optional-cleanup).
- [E. Done](#e-done).

## Decisions needed from you

| # | Question | My recommendation | Affects |
|---|---|---|---|
| D2 | May people without an account upload signed documents? | No. Require login | S2 |
| D3 | What status should a unit show when all items are transferred? | "Dilimpahkan" | BUG-05 |
| D5 | Should a deleted borrower or UPT be restorable? | Yes, add "restore" | OPS-09 |
| D6 | Should old times stored as UTC be converted? | Yes, after a backup | BUG-12 |
| D7 | Which Python version and operating system run the real server? | Needed to choose one requirements file | OPS-08, OPS-12 |

---

## A. Waiting for your approval

### BUG-02
**A borrow can be cancelled while its return is pending** (High, S, Tested)
- **Where:** [borrow_service.py](backend/app/services/borrow_service.py) `cancel_borrow`,
  [return_service.py](backend/app/services/return_service.py) `verify_return`
- **Why change it:** the pending return can still be verified. That changes item statuses and turns
  the cancelled borrow into "Returned", so the records contradict each other.
- **Solution:** refuse to cancel while a return is pending ("reject or finish the return first"),
  and verify a return only if its borrow is still "Borrowed".
- **What users notice:** "Batalkan" shows a message when a return is waiting.

### BUG-01
**Item status can be changed when it shouldn't** (High, S, Tested)
- **Where:** [inventory_service.py](backend/app/services/inventory_service.py)
  `_validate_manual_status`
- **Why change it:** only "Borrowed" and "Maintenance" are protected. An item that is held,
  transferred or deleted can be set "Available", so it can be borrowed twice or reappear in stock.
- **How it can happen:** the screens disable the button for these statuses, so it needs a page
  opened before the status changed, or a direct API call. I previously rated this "Critical"; that
  was too high.
- **Solution:** allow manual changes only when the current status is "Available" or "Broken", and
  reject items that have `deleted_at` set.
- **What users notice:** nothing in normal use; a clear error on an outdated page.

### BUG-03
**Items of deleted units are still usable** (High, S, Tested)
- **Where:** [handover_service.py](backend/app/services/handover_service.py) and
  [maintenance_service.py](backend/app/services/maintenance_service.py), create and update
- **Why change it:** equipment you removed can be transferred to a UPT or put in maintenance.
  Borrowing already refuses it.
- **Solution:** reject items or units that have `deleted_at` set.
- **What users notice:** an error in the rare case of an outdated page or API call.

### FE-02
**Admin passwords can't be changed on screen** (High, S, Code)
- **Where:** [UserForm.jsx](frontend/src/pages/users/UserForm.jsx)
- **Why change it:** the default password `admin123` stays in use. This is also needed for S3.
- **Solution:** add an optional "Password baru" field when editing. The API already accepts it.
- **What users notice:** one new field. Empty means "don't change".

### FE-03
**Some maintenance edits are thrown away** (High, S, Code)
- **Where:** [MaintenanceForm.jsx](frontend/src/pages/maintenance/MaintenanceForm.jsx),
  `MaintenanceUpdate` in [maintenance.py](backend/app/schemas/maintenance.py)
- **Why change it:** when editing, you can change the unit, items and start date, and the app says
  it saved. Only officer, end date, description and status are saved.
- **Solution (recommended):** lock those three fields when editing, with a note "cancel and create
  a new record to change them".
- **Alternative:** let the server save them (M to L), including moving item statuses.
- **What users notice:** the three fields become read-only.

### BUG-10
**Deleted officers accepted** (Medium, S, Tested)
- **Where:** [checks.py](backend/app/services/checks.py) `require_reference`
- **Why change it:** a deleted officer or UPT can be attached to a new transaction (outdated page
  or API call).
- **Solution:** reject deleted rows when a **new** reference is made. Keep old records unchanged.
- **What users notice:** an error asking to choose another officer.

### BUG-04
**Extension approved after return** (Medium, S, Tested)
- **Where:** [borrow_extension_service.py](backend/app/services/borrow_extension_service.py)
- **Why change it:** it changes the date on a finished transaction.
- **Solution:** allow approval only while the borrow is "Borrowed", and mark pending extensions
  "Rejected" when a borrow ends.
- **What users notice:** old pending requests can no longer be approved.

### BUG-12
**Mixed time zones** (Medium, L, Tested, needs D6)
- **Where:** code using `datetime.utcnow()` (verification, handover completion, snapshots, token
  expiry, deletions); other times use the database clock
- **Why change it:** on a WIB server the two differ by 7 hours, so times shown on documents can be
  wrong.
- **Solution:** store everything in UTC and convert when displaying. Change database defaults,
  display code and old records together, in one release, after a backup.
- **What users notice:** correct times.

### FE-12
**A network problem can log the user out** (Medium, S, Code)
- **Where:** [AuthContext.jsx](frontend/src/contexts/AuthContext.jsx) `refresh`,
  [axios.js](frontend/src/api/axios.js)
- **Why change it:** any failed token renewal logs the user out, including a few seconds without
  network. Typed form data is lost.
- **Solution:** log out only when the server answers 401. Otherwise try again later.
- **What users notice:** fewer unexpected logouts.

### BUG-08
**Maintenance end date before start date** (Low, S, Tested)
- **Where:** [maintenance_service.py](backend/app/services/maintenance_service.py) create and update
- **Why change it:** impossible dates end up in reports.
- **Solution:** reject `end_date` earlier than `start_date`, and set the same minimum on the date
  field.
- **What users notice:** an error for wrong dates. Check existing records first.

### BUG-09
**Late return without a reason** (Low, S, Tested)
- **Where:** [return_service.py](backend/app/services/return_service.py) `update_return`
- **Why change it:** creating a late return requires a reason, but editing the date to a late one
  doesn't.
- **Solution:** apply the same rule when editing and add the reason field to the edit window.
- **What users notice:** a reason is asked when the edited date is late.

### BUG-05
**Two statuses for a fully transferred unit** (Low, S, Tested, needs D3)
- **Where:** [inventory_service.py](backend/app/services/inventory_service.py) `STATUS_PRIORITY`
- **Why change it:** the screen says "Available" while the database says "Broken". Since the BUG-06
  fix, this can also happen after lowering a quantity.
- **Solution:** use one fallback status for both, based on D3.
- **What users notice:** such units show the status you choose.

### BUG-15
**Documents left on disk** (Low, S, Tested)
- **Where:** [borrow_service.py](backend/app/services/borrow_service.py)
  `bulk_delete_transactions`; replaced unit photos (Code)
- **Why change it:** files pile up, and documents with personal data stay reachable by link (S10).
- **Why I didn't apply it:** it deletes files permanently, and you may want to keep signed
  documents.
- **Solution:** delete the documents after the deletion is saved. For old files and photos, first
  make a script that only **lists** unused files.
- **What users notice:** nothing.

---

## B. Security

Security and performance findings are in the internal audit report (AUDIT.md, kept out of git on purpose). Ask the maintainer for it.

---

## C. Release and project tasks

| ID | Task | Why | Recommended solution |
|---|---|---|---|
| OPS-12 | **This PC stalls large transfers** (Tested) | On this computer, answers over about 64 KB on `localhost` sometimes never arrive, even between two small test servers without app code. Pages or exports can hang | Run `node frontend/e2e/loopback_check.mjs`. Pause AVG Antivirus's web protection and run it again. AVG is my main suspect, **not proven**. If it helps, add an exception. Also check the real server |
| OPS-01 | **Run the migrations** on every other database | Done on the development database. The current code needs the new unit column; without it the inventory pages fail | Back up, `alembic upgrade head`, restart |
| OPS-02 | **Commit the work** | Nothing since `fixed line 2` is committed | Commit on a new branch |
| OPS-03 | Finish testing the screens | Browser tests cover only the fixed areas and opening each page | Do the checklist in [TESTING.md](TESTING.md) |
| OPS-04 | Check existing data | Old bugs may have left wrong records | Run the queries below on the real database |
| OPS-05 | Set the admin email | The seeder leaves it empty, so reminders have no recipient | Fill it in on the admin screen |
| OPS-06 | Test real email | Never tried with a real mail server | Use "test email" with the real settings |
| OPS-08 | One requirements file | The two files pin different versions; tests ran only with `requirements_315_win11.txt` | After D7, keep one file that matches the real server |
| OPS-09 | Restore deleted master data | A deleted NIP, email or UPT name stays blocked | Add "restore" (D5) |
| OPS-10 | Automate checks | Tests run only when someone remembers | Run them on every push, with a MySQL service |

### Queries for OPS-04 (read only)

Units whose quantity doesn't match their items:

```sql
SELECT c.id, c.item_name, c.total_quantity, COUNT(i.id) AS actual_items
FROM inventory_components c
LEFT JOIN inventory_items i ON i.inventory_component_id = c.id
  AND i.deleted_at IS NULL AND i.status_id <> 6
WHERE c.deleted_at IS NULL
GROUP BY c.id, c.item_name, c.total_quantity
HAVING c.total_quantity <> COUNT(i.id);
```

Items stuck in maintenance:

```sql
SELECT i.id, i.serial_number, i.inventory_component_id
FROM inventory_items i
WHERE i.status_id = 3 AND i.deleted_at IS NULL AND NOT EXISTS (
  SELECT 1 FROM maintenance_items mi
  JOIN maintenance m ON m.id = mi.maintenance_id
  WHERE mi.inventory_item_id = i.id AND m.status = 'In Progress');
```

Items held by more than one active borrow (possible before the locking fix):

```sql
SELECT b.inventory_item_id, COUNT(*) AS active_borrows,
       GROUP_CONCAT(t.transaction_number) AS transactions
FROM borrow_detail_items b
JOIN borrow_details d ON d.id = b.borrow_detail_id
JOIN borrow_transactions t ON t.id = d.borrow_id
WHERE t.status IN ('Pending', 'Borrowed')
GROUP BY b.inventory_item_id
HAVING COUNT(*) > 1;
```

---

## Planned: units without serial numbers

Step 1 (the Ya/Tidak choice) is done. Remaining, when you ask for it:

| Step | What | Detail |
|---|---|---|
| 2 | Borrow and hand over by quantity | For units without serial numbers, type a quantity and the app picks available items |
| 3 | Return by quantity | For example "8 good, 2 damaged" |

## D. Optional cleanup

Nothing here is broken today.

| Item | Why | Recommended solution |
|---|---|---|
| [documents_backup.py](backend/app/core/documents_backup.py) | Old copy of the PDF code; nothing imports it | Delete; git keeps the history |
| [schemas/common.py](backend/app/schemas/common.py): `ResponseWrapper`, `PaginationParams`, `PaginationMeta` | Unused | Delete |
| Unused functions: `get_selected_items`, `get_signed_document_path`, the non-public `upload_signed_document` (borrow, handover), `update_item_status`, `get_return_by_id`, `get_active_upts`, `count_borrowed_quantity`, `is_being_borrowed`, `get_by_component`, `OfficerRepository.count`, `_find_status_name`, `_line_height` | Confuse readers | Delete one group at a time, running the tests |
| `datetime.utcnow()`, FastAPI `on_event`, `ln=` in the PDF code | Will stop working in future library versions. Warnings are hidden in [pytest.ini](backend/pytest.ini) | Replace when upgrading; do `utcnow` together with BUG-12 |

---

## E. Done

Earlier rounds:
- Backend refactor.
- Bugs B1–B11 from the first review.
- Loading and paging performance, non-blocking email and upload, a single reminder run.
- Simultaneous-action problems, database error crashes, rejected-return blocking, dropped database
  connections.
- Validation error lists no longer crash forms.

Fixes (no intended change in behaviour, except BUG-07):

| ID | Fixed |
|---|---|
| BUG-06 | Adding items or changing quantity updates the stored unit status |
| BUG-11 | The borrower type filter works together with search |
| BUG-13 | `expires_in` follows the configuration |
| BUG-14 | Email logs contain valid JSON |
| BUG-17 | Documents are deleted only after the change is saved |
| BUG-18 | "Check now" waits for a running reminder job instead of sending twice |
| FE-04, FE-05 | Dropdowns, filters and item history show all entries |
| FE-06 | Admin, officer and borrower forms show the server's message |
| FE-07 | Default dates use local time, also before 07:00 WIB |
| FE-08 | The app renews the login token once at a time |
| FE-09 | Removed three unused, broken "Package" pages |
| FE-10 | Exports include all rows |
| FE-11 | Units with quantity 0 can be edited, and editing can no longer change the quantity by accident |
| FE-13 | Refused delete, cancel, verify and reject actions show why |
| FE-14 | The borrow and return lists crashed after delete, edit or email actions, so no message appeared |
| OPS-07 | README corrected (ports, features, testing) |
| OPS-11 | `python-multipart` added to both requirements files |
| BUG-07 | Replaced by the Ya/Tidak choice: units without serial numbers can be edited and given more items |
| BUG-16 | An admin can no longer deactivate or delete their own account (fixed with S8) |

**Correction:** the earlier item FE-01 ("raising quantity in the edit form always fails") was wrong.
The quantity field is read-only when editing.
