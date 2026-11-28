import { useState, useEffect } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { borrowApi } from "@/api/borrow";
import { inventoryApi } from "@/api/inventory";
import { uploadPhoto } from "@/api/upload";
import PageHeader from "@/components/ui/PageHeader";
import StatusBadge from "@/components/ui/StatusBadge";
import { ArrowLeft, Search, Plus, Trash2, Loader2, Camera, X } from "lucide-react";
import { STATUS_LABELS } from "@/lib/constants";
import { snLabel, todayLocal } from "@/lib/formatters";
import SearchSelect, { useSelectedRow } from "@/components/ui/SearchSelect";
import Incremental from "@/components/ui/Incremental";
import { borrowerSource, officerWithNipSource } from "@/lib/selectSources";

/**
 * Halaman form peminjaman — multi-komponen dengan pilihan SN.
 * Mendukung mode tambah (create) dan edit (update):
 * - Menunggu: semua field bisa diedit (peminjam, tanggal, petugas, barang).
 * - Dipinjam: hanya tanggal kembali & petugas yang bisa diedit.
 */
export default function TransactionFormPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { id: editId } = useParams();
  const isEdit = !!editId;

  // Step state
  const [borrowerId, setBorrowerId] = useState("");
  const [borrowDate, setBorrowDate] = useState(todayLocal());
  const [returnDate, setReturnDate] = useState("");
  const [officerId, setOfficerId] = useState("");
  const [cart, setCart] = useState([]); // [{ component, selectedItems: [{id, serial_number}] }]
  const [compSearch, setCompSearch] = useState("");
  const [debouncedCompSearch, setDebouncedCompSearch] = useState("");
  const [serverError, setServerError] = useState("");
  const [photoFile, setPhotoFile] = useState(null);
  const [photoPreview, setPhotoPreview] = useState("");
  const [photoUrl, setPhotoUrl] = useState("");
  const [uploading, setUploading] = useState(false);
  const [editStatus, setEditStatus] = useState(""); // status transaksi saat edit
  const [loadingEdit, setLoadingEdit] = useState(false);
  const [description, setDescription] = useState("");
  const [purpose, setPurpose] = useState("");

  // SN selection modal state
  const [snModalComp, setSnModalComp] = useState(null); // component shown in the SN picker
  const [selectedSns, setSelectedSns] = useState(new Set()); // selected item IDs

  // Debounce the unit search so the server is only hit after the user pauses typing.
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedCompSearch(compSearch), 300);
    return () => clearTimeout(timer);
  }, [compSearch]);

  // Fetch components for search
  const { data: compsRes } = useQuery({
    queryKey: ["components", "search", debouncedCompSearch],
    queryFn: () => inventoryApi.getComponents({ size: 20, search: debouncedCompSearch || undefined }),
    enabled: debouncedCompSearch.length > 1,
  });

  // Fetch Available items for the SN picker, cached per component (no re-fetch on reopen).
  const { data: itemsRes, isLoading: itemsLoading } = useQuery({
    queryKey: ["component-items", "Available", snModalComp?.id],
    queryFn: () => inventoryApi.getItems(snModalComp.id, { status: "Available" }),
    enabled: !!snModalComp,
  });

  const pendingCompItems = itemsRes?.data?.data || [];

  const searchedComps = compsRes?.data?.data || [];

  // Load transaksi saat mode edit
  useEffect(() => {
    if (!editId) return;
    setLoadingEdit(true);
    borrowApi.getTransaction(editId).then((res) => {
      const tx = res?.data?.data;
      if (!tx) return;
      setEditStatus(tx.status);
      setBorrowerId(tx.borrower?.id ? String(tx.borrower.id) : "");
      setBorrowDate(tx.borrow_date || "");
      setReturnDate(tx.expected_return_date || "");
      setOfficerId(tx.issued_by ? String(tx.issued_by) : (tx.officer?.id ? String(tx.officer.id) : ""));
      setPhotoUrl(tx.photo || "");
      setDescription(tx.item_description || "");
      setPurpose(tx.purpose || "");
      setCart((tx.details || []).map((d) => ({
        component: d.component,
        selectedItems: (d.selected_items || []).map((si) => ({ id: si.id, serial_number: si.serial_number })),
      })));
    }).catch((err) => {
      setServerError(err?.response?.data?.detail || "Gagal memuat data transaksi");
    }).finally(() => setLoadingEdit(false));
  }, [editId]);

  const isBorrowedEdit = isEdit && editStatus === "Borrowed";

  /** Open the SN picker modal for a component (items are loaded by a cached query). */
  function openSnModal(comp) {
    setSnModalComp(comp);
    setSelectedSns(new Set());
  }

  /** Toggle SN selection */
  function toggleSn(itemId) {
    const next = new Set(selectedSns);
    if (next.has(itemId)) next.delete(itemId);
    else next.add(itemId);
    setSelectedSns(next);
  }

  const allSnsSelected = pendingCompItems.every((it) => selectedSns.has(it.id));

  /** Centang semua SN di modal */
  function selectAllSns() {
    setSelectedSns(new Set(pendingCompItems.map((it) => it.id)));
  }

  /** Hapus semua centang di modal */
  function clearSnSelection() {
    setSelectedSns(new Set());
  }

  /** Confirm the selected SNs and add them to the cart. */
  function confirmSnSelection() {
    if (!snModalComp) return;
    const chosen = pendingCompItems.filter((it) => selectedSns.has(it.id));
    if (chosen.length === 0) return;

    const exists = cart.find((c) => c.component.id === snModalComp.id);
    if (exists) {
      // Merge with the existing items.
      const mergedItems = [...exists.selectedItems];
      for (const it of chosen) {
        if (!mergedItems.find((m) => m.id === it.id)) {
          mergedItems.push({ id: it.id, serial_number: it.serial_number });
        }
      }
      setCart(cart.map((c) =>
        c.component.id === snModalComp.id
          ? { ...c, selectedItems: mergedItems }
          : c
      ));
    } else {
      setCart([...cart, {
        component: snModalComp,
        selectedItems: chosen.map((it) => ({ id: it.id, serial_number: it.serial_number })),
      }]);
    }
    setSnModalComp(null);
    setCompSearch("");
  }

  /** Hapus satu SN dari cart */
  function removeSnFromCart(cartIdx, itemIdx) {
    const updated = cart.map((c, i) => {
      if (i !== cartIdx) return c;
      const newItems = c.selectedItems.filter((_, j) => j !== itemIdx);
      if (newItems.length === 0) return null; // akan dihapus
      return { ...c, selectedItems: newItems };
    }).filter(Boolean);
    setCart(updated);
  }

  /** Hapus seluruh komponen dari cart */
  function removeFromCart(idx) {
    setCart(cart.filter((_, i) => i !== idx));
  }

  /** Submit transaksi */
  const mutation = useMutation({
    mutationFn: ({ photo_url }) => {
      const common = {
        issued_by: officerId ? Number(officerId) : undefined,
        expected_return_date: returnDate,
        photo: photo_url,
      };
      if (isEdit) {
        if (isBorrowedEdit) {
          // Dipinjam: hanya metadata (tanggal kembali & petugas)
          return borrowApi.updateTransaction(Number(editId), {
            issued_by: officerId ? Number(officerId) : undefined,
            expected_return_date: returnDate,
          });
        }
        // Menunggu: full edit
        return borrowApi.updateTransaction(Number(editId), {
          borrower_id: Number(borrowerId),
          issued_by: officerId ? Number(officerId) : undefined,
          borrow_date: borrowDate,
          expected_return_date: returnDate,
          photo: photo_url,
          item_description: description,
          purpose: purpose,
          details: cart.map((c) => ({
            inventory_component_id: c.component.id,
            quantity: c.selectedItems.length,
            inventory_item_ids: c.selectedItems.map((it) => it.id),
          })),
        });
      }
      return borrowApi.createTransaction({
        borrower_id: Number(borrowerId),
        ...common,
        borrow_date: borrowDate,
        item_description: description,
        purpose: purpose,
        details: cart.map((c) => ({
          inventory_component_id: c.component.id,
          quantity: c.selectedItems.length,
          inventory_item_ids: c.selectedItems.map((it) => it.id),
        })),
      });
    },
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["transactions"] });
      navigate(`/borrow/transactions/${isEdit ? editId : res.data.data.id}`);
    },
    onError: (err) => {
      const detail = err.response?.data?.detail;
      const msg = typeof detail === 'string' ? detail : (detail?.message || err.response?.data?.message || "Gagal menyimpan transaksi");
      setServerError(msg);
    },
  });

  async function handleUpload() {
    if (!photoFile) return "";
    setUploading(true);
    try {
      const result = await uploadPhoto(photoFile);
      setPhotoUrl(result.url);
      return result.url;
    } catch (err) {
      setServerError("Gagal mengunggah foto: " + (err.response?.data?.detail || err.message));
      throw err;
    } finally {
      setUploading(false);
    }
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setServerError("");

    if (isBorrowedEdit) {
      // Dipinjam: hanya tanggal kembali yang wajib
      if (!returnDate) return setServerError("Tanggal rencana kembali wajib diisi");
      mutation.mutate({ photo_url: undefined });
      return;
    }

    if (!borrowerId) return setServerError("Pilih peminjam terlebih dahulu");
    if (!returnDate) return setServerError("Tanggal rencana kembali wajib diisi");
    if (returnDate < borrowDate) return setServerError("Tanggal kembali tidak boleh sebelum tanggal pinjam");
    if (cart.length === 0) return setServerError("Tambahkan minimal 1 unit dengan SN yang dipilih");
    if (!description.trim()) return setServerError("Deskripsi barang wajib diisi");
    if (!purpose.trim()) return setServerError("Tujuan barang wajib diisi");

    let finalPhotoUrl = photoUrl;
    if (photoFile && !photoUrl) {
      try {
        finalPhotoUrl = await handleUpload();
      } catch {
        return;
      }
    }

    mutation.mutate({ photo_url: finalPhotoUrl || undefined });
  }

  const selectedBorrower = useSelectedRow(borrowerSource, borrowerId);

  return (
    <div>
      <button onClick={() => navigate("/borrow/transactions")} className="mb-4 flex items-center gap-1 text-sm text-gray-500 hover:text-slate-700">
        <ArrowLeft className="h-4 w-4" /> Kembali
      </button>

      <PageHeader
        title={isEdit ? "Edit Peminjaman" : "Peminjaman Baru"}
        description={isBorrowedEdit
          ? "Barang sudah dipinjam — hanya tanggal kembali & petugas yang bisa diubah."
          : isEdit
            ? "Perbaiki data transaksi peminjaman."
            : "Proses peminjaman inventaris: pilih peminjam, komponen dengan SN spesifik, dan tanggal"}
      />

      {loadingEdit ? (
        <div className="flex items-center gap-2 py-10 text-sm text-gray-500">
          <Loader2 className="h-4 w-4 animate-spin" /> Memuat data transaksi...
        </div>
      ) : (
      <form onSubmit={handleSubmit} className="space-y-6">
        {serverError && (
          <div className="whitespace-pre-line rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{serverError}</div>
        )}

        {/* === STEP 1: Pilih Peminjam === */}
        <div className="rounded-lg border border-gray-200 bg-white p-4">
          <h3 className="mb-3 text-sm font-semibold text-gray-700">1. Pilih Peminjam</h3>
          <div className="flex flex-wrap items-center gap-3">
            <SearchSelect source={borrowerSource} value={borrowerId} onChange={setBorrowerId}
              placeholder="Pilih peminjam..." disabled={isBorrowedEdit} className="w-full sm:w-72" />
            {selectedBorrower && (
              <div className="flex items-center gap-2 text-sm text-gray-600">
                <span className="text-gray-400">{selectedBorrower.institution || "Tanpa instansi"}</span>
                <StatusBadge type="borrower" value={selectedBorrower.borrower_type} />
              </div>
            )}
          </div>
        </div>

        {/* === Deskripsi & Tujuan Peminjaman === */}
        <div className="rounded-lg border border-gray-200 bg-white p-4">
          <h3 className="mb-3 text-sm font-semibold text-gray-700">Deskripsi & Tujuan Peminjaman</h3>
          <div className="space-y-4">
            <div>
              <label className="mb-1 block text-xs font-medium text-gray-600">
                Deskripsi Barang <span className="text-red-500">*</span>
              </label>
              <textarea rows={3} value={description} onChange={(e) => setDescription(e.target.value)}
                disabled={isBorrowedEdit}
                placeholder="Contoh: Suku cadang sistem observasi gempa bumi (peralatan komunikasi)"
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-slate-400 disabled:cursor-not-allowed disabled:bg-gray-100 disabled:text-gray-500" />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-gray-600">
                Tujuan Barang <span className="text-red-500">*</span>
              </label>
              <textarea rows={2} value={purpose} onChange={(e) => setPurpose(e.target.value)}
                disabled={isBorrowedEdit}
                placeholder="Contoh: Pemeliharaan site InaTEWS"
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-slate-400 disabled:cursor-not-allowed disabled:bg-gray-100 disabled:text-gray-500" />
            </div>
          </div>
        </div>

        {/* === STEP 2: Petugas + Cart === */}
        <div className="rounded-lg border border-gray-200 bg-white p-4">
          <div className="mb-4">
            <label className="mb-1 block text-xs font-medium text-gray-600">Petugas yang Mengeluarkan</label>
            <SearchSelect source={officerWithNipSource} value={officerId} onChange={setOfficerId}
              placeholder="Pilih petugas (opsional)..." className="w-full sm:w-96" />
            <p className="mt-0.5 text-xs text-gray-400">Nama petugas yang menyerahkan barang ke peminjam</p>
          </div>

          <h3 className="mb-3 text-sm font-semibold text-gray-700">
            {isBorrowedEdit ? "Barang yang Dipinjam" : "2. Tambah Unit (pilih per SN)"}
          </h3>

          {/* Search bar */}
          {!isBorrowedEdit && (
          <div className="relative mb-4">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
            <input type="text" placeholder="Cari unit (nama, merek, SN)..." value={compSearch}
              onChange={(e) => setCompSearch(e.target.value)}
              className="w-full rounded-md border border-gray-300 py-2 pl-9 pr-3 text-sm outline-none focus:ring-2 focus:ring-slate-400" />
          </div>
          )}

          {/* Search results */}
          {!isBorrowedEdit && compSearch.length > 1 && searchedComps.length > 0 && (
            <div className="mb-4 max-h-48 overflow-y-auto rounded-md border border-gray-200">
              {searchedComps.map((comp) => (
                <div key={comp.id} className="flex items-center justify-between border-b border-gray-100 px-3 py-2 text-sm last:border-0">
                  <div>
                    <p className="font-medium text-slate-700">{comp.item_name}</p>
                    <p className="text-xs text-gray-400">{comp.brand || "-"} | Tersedia: <span className="font-semibold text-emerald-600">{comp.available_quantity ?? 0}</span></p>
                  </div>
                  <button type="button" onClick={() => openSnModal(comp)}
                    className="flex items-center gap-1 rounded-md bg-slate-100 px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-200">
                    <Plus className="h-3 w-3" /> Pilih SN
                  </button>
                </div>
              ))}
            </div>
          )}

          {/* Cart items */}
          {cart.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-gray-100 bg-gray-50 text-left">
                    <th className="px-3 py-2 font-semibold text-gray-600">Unit</th>
                    <th className="px-3 py-2 font-semibold text-gray-600">SN Dipilih</th>
                    <th className="px-3 py-2 font-semibold text-gray-600">Jumlah</th>
                    <th className="px-3 py-2 font-semibold text-gray-600"></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {cart.map((c, idx) => (
                    <tr key={c.component.id}>
                      <td className="px-3 py-2">
                        <p className="font-medium text-slate-800">{c.component.item_name}</p>
                        <p className="text-xs text-gray-400">{c.component.brand || "-"}</p>
                      </td>
                      <td className="px-3 py-2">
                        <div className="flex flex-wrap gap-1">
                          <Incremental items={c.selectedItems}>
                            {(visible, more) => (
                              <>
                                {visible.map((it, snIdx) => (
                                  <span key={it.id} className="inline-flex items-center gap-0.5 rounded bg-blue-50 px-1.5 py-0.5 text-xs font-mono text-blue-700">
                                    {snLabel(it.serial_number, it.id)}
                                    {!isBorrowedEdit && (
                                      <button type="button" onClick={() => removeSnFromCart(idx, snIdx)}
                                        className="ml-0.5 text-blue-400 hover:text-red-500">&times;</button>
                                    )}
                                  </span>
                                ))}
                                {more}
                              </>
                            )}
                          </Incremental>
                          {!isBorrowedEdit && (
                            <button type="button" onClick={() => openSnModal(c.component)}
                              className="inline-flex items-center gap-0.5 rounded px-1 py-0.5 text-xs text-blue-500 hover:bg-blue-50">
                              <Plus className="h-3 w-3" /> Tambah SN
                            </button>
                          )}
                        </div>
                      </td>
                      <td className="px-3 py-2">
                        <span className="font-medium">{c.selectedItems.length}</span>
                      </td>
                      <td className="px-3 py-2">
                        {!isBorrowedEdit && (
                          <button type="button" onClick={() => removeFromCart(idx)}
                            className="rounded-md p-1 text-red-500 hover:bg-red-50">
                            <Trash2 className="h-4 w-4" />
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-2 text-xs text-gray-500">
                Total: {cart.length} jenis unit, {cart.reduce((sum, c) => sum + c.selectedItems.length, 0)} item
              </p>
            </div>
          )}

          {cart.length === 0 && !compSearch && (
            <p className="py-4 text-center text-sm text-gray-400">Ketik nama unit di atas untuk mencari dan menambahkannya ke daftar pinjaman.</p>
          )}
        </div>

        {/* === STEP 3: Tanggal === */}
        <div className="rounded-lg border border-gray-200 bg-white p-4">
          <h3 className="mb-3 text-sm font-semibold text-gray-700">3. Tanggal Peminjaman</h3>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-gray-600">Tanggal Pinjam</label>
              <input type="date" value={borrowDate} onChange={(e) => setBorrowDate(e.target.value)}
                disabled={isBorrowedEdit}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-slate-400 disabled:cursor-not-allowed disabled:bg-gray-100 disabled:text-gray-500" />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-gray-600">Rencana Kembali <span className="text-red-500">*</span></label>
              <input type="date" value={returnDate} onChange={(e) => setReturnDate(e.target.value)}
                min={borrowDate}
                className={`w-full rounded-md border px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-slate-400 ${!returnDate && serverError ? "border-red-400" : "border-gray-300"}`} />
            </div>
          </div>
        </div>

        {/* === STEP 4: Foto Dokumentasi === */}
        <div className="rounded-lg border border-gray-200 bg-white p-4">
          <h3 className="mb-3 text-sm font-semibold text-gray-700 flex items-center gap-1.5">
            <Camera className="h-4 w-4 text-gray-400" /> 4. Foto Dokumentasi (Opsional)
          </h3>
          <p className="mb-3 text-xs text-gray-500">Upload foto saat barang diserahkan kepada peminjam.</p>
          <div className="flex flex-wrap items-start gap-4">
            <div>
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm text-gray-600 hover:bg-gray-50">
                <Camera className="h-4 w-4" />
                <span>{photoFile ? "Ganti Foto" : "Pilih Foto"}</span>
                <input type="file" accept="image/jpeg,image/png,image/webp"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (!file) return;
                    setPhotoFile(file);
                    setPhotoPreview(URL.createObjectURL(file));
                    setPhotoUrl("");
                  }}
                  className="hidden" />
              </label>
            </div>
            {photoPreview && (
              <div className="relative inline-block">
                <img src={photoPreview} alt="Preview" className="h-24 w-24 rounded-md border border-gray-200 object-cover" />
                <button type="button" onClick={() => { setPhotoFile(null); setPhotoPreview(""); setPhotoUrl(""); }}
                  className="absolute -right-1.5 -top-1.5 rounded-full bg-red-500 p-0.5 text-white hover:bg-red-600">
                  <X className="h-3 w-3" />
                </button>
              </div>
            )}
            {uploading && (
              <span className="flex items-center gap-1 text-sm text-blue-600"><Loader2 className="h-3 w-3 animate-spin" /> Mengunggah...</span>
            )}
          </div>
        </div>

        {/* Submit */}
        <div className="flex justify-end gap-3">
          <button type="button" onClick={() => navigate("/borrow/transactions")}
            className="rounded-md border border-gray-300 px-4 py-2 text-sm text-gray-700 hover:bg-gray-50">Batal</button>
          <button type="submit" disabled={mutation.isPending}
            className="flex items-center gap-1 rounded-md bg-slate-800 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-60">
            {mutation.isPending ? <><Loader2 className="h-4 w-4 animate-spin" /> Memproses...</> : isEdit ? "Simpan Perubahan" : "Proses Peminjaman"}
          </button>
        </div>
      </form>
      )}

      {/* Modal pilih SN */}
      {snModalComp && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
          <div className="w-full max-w-md rounded-lg bg-white p-6 shadow-xl">
            <h3 className="mb-2 text-base font-semibold text-slate-800">
              Pilih Nomor Seri: {snModalComp.item_name}
            </h3>
            <p className="mb-4 text-xs text-gray-500">
              {snModalComp.brand || "-"} | Tersedia: {snModalComp.available_quantity ?? 0} | Pilih SN yang akan dipinjam.
            </p>

            {itemsLoading ? (
              <p className="py-6 text-center text-sm text-gray-400">
                <Loader2 className="mr-1 inline h-4 w-4 animate-spin" /> Memuat SN...
              </p>
            ) : pendingCompItems.length === 0 ? (
              <p className="py-6 text-center text-sm text-gray-400">Tidak ada item tersedia untuk unit ini.</p>
            ) : (
              <>
                <div className="mb-2 flex items-center justify-end gap-4">
                  <button type="button" onClick={selectAllSns} disabled={allSnsSelected}
                    className="text-xs font-medium text-blue-600 hover:underline disabled:cursor-not-allowed disabled:text-gray-300 disabled:no-underline">
                    Pilih semua ({pendingCompItems.length})
                  </button>
                  <button type="button" onClick={clearSnSelection} disabled={selectedSns.size === 0}
                    className="text-xs font-medium text-blue-600 hover:underline disabled:cursor-not-allowed disabled:text-gray-300 disabled:no-underline">
                    Batal pilih semua
                  </button>
                </div>
                <div className="mb-4 max-h-56 overflow-y-auto rounded-md border border-gray-200">
                  <Incremental items={pendingCompItems}>
                    {(visible, more) => (
                      <>
                        {visible.map((it) => (
                          <label key={it.id}
                            className={`flex cursor-pointer items-center gap-3 border-b border-gray-100 px-3 py-2 text-sm last:border-0 hover:bg-slate-50 ${
                              selectedSns.has(it.id) ? "bg-blue-50" : ""
                            }`}>
                            <input type="checkbox" checked={selectedSns.has(it.id)}
                              onChange={() => toggleSn(it.id)}
                              className="h-4 w-4 rounded border-gray-300 text-slate-800 focus:ring-slate-400" />
                            <span className="font-mono text-xs text-slate-700">{snLabel(it.serial_number, it.id)}</span>
                            <span className="ml-auto text-xs text-emerald-600">{STATUS_LABELS[it.status] || it.status}</span>
                          </label>
                        ))}
                        {more}
                      </>
                    )}
                  </Incremental>
                </div>
              </>
            )}

            <div className="flex justify-between items-center">
              <p className="text-xs text-gray-500">
                {selectedSns.size} barang dipilih
              </p>
              <div className="flex gap-2">
                <button type="button" onClick={() => setSnModalComp(null)}
                  className="rounded-md border border-gray-300 px-3 py-1.5 text-sm text-gray-600 hover:bg-gray-50">Batal</button>
                <button type="button" onClick={confirmSnSelection}
                  disabled={selectedSns.size === 0}
                  className="rounded-md bg-slate-800 px-3 py-1.5 text-sm font-medium text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50">
                  Tambah ke Daftar
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
