import { useState } from "react";

/**
 * Menampilkan daftar panjang sedikit demi sedikit, agar browser tidak harus
 * menggambar ribuan baris sekaligus. Data lengkap tetap ada: pilihan, hitungan,
 * dan penyimpanan mencakup semuanya.
 *
 * @param {object} props
 * @param {object[]} props.items
 * @param {number} [props.step] - Jumlah baris per langkah
 * @param {(visible: object[], more: React.ReactNode) => React.ReactNode} props.children
 */
export default function Incremental({ items, step = 100, children }) {
  const [limit, setLimit] = useState(step);
  const hidden = Math.max(0, items.length - limit);
  const more = hidden > 0 && (
    <button type="button" onClick={() => setLimit(limit + step)}
      className="my-1 block w-full rounded-md px-3 py-1.5 text-center text-xs font-medium text-blue-600 hover:bg-blue-50">
      Tampilkan {Math.min(step, hidden)} lagi ({hidden} belum tampil)
    </button>
  );
  return children(hidden > 0 ? items.slice(0, limit) : items, more);
}
