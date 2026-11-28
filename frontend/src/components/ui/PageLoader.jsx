/** Tampil sebentar selagi kode halaman diunduh. */
export default function PageLoader() {
  return (
    <div className="flex h-64 items-center justify-center" role="status" aria-label="Memuat halaman">
      <div className="h-8 w-8 animate-spin rounded-full border-4 border-slate-300 border-t-slate-600" />
    </div>
  );
}
