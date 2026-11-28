/**
 * Sumber data untuk SearchSelect.
 * list(search) mengambil hasil teratas yang cocok; one(id) mengambil satu data.
 * group = awalan query key; name = membedakan daftar dengan filter berbeda dalam satu kelompok.
 */
import { borrowApi } from "@/api/borrow";
import { borrowersApi } from "@/api/borrowers";
import { inventoryApi } from "@/api/inventory";
import { officersApi } from "@/api/officers";

export const RESULT_LIMIT = 20;

const query = (search, extra = {}) => ({ size: RESULT_LIMIT, search: search || undefined, ...extra });

const shortDate = (value) =>
  value ? new Date(value).toLocaleDateString("id-ID", { day: "numeric", month: "short", year: "numeric" }) : "";

export const borrowerSource = {
  group: "borrowers",
  name: "all",
  title: "peminjam",
  list: (search) => borrowersApi.getBorrowers(query(search)),
  one: (id) => borrowersApi.getBorrower(id),
  label: (b) => `${b.borrower_name} (${b.borrower_type})`,
};

const officers = (name, extra, label) => ({
  group: "officers",
  name,
  title: "petugas",
  list: (search) => officersApi.getOfficers(query(search, extra)),
  one: (id) => officersApi.getOfficer(id),
  label,
});

const withPosition = (o) => `${o.officer_name}${o.position ? ` (${o.position})` : ""}`;

/** Petugas aktif: "Nama (Jabatan)" */
export const officerSource = officers("active", { is_active: true }, withPosition);

/** Petugas aktif: "Nama (Jabatan) - NIP" */
export const officerWithNipSource = officers(
  "active", { is_active: true }, (o) => `${withPosition(o)}${o.nip ? ` - ${o.nip}` : ""}`,
);

/** Semua petugas, termasuk yang nonaktif */
export const anyOfficerSource = officers("all", {}, (o) => o.officer_name);

const units = (label) => ({
  group: "components",
  name: "all",
  title: "unit",
  list: (search) => inventoryApi.getComponents(query(search)),
  one: (id) => inventoryApi.getComponent(id),
  label,
});

export const unitSource = units((c) => `${c.item_name} (${c.brand || "-"})`);
export const unitNameSource = units((c) => c.item_name);

/** Peminjaman yang sedang berstatus Dipinjam */
export const activeBorrowSource = {
  group: "transactions",
  name: "borrowed",
  title: "transaksi",
  list: (search) => borrowApi.getTransactions(query(search, { status: "Borrowed" })),
  one: (id) => borrowApi.getTransaction(id),
  label: (tx) =>
    `${tx.transaction_number || `#${tx.id}`} - ${tx.borrower?.borrower_name || "-"} - ${shortDate(tx.borrow_date)}`,
};
