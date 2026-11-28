import { useState } from "react";
import { Loader2 } from "lucide-react";
import Incremental from "@/components/ui/Incremental";
import { STATUS_LABELS } from "@/lib/constants";
import { snLabel } from "@/lib/formatters";

const LINK_BUTTON =
  "text-xs font-medium text-blue-600 hover:underline disabled:cursor-not-allowed disabled:text-gray-300 disabled:no-underline";

/**
 * Jendela memilih barang (nomor seri) dari satu unit, dipakai form peminjaman dan pelimpahan.
 * Pilihan disimpan di dalam komponen; render ulang dengan `key` baru untuk memulai dari kosong.
 *
 * @param {object} props
 * @param {string} props.title
 * @param {string} [props.subtitle]
 * @param {object[]} props.items - Barang yang boleh dipilih
 * @param {boolean} [props.loading]
 * @param {string} props.emptyText
 * @param {boolean} [props.showStatus] - Tampilkan status di setiap baris
 * @param {string} props.confirmLabel
 * @param {(count: number) => string} props.countText
 * @param {() => void} props.onClose
 * @param {(chosen: object[]) => void} props.onConfirm - Barang yang dipilih, sesuai urutan daftar
 */
export default function SerialPicker({
  title, subtitle, items, loading = false, emptyText, showStatus = false,
  confirmLabel, countText, onClose, onConfirm,
}) {
  const [selected, setSelected] = useState(() => new Set());
  const allSelected = items.every((it) => selected.has(it.id));

  function toggle(itemId) {
    const next = new Set(selected);
    if (next.has(itemId)) next.delete(itemId);
    else next.add(itemId);
    setSelected(next);
  }

  function confirm() {
    const chosen = items.filter((it) => selected.has(it.id));
    if (chosen.length > 0) onConfirm(chosen);
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
      <div className="w-full max-w-md rounded-lg bg-white p-6 shadow-xl">
        <h3 className="mb-2 text-base font-semibold text-slate-800">{title}</h3>
        {subtitle && <p className="mb-4 text-xs text-gray-500">{subtitle}</p>}

        {loading ? (
          <p className="py-6 text-center text-sm text-gray-400">
            <Loader2 className="mr-1 inline h-4 w-4 animate-spin" /> Memuat SN...
          </p>
        ) : items.length === 0 ? (
          <p className="py-6 text-center text-sm text-gray-400">{emptyText}</p>
        ) : (
          <>
            <div className="mb-2 flex items-center justify-end gap-4">
              <button type="button" onClick={() => setSelected(new Set(items.map((it) => it.id)))}
                disabled={allSelected} className={LINK_BUTTON}>
                Pilih semua ({items.length})
              </button>
              <button type="button" onClick={() => setSelected(new Set())} disabled={selected.size === 0}
                className={LINK_BUTTON}>
                Batal pilih semua
              </button>
            </div>
            <div className="mb-4 max-h-56 overflow-y-auto rounded-md border border-gray-200">
              <Incremental items={items}>
                {(visible, more) => (
                  <>
                    {visible.map((it) => (
                      <label key={it.id}
                        className={`flex cursor-pointer items-center gap-3 border-b border-gray-100 px-3 py-2 text-sm last:border-0 hover:bg-slate-50 ${
                          selected.has(it.id) ? "bg-blue-50" : ""
                        }`}>
                        <input type="checkbox" checked={selected.has(it.id)} onChange={() => toggle(it.id)}
                          className="h-4 w-4 rounded border-gray-300 text-slate-800 focus:ring-slate-400" />
                        <span className="font-mono text-xs text-slate-700">{snLabel(it.serial_number, it.id)}</span>
                        {showStatus && (
                          <span className="ml-auto text-xs text-emerald-600">{STATUS_LABELS[it.status] || it.status}</span>
                        )}
                      </label>
                    ))}
                    {more}
                  </>
                )}
              </Incremental>
            </div>
          </>
        )}

        <div className="flex items-center justify-between">
          <p className="text-xs text-gray-500">{countText(selected.size)}</p>
          <div className="flex gap-2">
            <button type="button" onClick={onClose}
              className="rounded-md border border-gray-300 px-3 py-1.5 text-sm text-gray-600 hover:bg-gray-50">Batal</button>
            <button type="button" onClick={confirm} disabled={selected.size === 0}
              className="rounded-md bg-slate-800 px-3 py-1.5 text-sm font-medium text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50">
              {confirmLabel}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
