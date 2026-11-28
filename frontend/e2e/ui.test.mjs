// Uji tampilan di browser. Jalankan lewat run.py (lihat ../../TESTING.md), yang menyiapkan
// database uji, backend, frontend, dan data. Argumen opsional: sebagian nama pengujian.
import { chromium } from "playwright-core";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const BASE = process.env.UI_BASE_URL;
const API = `${process.env.UI_API_URL}/api/v1`;
const ONLY = process.argv[2];
if (!BASE || !process.env.UI_API_URL) throw new Error("Jalankan lewat run.py");
const require = createRequire(new URL("../package.json", import.meta.url));
const XLSX = require("xlsx");

const browser = await chromium.launch({ channel: process.env.UI_BROWSER || "msedge", headless: true });
const results = [];
const assert = (ok, message) => { if (!ok) throw new Error(message); };

async function authorized(path, options = {}) {
  const login = await fetch(`${API}/auth/login/json`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username: "admin", password: "admin123" }),
  }).then((r) => r.json());
  return fetch(API + path, {
    ...options,
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${login.access_token}` },
  });
}

const api = (path) => authorized(path).then((r) => r.json());

/** Pastikan sebuah data ada (409 berarti sudah ada). */
async function ensure(path, body) {
  const res = await authorized(path, { method: "POST", body: JSON.stringify(body) });
  if (![200, 201, 409].includes(res.status)) throw new Error(`menyiapkan ${path}: ${res.status}`);
}

async function session(options = {}, before) {
  const context = await browser.newContext({ acceptDownloads: true, ...options });
  const page = await context.newPage();
  page.setDefaultTimeout(20000);
  page.errors = [];
  page.on("pageerror", (e) => page.errors.push(`pageerror: ${e.message}`));
  if (before) await before(page);
  await page.goto(`${BASE}/login`);
  await page.getByPlaceholder("Masukkan nama pengguna").fill("admin");
  await page.getByPlaceholder("Masukkan kata sandi").fill("admin123");
  await page.getByRole("button", { name: "Masuk", exact: true }).click();
  await page.waitForURL((u) => !u.pathname.endsWith("/login"));
  return page;
}

async function check(name, fn, options, before) {
  if (ONLY && !name.includes(ONLY)) return;
  let page;
  try {
    page = await session(options, before);
    await fn(page);
    assert(page.errors.length === 0, page.errors.join(" | "));
    results.push(["PASS", name]);
  } catch (error) {
    results.push(["FAIL", name, error.message.split("\n")[0].slice(0, 220)]);
  } finally {
    await page?.context().close();
  }
}

const settle = (page) => page.waitForLoadState("networkidle");
const selectWith = (page, text) => page.locator("select").filter({ has: page.locator("option", { hasText: text }) }).first();

/* Dropdown berpencarian (SearchSelect) */
const dropdown = (page, name) => page.getByRole("button", { name, exact: true });
const options = (page) => page.locator('[role="listbox"] [role="option"]');
const searchBox = (page) => page.getByRole("textbox", { name: /^Cari (peminjam|petugas|unit|transaksi)$/ });

/** Buka dropdown, cari `text`, lalu klik hasil yang memuatnya. */
async function pick(page, name, text) {
  await dropdown(page, name).click();
  await searchBox(page).fill(text);
  await options(page).filter({ hasText: text }).first().click();
  await dropdown(page, name).filter({ hasText: text }).waitFor({ timeout: 8000 });
}

/**
 * Dropdown hanya memuat 20 hasil, menyebut jumlah seluruhnya, dan data di luar 20 itu
 * tetap bisa dicari lalu dipilih.
 */
async function expectSearchable(page, name, expected, candidates) {
  await dropdown(page, name).click();
  await page.getByText(`Menampilkan 20 dari ${expected}.`).waitFor({ timeout: 8000 });
  const count = await options(page).count();
  assert(count === 20, `${name}: ${count} pilihan tampil`);
  const shown = (await options(page).allInnerTexts()).join("\n");
  const hidden = candidates.find((candidate) => !shown.includes(candidate));
  assert(hidden, `${name}: semua contoh sudah tampil di 20 pertama`);
  await dropdown(page, name).click(); // tutup
  await pick(page, name, hidden);
  assert((await options(page).count()) === 0, `${name}: daftar tidak tertutup setelah memilih`);
}

const total = async (path) => (await api(path)).meta.total;
const officers = await total("/officers?is_active=true&size=1");
const borrowers = await total("/borrowers?size=1");
const units = await total("/inventory/components?size=1");
const borrowed = await total("/borrow/transactions?status=Borrowed&size=1");
const upts = (await api("/upts?size=10000&is_active=true")).data;
const lastUpt = [...upts].sort((a, b) => b.id - a.id)[0];
console.log({ officers, borrowers, units, borrowed, upts: upts.length });

await check("FE-04 UPT terakhir muncul di saran pelimpahan", async (page) => {
  await page.goto(`${BASE}/handovers/new`);
  await settle(page);
  await page.getByPlaceholder(/Ketik untuk mencari UPT/).fill(lastUpt.name);
  await page.locator("div.cursor-pointer", { hasText: lastUpt.name }).first().waitFor({ timeout: 5000 });
});

const BORROWERS = ["Peminjam 001", "Peminjam 060", "Peminjam 110"];
const OFFICERS = ["Petugas 001", "Petugas 060", "Petugas 105"];
const UNITS = ["Alat 001", "Alat 100", "Alat 205"];

await check("FE-05 form peminjaman: semua peminjam dan petugas bisa dipilih", async (page) => {
  await page.goto(`${BASE}/borrow/transactions/new`);
  await settle(page);
  await expectSearchable(page, "Pilih peminjam...", borrowers, BORROWERS);
  await expectSearchable(page, "Pilih petugas (opsional)...", officers, OFFICERS);
});

await check("FE-05 form pengembalian: semua peminjaman aktif dan petugas bisa dipilih", async (page) => {
  await page.goto(`${BASE}/returns/new`);
  await settle(page);
  await expectSearchable(page, "Pilih transaksi (status Dipinjam)...", borrowed,
    ["Peminjam 001", "Peminjam 050", "Peminjam 105"]);
  await page.getByText(/Total: 1 barang dikembalikan/).waitFor({ timeout: 8000 });
  await expectSearchable(page, "Pilih petugas (opsional)...", officers, OFFICERS);
});

await check("FE-05 filter unit di daftar barang", async (page) => {
  await page.goto(`${BASE}/inventory/items`);
  await settle(page);
  await expectSearchable(page, "Unit", units, UNITS);
  await page.waitForFunction(() => document.querySelectorAll("tbody tr").length === 1, null, { timeout: 8000 });
  await page.getByTitle("Kosongkan pilihan").click();
  await page.waitForFunction(() => document.querySelectorAll("tbody tr").length > 1, null, { timeout: 8000 });
});

await check("FE-05 pemeliharaan: filter dan form memuat semua unit", async (page) => {
  await page.goto(`${BASE}/maintenance`);
  await settle(page);
  await expectSearchable(page, "Unit", units, UNITS);
  await page.getByRole("button", { name: /Catat Pemeliharaan/ }).click();
  await expectSearchable(page, "Pilih komponen...", units, UNITS);
  await expectSearchable(page, "Pilih petugas...", officers, OFFICERS);
});

await check("FE-05 riwayat barang menampilkan lebih dari 50 entri", async (page) => {
  await page.goto(`${BASE}/inventory/items`);
  await settle(page);
  const unit = (await api("/inventory/components?search=Alat%20205&size=1")).data[0];
  const item = (await api(`/inventory/components/${unit.id}/items`)).data[0];
  await page.locator('input[placeholder^="Cari"]').first().fill(item.serial_number);
  const row = page.locator("tr", { hasText: item.serial_number });
  await row.getByTitle("Lihat riwayat status").click();
  await page.getByText("riwayat 59").first().waitFor({ timeout: 8000 });
  await page.getByText(/riwayat 0\b/).first().waitFor({ timeout: 5000 });
});

async function duplicateMessage(page, route, openButton, values, expected) {
  await page.goto(`${BASE}${route}`);
  await settle(page);
  await page.getByRole("button", { name: openButton }).click();
  const modal = page.locator("form").last();
  for (const [name, value] of Object.entries(values)) await modal.locator(`[name="${name}"]`).fill(value);
  await modal.locator('button[type="submit"]').click();
  try { await modal.getByText(expected).waitFor({ timeout: 6000 }); }
  catch { throw new Error("form: " + (await modal.locator(".text-red-500, .text-red-700").allInnerTexts()).join(" ; ")); }
}

await check("FE-06 form petugas menampilkan pesan server", async (page) => {
  await ensure("/officers", { officer_name: "Asli", nip: "199001012020011001", institution: "BMKG" });
  await duplicateMessage(page, "/officers", /Tambah Petugas/,
    { officer_name: "Dobel", nip: "199001012020011001", institution: "BMKG" }, /sudah/i);
});

await check("FE-06 form peminjam menampilkan pesan server", async (page) => {
  await ensure("/borrowers", { borrower_type: "Internal", borrower_name: "Asli", position: "Staf", nip: "199001012020011002" });
  await duplicateMessage(page, "/borrowers", /Tambah Peminjam/,
    { borrower_name: "Dobel", institution: "BMKG", position: "Staf", nip: "199001012020011002", phone: "081234567890" }, /sudah/i);
});

await check("FE-06 form admin menampilkan pesan server", async (page) => {
  await duplicateMessage(page, "/users", /Tambah Admin/,
    { username: "admin", password: "rahasia123", full_name: "Dobel", phone: "081234567890", email: "x@example.test" }, /sudah/i);
});

await check("FE-07 tanggal default memakai tanggal lokal pukul 02:00 WIB", async (page) => {
  const wrong = [];
  for (const route of ["/borrow/transactions/new", "/returns/new", "/handovers/new", "/maintenance"]) {
    await page.goto(`${BASE}${route}`);
    await settle(page);
    if (route === "/maintenance") await page.getByRole("button", { name: /Catat Pemeliharaan/ }).click();
    const value = await page.locator('input[type="date"]').first().inputValue();
    if (value !== "2026-11-28") wrong.push(`${route}=${value}`);
  }
  assert(wrong.length === 0, `tanggal salah: ${wrong.join(", ")}`);
}, { timezoneId: "Asia/Jakarta" }, (page) => page.clock.setFixedTime(new Date("2026-11-27T19:00:00Z")));

await check("FE-08 timer dan request gagal tidak refresh dua kali", async (page) => {
  let refreshes = 0;
  await page.route("**/api/v1/auth/refresh", async (route) => {
    refreshes += 1;
    await new Promise((r) => setTimeout(r, 2000));
    await route.continue();
  });
  await page.evaluate(() => sessionStorage.setItem("access_token", "token-rusak"));
  const first = page.waitForRequest("**/api/v1/auth/refresh");
  await page.goto(`${BASE}/users`);
  await first;
  await page.clock.fastForward(10 * 60 * 1000 + 1000); // timer 10 menit menyala saat refresh berjalan
  await new Promise((r) => setTimeout(r, 5000));
  const path = new URL(page.url()).pathname;
  const token = await page.evaluate(() => sessionStorage.getItem("refresh_token"));
  assert(refreshes === 1 && path === "/users" && token, `refresh ${refreshes}x, halaman ${path}, token ${token ? "ada" : "hilang"}`);
  await page.getByText("Administrator").first().waitFor();
}, {}, (page) => page.clock.install());

await check("FE-08 banyak request gagal berbagi satu refresh", async (page) => {
  let refreshes = 0;
  page.on("request", (r) => { if (r.url().endsWith("/auth/refresh")) refreshes += 1; });
  await page.evaluate(() => sessionStorage.setItem("access_token", "token-rusak"));
  await page.goto(`${BASE}/activity-logs`);
  await settle(page);
  await new Promise((r) => setTimeout(r, 1500));
  assert(refreshes === 1 && new URL(page.url()).pathname === "/activity-logs", `refresh ${refreshes}x di ${page.url()}`);
});

await check("FE-08 refresh token tidak valid mengarahkan ke login", async (page) => {
  await page.evaluate(() => {
    sessionStorage.setItem("access_token", "token-rusak");
    sessionStorage.setItem("refresh_token", "refresh-rusak");
  });
  await page.goto(`${BASE}/users`);
  await page.waitForURL("**/login", { timeout: 10000 });
  assert(!(await page.evaluate(() => sessionStorage.getItem("access_token"))), "token masih tersimpan");
});

await check("BUG-11 cari + filter jenis peminjam", async (page) => {
  await page.goto(`${BASE}/borrowers`);
  await settle(page);
  await page.locator('input[placeholder^="Cari"]').first().fill("Rina");
  await selectWith(page, "Eksternal").selectOption("External");
  await new Promise((r) => setTimeout(r, 1500));
  await page.getByText("Rina Luar").waitFor();
  assert((await page.getByText("Rina Dalam").count()) === 0, "peminjam internal ikut tampil");
});

await check("FE-11 unit berjumlah 0 bisa disimpan; jumlah hanya-baca", async (page) => {
  await page.goto(`${BASE}/inventory/components`);
  await settle(page);
  await page.locator('input[placeholder^="Cari"]').first().fill("Zz Unit Kosong");
  await page.locator("tr", { hasText: "Zz Unit Kosong" }).getByTitle("Ubah").click();
  const form = page.locator("form").last();
  assert(await form.locator('[name="total_quantity"]').getAttribute("readonly") !== null, "jumlah bisa diedit");
  await new Promise((r) => setTimeout(r, 1000)); // nomor seri dimuat
  const note = `catatan ${Date.now()}`;
  await form.locator('[name="notes"]').fill(note);
  await form.locator('button[type="submit"]').click();
  await page.getByText("Edit Unit").waitFor({ state: "hidden", timeout: 6000 });
  const saved = (await api("/inventory/components?search=Zz%20Unit%20Kosong&size=1")).data[0];
  assert(saved.notes === note && saved.total_quantity === 0, `tersimpan: ${saved.notes} / ${saved.total_quantity}`);
});

await check("422 nomor seri terlalu panjang tampil sebagai teks", async (page) => {
  await page.goto(`${BASE}/inventory/components`);
  await settle(page);
  await page.getByRole("button", { name: /Tambah Unit/ }).click();
  const form = page.locator("form").last();
  for (const [name, value] of Object.entries({ item_name: "U", brand: "B", model: "M", procurement_year: "2024" })) {
    await form.locator(`[name="${name}"]`).fill(value);
  }
  await form.locator('[name="procurement_month"]').selectOption("1");
  await form.getByPlaceholder("SN barang ke-1").fill("x".repeat(101));
  await form.locator('button[type="submit"]').click();
  await form.getByText(/100 characters/).waitFor({ timeout: 6000 });
});

await check("FE-10 ekspor Excel dan PDF", async (page) => {
  for (const [route, minimum] of [["/upts", upts.length], ["/borrow/transactions", borrowed], ["/handovers", 1]]) {
    await page.goto(`${BASE}${route}`);
    await settle(page);
    for (const kind of ["Excel", "PDF"]) {
      const download = page.waitForEvent("download").catch(() => null);
      await page.getByRole("button", { name: kind, exact: true }).click();
      const result = await download;
      if (!result) {
        const body = await page.locator("body").innerText();
        const message = body.split("\n").filter((line) => /ekspor|gagal/i.test(line)).join(" ; ");
        throw new Error(`${route} ${kind}: tidak ada unduhan (${message}) ${page.errors.join(" ; ")}`);
      }
      const file = await result.path();
      if (kind === "Excel") {
        const book = XLSX.readFile(file);
        const rows = XLSX.utils.sheet_to_json(book.Sheets[book.SheetNames[0]]);
        assert(rows.length >= minimum, `${route}: ${rows.length} baris, minimal ${minimum}`);
      }
    }
  }
});

async function confirmWithPassword(page) {
  await page.getByPlaceholder("Masukkan password admin").fill("admin123");
  await page.getByRole("button", { name: "Hapus", exact: true }).last().click();
}

await check("FE-13 menghapus unit yang dipinjam menampilkan alasannya", async (page) => {
  await page.goto(`${BASE}/inventory/components`);
  await settle(page);
  await page.locator('input[placeholder^="Cari"]').first().fill("Alat 001");
  await page.locator("tr", { hasText: "Alat 001" }).getByTitle("Hapus").click();
  await confirmWithPassword(page);
  await page.getByText(/Unit tidak bisa dihapus/).waitFor({ timeout: 8000 });
});

await check("FE-14 menghapus peminjaman menampilkan pesan berhasil", async (page) => {
  const unit = (await api("/inventory/components?search=Alat%20150&size=1")).data[0];
  const item = (await api(`/inventory/components/${unit.id}/items`)).data[0];
  const borrower = (await api("/borrowers?search=Peminjam%20109&size=1")).data[0];
  const created = await authorized("/borrow/transactions", {
    method: "POST",
    body: JSON.stringify({
      borrower_id: borrower.id, borrow_date: "2026-01-05", expected_return_date: "2026-01-10",
      item_description: "alat", purpose: "uji",
      details: [{ inventory_component_id: unit.id, inventory_item_ids: [item.id] }],
    }),
  }).then((r) => r.json());
  const number = created.data.transaction_number;
  await page.goto(`${BASE}/borrow/transactions`);
  await settle(page);
  await page.locator('input[placeholder^="Cari"]').first().fill(number);
  await page.locator("tr", { hasText: number }).getByTitle("Hapus").click();
  await confirmWithPassword(page);
  await page.getByText("Transaksi peminjaman berhasil dihapus").waitFor({ timeout: 8000 });
});

await check("SN-ALL pilih semua dan batal pilih semua nomor seri", async (page) => {
  const name = `Massal ${Date.now()}`;
  const count = 100;
  const created = await authorized("/inventory/components", {
    method: "POST",
    body: JSON.stringify({
      item_name: name, brand: "B", model: "M", procurement_year: 2024, procurement_month: 1,
      division: "Gempa Bumi", total_quantity: count,
      serial_numbers: Array.from({ length: count }, (_, i) => `MS-${i + 1}`),
    }),
  });
  assert(created.status === 201, `membuat unit: ${created.status}`);

  await page.goto(`${BASE}/borrow/transactions/new`);
  await settle(page);
  await page.getByPlaceholder(/Cari unit|Ketik nama unit/).first().fill(name);
  await page.getByRole("button", { name: /Pilih SN/ }).first().click();

  const all = page.getByRole("button", { name: `Pilih semua (${count})` });
  const none = page.getByRole("button", { name: "Batal pilih semua" });
  const boxes = page.locator('label input[type="checkbox"]');
  const checked = page.locator('label input[type="checkbox"]:checked');
  await all.waitFor();
  assert(await none.isDisabled(), "batal pilih semua aktif saat belum ada pilihan");

  await all.click();
  assert((await checked.count()) === count && (await all.isDisabled()), "belum semua tercentang");
  await none.click();
  assert((await checked.count()) === 0, "centang belum terhapus");

  await all.click(); // hampir semua: centang semua lalu lepas dua
  await boxes.nth(0).uncheck();
  await boxes.nth(1).uncheck();
  assert((await all.isEnabled()) && (await none.isEnabled()), "tombol salah saat sebagian dipilih");
  await page.getByText(`${count - 2} barang dipilih`).waitFor();
  await page.getByRole("button", { name: "Tambah ke Daftar" }).click();
  await page.getByText(`Total: 1 jenis unit, ${count - 2} item`).waitFor();
});

/** Klik tombol CSV lalu kembalikan isi filenya sebagai baris. */
async function downloadCsv(page, expectedName) {
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "CSV", exact: true }).click();
  const file = await download;
  assert(file.suggestedFilename().startsWith(expectedName) && file.suggestedFilename().endsWith(".csv"),
    `nama file: ${file.suggestedFilename()}`);
  const text = readFileSync(await file.path(), "utf8");
  assert(text.startsWith("\uFEFF"), "tanpa BOM UTF-8");
  const book = XLSX.read(text.slice(1), { type: "string", raw: true });
  return XLSX.utils.sheet_to_json(book.Sheets[book.SheetNames[0]]);
}

await check("CSV unit dan barang: semua halaman, filter, dan karakter khusus", async (page) => {
  const name = `Ekspor ${Date.now()}`;
  const longSerial = "001234567890123456789";
  const serials = [longSerial, 'a,b "c"', "=1+1", ...Array.from({ length: 107 }, (_, i) => `CSV-${i}`)];
  const created = await authorized("/inventory/components", {
    method: "POST",
    body: JSON.stringify({
      item_name: name, brand: "Merek, Uji", model: "M", procurement_year: 2024, procurement_month: 1,
      division: "Tsunami", total_quantity: serials.length, serial_numbers: serials,
      specifications: "baris satu\nbaris dua é",
    }),
  });
  assert(created.status === 201, `membuat unit: ${created.status}`);

  await page.goto(`${BASE}/inventory/components`);
  await settle(page);
  const allUnits = await total("/inventory/components?size=1");
  assert((await downloadCsv(page, "Unit_Inventaris_BMKG_")).length === allUnits, "jumlah unit tidak lengkap");

  await page.locator('input[placeholder^="Cari"]').first().fill(name);
  // Pencarian diterapkan sesaat setelah mengetik; tunggu sampai tabel tinggal satu baris
  await page.waitForFunction(() => document.querySelectorAll("tbody tr").length === 1);
  await settle(page);
  const [unit, ...others] = await downloadCsv(page, "Unit_Inventaris_BMKG_");
  assert(others.length === 0 && unit["Nama Unit"] === name, "pencarian tidak dipakai");
  assert(unit.Merek === "Merek, Uji" && unit.Spesifikasi === "baris satu\nbaris dua é", JSON.stringify(unit));
  assert(unit.Total === String(serials.length) && unit["Bulan Pengadaan"] === "Januari", JSON.stringify(unit));

  await page.goto(`${BASE}/inventory/items`);
  await settle(page);
  await pick(page, "Unit", name);
  await settle(page);
  const items = await downloadCsv(page, "Daftar_Barang_BMKG_");
  const exported = new Set(items.map((row) => row["Nomor Seri"]));
  assert(items.length === serials.length, `barang: ${items.length} dari ${serials.length}`);
  for (const serial of [longSerial, 'a,b "c"', "'=1+1", "CSV-0", "CSV-106"]) {
    assert(exported.has(serial), `nomor seri hilang atau berubah: ${serial}`);
  }
  assert(items.every((row) => row.Unit === name && row.Status === "Tersedia"), "isi baris salah");
});

async function openNewUnitForm(page, name) {
  await page.goto(`${BASE}/inventory/components`);
  await settle(page);
  await page.getByRole("button", { name: /Tambah Unit/ }).click();
  const form = page.locator("form").last();
  for (const [field, value] of Object.entries({ item_name: name, brand: "B", model: "M", procurement_year: "2024" })) {
    await form.locator(`[name="${field}"]`).fill(value);
  }
  await form.locator('[name="procurement_month"]').selectOption("1");
  return form;
}

const unitNamed = async (name) =>
  (await api(`/inventory/components?search=${encodeURIComponent(name)}&size=1`)).data[0];

await check("SN-RULE unit bernomor seri tetap mewajibkan nomor seri", async (page) => {
  const name = `Sensor ${Date.now()}`;
  const form = await openNewUnitForm(page, name);
  assert(await form.getByRole("radio", { name: /^Ya/ }).isChecked(), "bawaan bukan Ya");
  await form.locator('[name="total_quantity"]').fill("2");
  const inputs = form.getByPlaceholder(/SN barang ke-/);
  await inputs.nth(0).fill("-");
  await inputs.nth(1).fill("S-1");
  await form.locator('button[type="submit"]').click();
  await form.getByText(/Nomor seri barang ke-1 belum diisi/).waitFor({ timeout: 5000 });
  assert(!(await unitNamed(name)), "unit tersimpan tanpa nomor seri");
});

await check("SN-RULE unit tanpa nomor seri cukup jumlah, lalu tambah dan pinjam", async (page) => {
  const name = `Kabel ${Date.now()}`;
  const form = await openNewUnitForm(page, name);
  await form.getByRole("radio", { name: /^Tidak/ }).check();
  await form.locator('[name="total_quantity"]').fill("3");
  assert((await form.getByPlaceholder(/SN barang ke-/).count()) === 0, "isian nomor seri masih tampil");
  await form.getByText("3 barang tanpa nomor seri akan dibuat.").waitFor();
  await form.locator('button[type="submit"]').click();
  await page.getByText("Tambah Unit", { exact: true }).last().waitFor();
  await page.locator('[name="item_name"]').waitFor({ state: "detached", timeout: 8000 });
  const unit = await unitNamed(name);
  assert(unit && unit.has_serial_number === false && unit.total_quantity === 3, JSON.stringify(unit));

  // edit: pilihan tetap Tidak dan bisa disimpan
  await page.locator('input[placeholder^="Cari"]').first().fill(name);
  await page.waitForFunction(() => document.querySelectorAll("tbody tr").length === 1);
  await page.locator("tr", { hasText: name }).getByTitle("Ubah").click();
  const editForm = page.locator("form").last();
  // Pilihan diisi sesaat setelah form terbuka
  await page.waitForFunction(() => document.querySelectorAll('input[name="uses_serial"]')[1]?.checked, null, { timeout: 5000 });
  await editForm.locator('[name="notes"]').fill("diubah");
  await editForm.locator('button[type="submit"]').click();
  await page.locator('[name="item_name"]').waitFor({ state: "detached", timeout: 8000 });
  assert((await unitNamed(name)).notes === "diubah", "perubahan tidak tersimpan");

  await page.goto(`${BASE}/inventory/components/${unit.id}`);
  await settle(page);
  await page.getByRole("button", { name: /Tambah Barang/ }).click();
  assert((await page.getByPlaceholder(/SN barang ke-/).count()) === 0, "tambah barang meminta nomor seri");
  await page.getByLabel("Jumlah Barang").fill("4");
  await page.getByRole("button", { name: "Simpan", exact: true }).click();
  await page.getByText("Barang berhasil ditambahkan").waitFor({ timeout: 8000 });
  await page.waitForFunction(() => document.querySelectorAll("tbody tr").length === 7);
  assert((await page.getByRole("cell", { name: "Tanpa SN", exact: true }).count()) === 7, "label Tanpa SN salah");

  await page.goto(`${BASE}/borrow/transactions/new`);
  await settle(page);
  await page.getByPlaceholder(/Cari unit/).fill(name);
  await page.getByRole("button", { name: /Pilih SN/ }).first().click();
  await page.getByRole("button", { name: "Pilih semua (7)" }).click();
  await page.getByRole("button", { name: "Tambah ke Daftar" }).click();
  const item = (await api(`/inventory/components/${unit.id}/items`)).data[0];
  await page.getByText(`Tanpa SN #${item.id}`).waitFor();
});

/** Halaman tanpa login (pengunjung). */
async function asVisitor(fn) {
  const context = await browser.newContext({ acceptDownloads: true });
  const visitor = await context.newPage();
  visitor.setDefaultTimeout(20000);
  const errors = [];
  visitor.on("pageerror", (e) => errors.push(e.message));
  try {
    await fn(visitor);
    assert(errors.length === 0, errors.join(" | "));
  } finally {
    await context.close();
  }
}

await check("PUBLIK halaman baca terbuka tanpa login dan tanpa tombol kelola", () => asVisitor(async (visitor) => {
  const first = async (path) => (await api(path)).data[0].id;
  const routes = ["/", "/inventory/components", `/inventory/components/${await first("/inventory/components?size=1")}`,
    "/inventory/items", "/officers", "/borrowers", "/upts", "/borrow/transactions",
    `/borrow/transactions/${await first("/borrow/transactions?size=1")}`, "/returns", "/maintenance",
    "/handovers", `/handovers/${await first("/handovers?size=1")}`];
  const refused = [];
  visitor.on("response", (r) => { if (r.status() === 401 || r.status() === 403) refused.push(r.url()); });
  for (const route of routes) {
    await visitor.goto(`${BASE}${route}`);
    await settle(visitor);
    assert(new URL(visitor.url()).pathname === route, `${route} dialihkan ke ${visitor.url()}`);
    assert((await visitor.locator("#root *").count()) > 20, `${route} kosong`);
    const manage = await visitor.locator('[title^="Ubah"], [title^="Hapus"]').count();
    assert(manage === 0, `${route}: ${manage} tombol ubah/hapus tampil`);
    const add = await visitor.getByRole("button", { name: /^(Tambah|Catat|Impor)/ }).count();
    assert(add === 0, `${route}: tombol tambah tampil`);
  }
  assert(refused.length === 0, `ditolak server: ${refused[0]}`);
}));

await check("PUBLIK filter unit bisa dipakai pengunjung", () => asVisitor(async (visitor) => {
  await visitor.goto(`${BASE}/inventory/items`);
  await settle(visitor);
  await pick(visitor, "Unit", "Alat 100");
  await visitor.waitForFunction(() => document.querySelectorAll("tbody tr").length === 1, null, { timeout: 8000 });
}));

await check("PUBLIK halaman kelola tetap meminta login", () => asVisitor(async (visitor) => {
  for (const route of ["/borrow/transactions/new", "/returns/new", "/handovers/new", "/users", "/activity-logs"]) {
    await visitor.goto(`${BASE}${route}`);
    await visitor.waitForURL("**/login", { timeout: 8000 });
  }
}));

await check("PUBLIK pengunjung bisa mengunduh PDF peminjaman", () => asVisitor(async (visitor) => {
  const transaction = (await api("/borrow/transactions?size=1")).data[0];
  await visitor.goto(`${BASE}/borrow/transactions/${transaction.id}`);
  await settle(visitor);
  const download = visitor.waitForEvent("download");
  await visitor.getByRole("button", { name: /Unduh Dokumen/ }).first().click();
  const file = await download;
  assert(readFileSync(await file.path()).subarray(0, 5).toString() === "%PDF-", "bukan PDF");
}));

await check("SEC-S7 keluar mencabut sesi di server", async (page) => {
  const refreshToken = await page.evaluate(() => sessionStorage.getItem("refresh_token"));
  const revoked = page.waitForResponse("**/api/v1/auth/logout");
  await page.getByRole("button", { name: /Administrator/ }).click();
  await page.getByRole("button", { name: "Keluar", exact: true }).last().click();
  assert((await revoked).status() === 200, "logout gagal");
  // Halaman publik tetap terbuka; header kembali menampilkan tombol Masuk
  await page.getByRole("button", { name: "Masuk", exact: true }).first().waitFor({ timeout: 8000 });
  assert(!(await page.evaluate(() => sessionStorage.getItem("access_token"))), "token masih tersimpan");
  const reply = await fetch(`${API}/auth/refresh`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: refreshToken }),
  });
  assert(reply.status === 401, `sesi lama masih berlaku: ${reply.status}`);
});

await check("SEC-S8 menonaktifkan akun sendiri ditolak dengan pesan", async (page) => {
  await page.goto(`${BASE}/users`);
  await settle(page);
  await page.locator('input[placeholder^="Cari"]').first().fill("admin");
  const row = page.locator("tr").filter({ has: page.getByText("admin", { exact: true }) });
  await row.locator("button").first().click(); // ubah
  const form = page.locator("form").last();
  await form.locator('[name="phone"]').fill("081234567890");
  await form.locator('[name="email"]').fill("admin@example.test");
  await form.locator('[name="is_active"]').uncheck();
  await form.locator('button[type="submit"]').click();
  await form.getByText(/menonaktifkan akun Anda sendiri/).waitFor({ timeout: 8000 });
});

async function createUnit(name, count, values = {}) {
  const created = await authorized("/inventory/components", {
    method: "POST",
    body: JSON.stringify({
      item_name: name, brand: "B", model: "M", procurement_year: 2024, procurement_month: 1,
      division: "Gempa Bumi", total_quantity: count,
      serial_numbers: Array.from({ length: count }, (_, i) => `${name}-${i + 1}`), ...values,
    }),
  });
  assert(created.status === 201, `membuat unit: ${created.status}`);
  return (await created.json()).data;
}

await check("PERF-07 daftar panjang tampil bertahap tetapi pilihannya tetap lengkap", async (page) => {
  const name = `Banyak ${Date.now()}`;
  const unit = await createUnit(name, 250);
  const rows = () => page.locator("tbody tr").count();

  await page.goto(`${BASE}/inventory/components/${unit.id}`);
  await settle(page);
  assert((await rows()) === 100, `halaman unit: ${await rows()} baris`);
  await page.getByRole("button", { name: "Tampilkan 100 lagi (150 belum tampil)" }).click();
  assert((await rows()) === 200, `setelah ditambah: ${await rows()} baris`);
  await page.getByRole("button", { name: "Tampilkan 50 lagi (50 belum tampil)" }).click();
  assert((await rows()) === 250, `semua: ${await rows()} baris`);

  await page.goto(`${BASE}/borrow/transactions/new`);
  await settle(page);
  await page.getByPlaceholder(/Cari unit|Ketik nama unit/).first().fill(name);
  await page.getByRole("button", { name: /Pilih SN/ }).first().click();
  await page.getByRole("button", { name: "Pilih semua (250)" }).click();
  assert((await page.locator('label input[type="checkbox"]').count()) === 100, "jendela SN tidak bertahap");
  await page.getByText("250 barang dipilih").waitFor();
  await page.getByRole("button", { name: "Tambah ke Daftar" }).click();
  await page.getByText("Total: 1 jenis unit, 250 item").waitFor();
  await page.getByRole("button", { name: /Tampilkan 100 lagi/ }).waitFor();
});

await check("PERF-09 pustaka ekspor baru diunduh saat dipakai", async (page) => {
  const libraries = [];
  page.on("request", (r) => { if (/\/deps\/(xlsx|jspdf)/.test(r.url())) libraries.push(r.url()); });
  await page.goto(`${BASE}/inventory/components`);
  await settle(page);
  assert(libraries.length === 0, `diunduh sebelum dipakai: ${libraries[0]}`);
  await downloadCsv(page, "Unit_Inventaris_BMKG_");
  assert(libraries.length > 0, "pustaka ekspor tidak terlihat diunduh");
});

async function uploadPicture() {
  const png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==";
  const login = await fetch(`${API}/auth/login/json`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username: "admin", password: "admin123" }),
  }).then((r) => r.json());
  const form = new FormData();
  form.append("file", new Blob([Buffer.from(png, "base64")], { type: "image/png" }), "foto.png");
  const reply = await fetch(`${API}/uploads`, {
    method: "POST", headers: { Authorization: `Bearer ${login.access_token}` }, body: form,
  }).then((r) => r.json());
  return reply.data;
}

await check("PERF-10 daftar unit memakai gambar kecil, atau foto asli jika belum ada", async (page) => {
  const name = `Foto ${Date.now()}`;
  const photo = await uploadPicture();
  await createUnit(name, 1, { photo_url: photo.full_url, photo_path: photo.absolute_path });
  const image = page.getByRole("img", { name });
  async function open() {
    await page.goto(`${BASE}/inventory/components`);
    await settle(page);
    await page.locator('input[placeholder^="Cari"]').first().fill(name);
    await page.waitForFunction((alt) => {
      const img = document.querySelector(`img[alt="${alt}"]`);
      return img?.complete && img.naturalWidth > 0;
    }, name, { timeout: 8000 });
    return image.getAttribute("src");
  }
  assert((await open()).includes("/uploads/general/thumbs/"), "tidak memakai gambar kecil");
  await page.route("**/uploads/general/thumbs/**", (route) => route.fulfill({ status: 404 }));
  assert((await open()) === photo.full_url, "tidak kembali ke foto asli");
});

await check("PERF-11 form pemeliharaan menyimpan pilihan dari dropdown", async (page) => {
  const name = `Servis ${Date.now()}`;
  const unit = await createUnit(name, 2);
  await page.goto(`${BASE}/maintenance`);
  await settle(page);
  await page.getByRole("button", { name: /Catat Pemeliharaan/ }).click();
  const form = page.locator("form").last();
  await form.locator('button[type="submit"]').click();
  const required = form.getByText(/^(Unit|Petugas) wajib dipilih$/);
  await required.first().waitFor({ timeout: 5000 });
  assert((await required.count()) === 2, "pesan wajib isi tidak tampil");
  await pick(page, "Pilih komponen...", name);
  await pick(page, "Pilih petugas...", "Petugas 105");
  await required.first().waitFor({ state: "detached", timeout: 5000 });
  assert((await required.count()) === 0, "pesan wajib isi tidak hilang");
  await form.getByText(`${name}-1`).click();
  await form.getByPlaceholder("Deskripsikan pemeliharaan...").fill("uji dropdown");
  await form.locator('button[type="submit"]').click();
  await page.getByText("Catat Pemeliharaan Baru").waitFor({ state: "hidden", timeout: 8000 });
  const match = (await api("/maintenance?size=100")).data.find((m) => JSON.stringify(m).includes(name));
  assert(match?.officer?.officer_name === "Petugas 105", `tersimpan: ${JSON.stringify(match?.officer)}`);

  // dibuka lagi: pilihan lama tampil
  await page.reload();
  await settle(page);
  await page.locator("tr", { hasText: name }).first().getByTitle("Ubah").click();
  await dropdown(page, "Pilih komponen...").filter({ hasText: name }).waitFor({ timeout: 8000 });
  await dropdown(page, "Pilih petugas...").filter({ hasText: "Petugas 105" }).waitFor({ timeout: 8000 });
});

await check("PERF-11 peminjaman baru menyimpan pilihan dari dropdown", async (page) => {
  const name = `Alur ${Date.now()}`;
  await createUnit(name, 1);
  await page.goto(`${BASE}/borrow/transactions/new`);
  await settle(page);
  await pick(page, "Pilih peminjam...", "Peminjam 108");
  await pick(page, "Pilih petugas (opsional)...", "Petugas 104");
  await page.getByPlaceholder(/Cari unit|Ketik nama unit/).first().fill(name);
  await page.getByRole("button", { name: /Pilih SN/ }).first().click();
  await page.getByRole("button", { name: "Pilih semua (1)" }).click();
  await page.getByRole("button", { name: "Tambah ke Daftar" }).click();
  for (const field of await page.locator("textarea, input[type=date], input[required]").all()) {
    if (await field.inputValue()) continue;
    await field.fill((await field.getAttribute("type")) === "date" ? "2027-12-31" : "uji alur");
  }
  const sent = page.waitForRequest(
    (r) => r.method() === "POST" && r.url().endsWith("/borrow/transactions"), { timeout: 8000 });
  await page.getByRole("button", { name: "Proses Peminjaman" }).click();
  const body = (await sent).postDataJSON();
  const borrower = (await api("/borrowers?search=Peminjam%20108&size=1")).data[0];
  const officer = (await api("/officers?search=Petugas%20104&size=1")).data[0];
  assert(body.borrower_id === borrower.id && body.issued_by === officer.id, JSON.stringify(body));
});

await check("PERF-11 petugas pengembalian bisa diganti dari jendela ubah", async (page) => {
  const unit = await createUnit(`Balik ${Date.now()}`, 1);
  const borrower = (await api("/borrowers?search=Peminjam%20107&size=1")).data[0];
  const officer = (await api("/officers?search=Petugas%20001&size=1")).data[0];
  const send = async (path, method, body) => {
    const reply = await authorized(path, { method, body: body && JSON.stringify(body) });
    assert(reply.ok, `${path}: ${reply.status} ${await reply.clone().text()}`);
    return (await reply.json()).data;
  };
  const items = (await api(`/inventory/components/${unit.id}/items`)).data;
  const today = new Date().toLocaleDateString("sv-SE");
  const borrow = await send("/borrow/transactions", "POST", {
    borrower_id: borrower.id, borrow_date: today, expected_return_date: "2027-12-31",
    item_description: "alat", purpose: "uji",
    details: [{ inventory_component_id: unit.id, inventory_item_ids: [items[0].id] }],
  });
  const login = await fetch(`${API}/auth/login/json`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username: "admin", password: "admin123" }),
  }).then((r) => r.json());
  const document = new FormData();
  document.append("file", new Blob(["%PDF-1.4 uji"], { type: "application/pdf" }), "d.pdf");
  await fetch(`${API}/borrow/transactions/${borrow.id}/document`, {
    method: "POST", headers: { Authorization: `Bearer ${login.access_token}` }, body: document,
  });
  await send(`/borrow/transactions/${borrow.id}/approve`, "PUT");
  const record = await send("/returns", "POST", {
    borrow_id: borrow.id, return_date: today, received_by: officer.id,
    details: [{ inventory_component_id: unit.id, items: [{ inventory_item_id: items[0].id, condition: "Good" }] }],
  });

  await page.goto(`${BASE}/returns`);
  await settle(page);
  await page.locator("tr", { hasText: "Peminjam 107" }).first().getByTitle("Ubah Pengembalian").click();
  await dropdown(page, "Pilih petugas...").filter({ hasText: "Petugas 001" }).waitFor({ timeout: 8000 });
  await pick(page, "Pilih petugas...", "Petugas 103");
  await page.getByRole("button", { name: "Simpan", exact: true }).click();
  await page.getByText("Pengembalian berhasil diperbarui.").waitFor({ timeout: 8000 });
  const saved = await api(`/returns/${record.id}`);
  assert(JSON.stringify(saved).includes("Petugas 103"), "petugas tidak berubah");
});

await check("semua halaman terbuka tanpa error", async (page) => {
  const first = async (path) => (await api(path)).data[0].id;
  const routes = ["/", "/inventory/components", `/inventory/components/${await first("/inventory/components?size=1")}`,
    "/inventory/items", "/officers", "/borrowers", "/upts", "/borrow/transactions",
    `/borrow/transactions/${await first("/borrow/transactions?size=1")}`, "/borrow/transactions/new",
    "/returns", "/returns/new", "/maintenance", "/handovers", `/handovers/${await first("/handovers?size=1")}`,
    "/handovers/new", "/users", "/activity-logs"];
  for (const route of routes) {
    await page.goto(`${BASE}${route}`);
    await settle(page);
    assert(new URL(page.url()).pathname === route, `${route} dialihkan ke ${page.url()}`);
    assert((await page.locator("#root *").count()) > 20, `${route} kosong`);
    assert(page.errors.length === 0, `${route}: ${page.errors[0]}`);
  }
});

await browser.close();
for (const row of results) console.log(row.join(" | "));
console.log(`${results.filter((r) => r[0] === "PASS").length}/${results.length} lulus`);
process.exit(results.every((r) => r[0] === "PASS") ? 0 : 1);
