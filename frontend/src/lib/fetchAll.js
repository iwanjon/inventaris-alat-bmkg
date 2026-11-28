/**
 * Mengambil SEMUA halaman dari endpoint daftar (untuk dropdown dan ekspor),
 * sehingga data tidak terpotong oleh batas jumlah per halaman.
 *
 * Hasilnya berbentuk sama dengan respons satu halaman, jadi pemanggil tetap
 * membaca `res.data.data`.
 *
 * @param {(params: object) => Promise} listFn - Fungsi API daftar
 * @param {object} [params] - Filter tambahan
 * @param {number} [size] - Jumlah per permintaan (tidak boleh melebihi batas server)
 */
export async function fetchAllPages(listFn, params = {}, size = 100) {
  const first = await listFn({ ...params, page: 1, size });
  const totalPages = first.data?.meta?.total_pages || 1;
  if (totalPages <= 1) return first;

  const rows = [...(first.data?.data || [])];
  for (let page = 2; page <= totalPages; page++) {
    const res = await listFn({ ...params, page, size });
    rows.push(...(res.data?.data || []));
  }

  // Data baru yang masuk saat pengambilan berlangsung bisa menggeser halaman
  const unique = [...new Map(rows.map((row) => [row.id, row])).values()];
  return { ...first, data: { ...first.data, data: unique } };
}
