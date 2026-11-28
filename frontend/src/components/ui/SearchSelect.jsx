import { useEffect, useRef, useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, Loader2, X } from "lucide-react";
import { cn } from "@/lib/utils";

// Diawali nama kelompok data, sehingga invalidateQueries(["borrowers"]) dsb. ikut berlaku
const oneKey = (source, id) => [source.group, "select", "one", String(id)];

/** Data satu pilihan menurut ID (untuk menampilkan pilihan yang sudah tersimpan). */
export function useSelectedRow(source, value) {
  const { data } = useQuery({
    queryKey: oneKey(source, value),
    queryFn: () => source.one(value),
    enabled: !!value,
    staleTime: 2 * 60_000,
  });
  return value ? data?.data?.data ?? null : null;
}

/**
 * Dropdown dengan pencarian di server: hanya hasil yang cocok yang diambil,
 * bukan seluruh data.
 *
 * @param {object} props
 * @param {object} props.source        - Sumber data, lihat lib/selectSources.js
 * @param {string|number} props.value  - ID terpilih ("" jika belum ada)
 * @param {(value: string, row: object|null) => void} props.onChange
 * @param {string} props.placeholder   - Teks saat belum ada pilihan
 * @param {string} [props.ariaLabel]   - Nama dropdown (bawaan: placeholder)
 * @param {boolean} [props.disabled]
 * @param {boolean} [props.invalid]    - Tampilkan garis merah
 * @param {string} [props.className]
 */
export default function SearchSelect({
  source, value, onChange, placeholder, ariaLabel, disabled = false, invalid = false, className,
}) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [search, setSearch] = useState("");
  const [active, setActive] = useState(0);
  const rootRef = useRef(null);
  const queryClient = useQueryClient();
  const selected = useSelectedRow(source, value);

  // Server baru dihubungi setelah pengguna berhenti mengetik
  useEffect(() => {
    const timer = setTimeout(() => { setSearch(text.trim()); setActive(0); }, 300);
    return () => clearTimeout(timer);
  }, [text]);

  const { data, isFetching, isError } = useQuery({
    queryKey: [source.group, "select", "list", source.name, search],
    queryFn: () => source.list(search),
    enabled: open,
    staleTime: 0, // ambil ulang setiap kali dibuka
    placeholderData: keepPreviousData,
  });
  const rows = data?.data?.data || [];
  const total = data?.data?.meta?.total ?? rows.length;

  useEffect(() => {
    if (!open) return;
    const closeOutside = (event) => {
      if (!rootRef.current?.contains(event.target)) setOpen(false);
    };
    document.addEventListener("mousedown", closeOutside);
    return () => document.removeEventListener("mousedown", closeOutside);
  }, [open]);

  function toggle() {
    setText("");
    setSearch("");
    setActive(0);
    setOpen((current) => !current);
  }

  function choose(row) {
    queryClient.setQueryData(oneKey(source, row.id), { data: { data: row } }); // nama langsung tampil
    onChange(String(row.id), row);
    setOpen(false);
  }

  function handleKeyDown(event) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((index) => Math.min(index + 1, rows.length - 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((index) => Math.max(index - 1, 0));
    } else if (event.key === "Enter") {
      event.preventDefault(); // jangan mengirim form
      if (rows[active]) choose(rows[active]);
    } else if (event.key === "Escape") {
      setOpen(false);
    }
  }

  const label = value ? (selected ? source.label(selected) : "Memuat...") : placeholder;

  return (
    <div ref={rootRef} className={cn("relative", className)}>
      <button type="button" onClick={toggle} disabled={disabled}
        aria-haspopup="listbox" aria-expanded={open} aria-label={ariaLabel || placeholder}
        className={cn(
          "flex w-full items-center justify-between gap-2 rounded-md border bg-white px-3 py-2 text-left text-sm outline-none focus:ring-2 focus:ring-slate-400 disabled:cursor-not-allowed disabled:bg-gray-100 disabled:text-gray-500",
          invalid ? "border-red-400" : "border-gray-300",
          value && !disabled ? "pr-14" : "pr-8",
        )}>
        <span className={cn("truncate", !value && "text-gray-500")}>{label}</span>
      </button>
      <ChevronDown className="pointer-events-none absolute right-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
      {value && !disabled && (
        <button type="button" onClick={() => { onChange("", null); setOpen(false); }} title="Kosongkan pilihan"
          className="absolute right-8 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600">
          <X className="h-3.5 w-3.5" />
        </button>
      )}

      {open && (
        <div className="absolute left-0 top-full z-30 mt-1 w-full min-w-[16rem] rounded-md border border-gray-200 bg-white shadow-lg">
          <div className="relative border-b border-gray-100 p-2">
            <input type="text" autoFocus value={text} onChange={(e) => setText(e.target.value)} onKeyDown={handleKeyDown}
              placeholder="Ketik untuk mencari..." aria-label={`Cari ${source.title}`}
              className="w-full rounded-md border border-gray-300 px-2.5 py-1.5 text-sm outline-none focus:ring-1 focus:ring-slate-400" />
            {isFetching && <Loader2 className="absolute right-4 top-1/2 h-4 w-4 -translate-y-1/2 animate-spin text-gray-400" />}
          </div>
          <ul role="listbox" className="max-h-56 overflow-y-auto py-1">
            {rows.map((row, index) => (
              <li key={row.id} role="option" aria-selected={String(row.id) === String(value)}
                onMouseEnter={() => setActive(index)}
                // memilih pada onClick, agar klik tidak "tembus" menutup jendela di belakangnya
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => choose(row)}
                className={cn(
                  "cursor-pointer px-3 py-1.5 text-sm",
                  index === active && "bg-slate-100",
                  String(row.id) === String(value) && "font-semibold",
                )}>
                {source.label(row)}
              </li>
            ))}
          </ul>
          {isError && <p className="px-3 py-2 text-xs text-red-600">Gagal memuat data.</p>}
          {!isError && !isFetching && rows.length === 0 && <p className="px-3 py-2 text-xs text-gray-400">Tidak ditemukan.</p>}
          {total > rows.length && (
            <p className="border-t border-gray-100 px-3 py-1.5 text-xs text-gray-400">
              Menampilkan {rows.length} dari {total}. Ketik untuk mencari yang lain.
            </p>
          )}
        </div>
      )}
    </div>
  );
}
