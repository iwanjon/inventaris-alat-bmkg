/** Unduhan file dari browser. */

/**
 * Simpan isi file sebagai unduhan.
 * @param {BlobPart[]} parts - Isi file
 * @param {string} filename
 * @param {string} type - Jenis file (MIME)
 */
export function saveFile(parts, filename, type) {
  const url = URL.createObjectURL(new Blob(parts, { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  // Beri waktu browser mulai mengunduh sebelum alamatnya dilepas
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/**
 * Unduh PDF dari permintaan API (responseType "blob").
 * @param {Promise<{data: Blob}>} request
 * @param {string} filename
 * @returns {Promise<void>} Gagal jika permintaan gagal; halaman memilih cara menampilkannya
 */
export function downloadPdf(request, filename) {
  return request.then((res) => saveFile([res.data], filename, "application/pdf"));
}
