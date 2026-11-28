// Penggabungan halaman (dipakai dropdown dan ekspor). Tidak butuh server: node --test fetchAll.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { fetchAllPages } from "../src/lib/fetchAll.js";

/** Tiruan endpoint daftar berhalaman; `calls` mencatat parameter tiap permintaan. */
function fakeList(rows) {
  const calls = [];
  const list = async (params) => {
    calls.push(params);
    const { page, size } = params;
    return {
      data: {
        data: rows.slice((page - 1) * size, page * size),
        meta: { page, size, total: rows.length, total_pages: Math.max(1, Math.ceil(rows.length / size)) },
      },
    };
  };
  return { list, calls };
}

const rows = (count) => Array.from({ length: count }, (_, i) => ({ id: i + 1 }));

test("satu halaman: satu permintaan, filter diteruskan", async () => {
  const { list, calls } = fakeList(rows(3));
  const res = await fetchAllPages(list, { status: "Borrowed" });
  assert.equal(res.data.data.length, 3);
  assert.deepEqual(calls, [{ status: "Borrowed", page: 1, size: 100 }]);
});

test("lebih dari batas ekspor: semua halaman digabung berurutan", async () => {
  const { list, calls } = fakeList(rows(25001));
  const res = await fetchAllPages(list, {}, 10000);
  assert.equal(calls.length, 3);
  assert.deepEqual(res.data.data, rows(25001));
});

test("data yang bergeser antar halaman tidak tampil dua kali", async () => {
  const list = async ({ page }) => ({
    data: { data: page === 1 ? [{ id: 3 }, { id: 2 }] : [{ id: 2 }, { id: 1 }], meta: { total_pages: 2 } },
  });
  const res = await fetchAllPages(list, {}, 2);
  assert.deepEqual(res.data.data.map((row) => row.id), [3, 2, 1]);
});

test("kegagalan di halaman mana pun diteruskan sebagai error", async () => {
  const list = async ({ page }) => {
    if (page === 2) throw new Error("gagal");
    return { data: { data: [{ id: 1 }], meta: { total_pages: 2 } } };
  };
  await assert.rejects(fetchAllPages(list), /gagal/);
});
