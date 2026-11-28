import { useState } from "react";
import { useParams, useNavigate } from "react-router-dom";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { inventoryApi } from "@/api/inventory";
import { useAuth } from "@/contexts/AuthContext";
import PageHeader from "@/components/ui/PageHeader";
import StatusBadge from "@/components/ui/StatusBadge";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import Modal from "@/components/ui/Modal";
import ItemStatusTimeline from "@/components/ItemStatusTimeline";
import { STATUS_LABELS, MONTHS } from "@/lib/constants";
import { ArrowLeft, Calendar, Tag, Wrench, Hash, Layers, Trash2, RefreshCw, Clock, Building, Plus, X } from "lucide-react";
import { toast } from "sonner";
import { fetchAllPages } from "@/lib/fetchAll";
import { snLabel } from "@/lib/formatters";
import { getErrorMessage } from "@/lib/utils";
import Incremental from "@/components/ui/Incremental";

// Status ID mapping (dari seed: Available=1, Broken=4)
const STATUS_IDS = { Available: 1, Broken: 4 };
const TOGGLE_MAP = { Available: 4, Broken: 1 };

/**
 * Halaman detail satu komponen inventaris.
 * Route: /inventory/components/:id
 */
export default function ComponentDetailPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { isAdmin } = useAuth();
  const [deleteItem, setDeleteItem] = useState(null);
  const [togglingItem, setTogglingItem] = useState(null);
  const [historyItem, setHistoryItem] = useState(null);
  const [addItemsOpen, setAddItemsOpen] = useState(false);
  const [newSerialNumbers, setNewSerialNumbers] = useState([""]);
  const [addItemsError, setAddItemsError] = useState("");
  const [addQuantity, setAddQuantity] = useState("1"); // untuk unit tanpa nomor seri

  const { data, isLoading, isError } = useQuery({
    queryKey: ["component", id],
    queryFn: () => inventoryApi.getComponent(Number(id)),
    enabled: !!id,
  });

  // Fetch items
  const { data: itemsRes } = useQuery({
    queryKey: ["items", id],
    queryFn: () => inventoryApi.getItems(Number(id)),
    enabled: !!id,
  });

  const comp = data?.data?.data;
  const items = itemsRes?.data?.data || [];
  const usesSerial = comp?.has_serial_number !== false;

  // Delete item mutation
  const deleteMutation = useMutation({
    mutationFn: (itemId) => inventoryApi.deleteItem(itemId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["items", id] });
      queryClient.invalidateQueries({ queryKey: ["component", id] });
      queryClient.invalidateQueries({ queryKey: ["components"] });
      setDeleteItem(null);
    },
    onError: (err) => toast.error(getErrorMessage(err, "Gagal menghapus barang")),
  });

  // Toggle status item (Available ↔ Broken)
  const toggleStatusMutation = useMutation({
    mutationFn: (item) => {
      const newStatusId = TOGGLE_MAP[item.status];
      return inventoryApi.updateItem(item.id, { status_id: newStatusId });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["items", id] });
      queryClient.invalidateQueries({ queryKey: ["component", id] });
      queryClient.invalidateQueries({ queryKey: ["components"] });
      setTogglingItem(null);
    },
    onError: (err) => {
      setTogglingItem(null);
      toast.error(err?.response?.data?.detail || "Gagal mengubah status barang");
    },
  });

  function handleToggleStatus(item) {
    setTogglingItem(item.id);
    toggleStatusMutation.mutate(item);
  }

  function handleShowHistory(item) {
    setHistoryItem({ item, data: null, loading: true });
    fetchAllPages((params) => inventoryApi.getItemHistory(item.id, params)).then((res) => {
      setHistoryItem((prev) => prev && { ...prev, data: res.data?.data || [], loading: false });
    }).catch(() => {
      setHistoryItem((prev) => prev && { ...prev, data: [], loading: false, error: true });
    });
  }

  // Add items mutation
  const addItemsMutation = useMutation({
    mutationFn: (payload) => inventoryApi.addItems(Number(id), payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["items", id] });
      queryClient.invalidateQueries({ queryKey: ["component", id] });
      queryClient.invalidateQueries({ queryKey: ["components"] });
      setAddItemsOpen(false);
      setNewSerialNumbers([""]);
      setAddQuantity("1");
      setAddItemsError("");
      toast.success("Barang berhasil ditambahkan");
    },
    onError: (err) => {
      setAddItemsError(err?.response?.data?.detail || err?.response?.data?.message || "Gagal menambah barang");
    },
  });

  function handleAddItems() {
    setAddItemsError("");
    if (!usesSerial) {
      const quantity = Number(addQuantity);
      if (!Number.isInteger(quantity) || quantity < 1) {
        setAddItemsError("Jumlah barang minimal 1.");
        return;
      }
      addItemsMutation.mutate({ quantity });
      return;
    }
    const cleaned = newSerialNumbers.map((s) => s.trim()).filter(Boolean);
    if (cleaned.length === 0) {
      setAddItemsError("Minimal 1 nomor seri harus diisi.");
      return;
    }
    const seen = new Set();
    const dupes = [];
    for (const sn of cleaned) {
      if (seen.has(sn)) dupes.push(sn);
      seen.add(sn);
    }
    if (dupes.length > 0) {
      setAddItemsError(`Nomor seri duplikat: ${[...new Set(dupes)].join(", ")}.`);
      return;
    }
    addItemsMutation.mutate({ serial_numbers: cleaned });
  }

  if (isLoading) {
    return (
      <div className="space-y-4">
        <div className="h-6 w-32 animate-pulse rounded bg-gray-200" />
        <div className="h-48 animate-pulse rounded-lg bg-gray-200" />
      </div>
    );
  }

  if (isError || !comp) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-6 text-center text-red-700">
        Gagal memuat data komponen.
        <button onClick={() => navigate("/inventory/components")} className="mt-2 block text-sm underline">Kembali ke daftar</button>
      </div>
    );
  }

  const total = comp.total_quantity ?? 0;

  // Use per-status counts computed by the backend aggregate (single query) instead
  // of re-filtering the paginated/loaded item list in the browser.
  const sc = comp.status_counts || {};
  const availableCount = sc.Available ?? 0;
  const borrowedCount = sc.Borrowed ?? 0;
  const maintenanceCount = sc.Maintenance ?? 0;
  const brokenCount = sc.Broken ?? 0;

  return (
    <div>
      <button onClick={() => navigate(-1)} className="mb-4 flex items-center gap-1 text-sm text-gray-500 hover:text-slate-700">
        <ArrowLeft className="h-4 w-4" /> Kembali
      </button>

      <PageHeader title={comp.item_name} description={`Detail komponen inventaris`} />

      {isAdmin && (
        <div className="mb-4 flex justify-end">
          <button
            onClick={() => { setAddItemsOpen(true); setNewSerialNumbers([""]); setAddQuantity("1"); setAddItemsError(""); }}
            className="inline-flex items-center gap-1.5 rounded-md bg-slate-800 px-3 py-2 text-sm font-medium text-white hover:bg-slate-700"
          >
            <Plus className="h-4 w-4" /> Tambah Barang
          </button>
        </div>
      )}

      {/* Info grid */}
      <div className="mb-6 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <InfoCard icon={Tag} label="Merek / Model" value={[comp.brand, comp.model].filter(Boolean).join(" / ") || "-"} />
        <InfoCard icon={Calendar} label="Supplier" value={comp.supplier || "-"} />
        <InfoCard icon={Wrench} label="Pengadaan" value={comp.procurement_month ? `${MONTHS[comp.procurement_month - 1]} ${comp.procurement_year || ""}` : (comp.procurement_year ? String(comp.procurement_year) : "-")} />
        <InfoCard icon={Hash} label="Nomor Seri" value={comp.serial_number || "-"} />
        <InfoCard icon={Layers} label="Divisi" value={comp.division || "-"} />
        <InfoCard icon={Building} label="Status BMN" value={comp.bmn_status || "BMN Pusat"} />
      </div>

      {/* Stok card */}
      <div className="mb-6 rounded-lg border border-gray-200 bg-white p-5">
        <h3 className="mb-3 text-sm font-semibold text-gray-700">Informasi Stok</h3>
        <div className="flex flex-wrap items-center gap-6">
          <div>
            <p className="text-xs text-gray-500">Total</p>
            <p className="text-2xl font-bold text-slate-800">{total}</p>
          </div>
          <div>
            <p className="text-xs text-gray-500">Tersedia</p>
            <p className={`text-2xl font-bold ${availableCount > 0 ? "text-emerald-600" : "text-red-500"}`}>{availableCount}</p>
          </div>
          <div>
            <p className="text-xs text-gray-500">Dipinjam</p>
            <p className="text-2xl font-bold text-orange-600">{borrowedCount}</p>
          </div>
          <div>
            <p className="text-xs text-gray-500">Rusak</p>
            <p className="text-2xl font-bold text-red-500">{brokenCount}</p>
          </div>
          <div>
            <p className="text-xs text-gray-500">Perbaikan</p>
            <p className="text-2xl font-bold text-blue-600">{maintenanceCount}</p>
          </div>
        </div>
      </div>

      {/* Detail info */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div className="rounded-lg border border-gray-200 bg-white p-4">
          <p className="mb-1 text-xs font-medium uppercase text-gray-500">Supplier</p>
          <p className="text-sm text-slate-700">{comp.supplier || "-"}</p>
        </div>
      </div>

      {/* Spesifikasi */}
      {comp.specifications && (
        <div className="mt-4 rounded-lg border border-gray-200 bg-white p-4">
          <p className="mb-1 text-xs font-medium uppercase text-gray-500">Spesifikasi</p>
          <p className="whitespace-pre-wrap text-sm text-gray-700">{comp.specifications}</p>
        </div>
      )}

      {/* Gambar Komponen */}
      {comp.photo_url && (
        <div className="mt-4 rounded-lg border border-gray-200 bg-white p-4">
          <p className="mb-2 text-xs font-medium uppercase text-gray-500">Gambar Unit</p>
          <img
            src={comp.photo_url}
            alt={comp.item_name}
            className="max-h-80 rounded-md object-contain"
            onError={(e) => { e.target.style.display = "none"; }}
          />
        </div>
      )}

      {comp.notes && (
        <div className="mt-4 rounded-lg border border-gray-200 bg-white p-4">
          <p className="mb-1 text-xs font-medium uppercase text-gray-500">Catatan</p>
          <p className="text-sm text-gray-700">{comp.notes}</p>
        </div>
      )}

      {/* Konfirmasi hapus item */}
      <ConfirmDialog
        open={!!deleteItem}
        onOpenChange={() => setDeleteItem(null)}
        title="Hapus Item"
        message={`Anda akan menghapus item ${snLabel(deleteItem?.serial_number, deleteItem?.id)} dengan status ${STATUS_LABELS[deleteItem?.status] || deleteItem?.status}. Status item akan diubah menjadi "Dihapuskan" dan total quantity unit akan berkurang.`}
        onConfirm={() => deleteItem && deleteMutation.mutate(deleteItem.id)}
        confirmLabel="Hapus"
        variant="danger"
        requirePassword
      />

      {/* Daftar Item (per barang fisik) */}
      {items.length > 0 && (
        <div className="mt-6 rounded-lg border border-gray-200 bg-white">
          <div className="border-b border-gray-100 px-4 py-3">
            <h3 className="text-sm font-semibold text-gray-700">
              Daftar Barang Individual ({items.length} barang)
            </h3>
            <p className="text-xs text-gray-400 mt-0.5">
              Admin dapat mengubah status barang antara Tersedia dan Rusak melalui tombol di kolom Aksi.
            </p>
          </div>
          <div className="overflow-x-auto">
            <Incremental items={items}>
              {(visible, more) => (
                <>
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b border-gray-100 bg-gray-50 text-left">
                        <th className="px-4 py-2 font-semibold text-gray-600 w-16">#</th>
                        <th className="px-4 py-2 font-semibold text-gray-600">Nomor Seri</th>
                        <th className="px-4 py-2 font-semibold text-gray-600">Status</th>
                        {isAdmin && <th className="px-4 py-2 font-semibold text-gray-600 w-24">Aksi</th>}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100">
                      {visible.map((item, idx) => {
                        const canDelete = item.status === "Available" || item.status === "Broken";
                        const canToggle = TOGGLE_MAP[item.status] !== undefined;
                        const isToggling = togglingItem === item.id;
                        return (
                        <tr key={item.id} className="hover:bg-slate-50">
                          <td className="px-4 py-2 text-gray-500">{idx + 1}</td>
                          <td className="px-4 py-2">
                            <span className={`font-mono text-xs ${item.serial_number ? "text-slate-700" : "text-gray-400 italic"}`}>
                              {item.serial_number || (usesSerial ? "Belum diisi" : "Tanpa SN")}
                            </span>
                          </td>
                          <td className="px-4 py-2">
                            <StatusBadge type="status" value={item.status} />
                          </td>
                          {isAdmin && (
                            <td className="px-4 py-2">
                              <div className="flex items-center gap-1">
                                {/* Tombol toggle status */}
                                <button
                                  onClick={() => handleToggleStatus(item)}
                                  disabled={!canToggle || isToggling}
                                  title={canToggle
                                    ? `Ubah ke ${STATUS_LABELS[TOGGLE_MAP[item.status] === STATUS_IDS.Available ? "Available" : "Broken"]}`
                                    : "Status tidak bisa diubah manual"}
                                  className="rounded-md p-1 text-blue-600 hover:bg-blue-50 disabled:cursor-not-allowed disabled:opacity-30"
                                >
                                  <RefreshCw className={`h-4 w-4 ${isToggling ? "animate-spin" : ""}`} />
                                </button>
                                {/* Tombol hapus */}
                                <button
                                  onClick={() => setDeleteItem(item)}
                                  disabled={!canDelete}
                                  title={canDelete ? "Hapus item" : "Item tidak bisa dihapus (hanya Tersedia & Rusak)"}
                                  className="rounded-md p-1 text-red-600 hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-30"
                                >
                                  <Trash2 className="h-4 w-4" />
                                </button>
                                {/* Tombol riwayat */}
                                <button
                                  onClick={(e) => { e.stopPropagation(); handleShowHistory(item); }}
                                  className="rounded-md p-1 text-gray-500 hover:bg-gray-100"
                                  title="Lihat riwayat status"
                                >
                                  <Clock className="h-4 w-4" />
                                </button>
                              </div>
                            </td>
                          )}
                        </tr>
                      )})}
                    </tbody>
                  </table>
                  {more}
                </>
              )}
            </Incremental>
          </div>
        </div>
      )}

      {/* Modal Riwayat Status */}
      {historyItem && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40"
          onClick={() => setHistoryItem(null)}>
          <div className="w-full max-w-md max-h-[70vh] overflow-y-auto rounded-lg bg-white p-5 shadow-xl"
            onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between mb-3">
              <h3 className="text-sm font-semibold text-gray-800">
                Riwayat Status: {snLabel(historyItem.item.serial_number, historyItem.item.id)}
              </h3>
              <button onClick={() => setHistoryItem(null)}
                className="text-gray-400 hover:text-gray-600 text-lg leading-none">&times;</button>
            </div>
            <ItemStatusTimeline
              history={historyItem.data || []}
              loading={historyItem.loading}
              error={historyItem.error}
            />
          </div>
        </div>
      )}

      {/* Modal Tambah Barang */}
      <Modal
        open={addItemsOpen}
        onClose={() => { setAddItemsOpen(false); setAddItemsError(""); }}
        title="Tambah Barang"
        maxWidth="max-w-lg"
      >
        <div className="space-y-4">
          <p className="text-sm text-gray-600">
            {usesSerial
              ? "Masukkan nomor seri untuk barang baru. Nomor seri tidak boleh sama dengan yang sudah ada pada unit ini."
              : "Unit ini tidak memakai nomor seri. Isi jumlah barang yang ditambahkan."}
          </p>
          {!usesSerial && (
            <div>
              <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="add_quantity">Jumlah Barang</label>
              <input id="add_quantity" type="number" min={1} value={addQuantity}
                onChange={(e) => setAddQuantity(e.target.value)}
                className="w-32 rounded-md border border-gray-300 px-3 py-2 text-sm outline-none focus:ring-1 focus:ring-slate-400" />
            </div>
          )}
          {usesSerial && newSerialNumbers.map((sn, idx) => (
            <div key={idx} className="flex items-center gap-2">
              <span className="w-6 text-right text-xs font-medium text-gray-400">{idx + 1}.</span>
              <input
                type="text"
                value={sn}
                onChange={(e) => setNewSerialNumbers((prev) => prev.map((x, i) => (i === idx ? e.target.value : x)))}
                placeholder={`SN barang ke-${idx + 1}`}
                className="flex-1 rounded-md border border-gray-300 px-2.5 py-1.5 font-mono text-xs outline-none focus:ring-1 focus:ring-slate-400"
              />
              {newSerialNumbers.length > 1 && (
                <button
                  type="button"
                  onClick={() => setNewSerialNumbers((prev) => prev.filter((_, i) => i !== idx))}
                  className="rounded-md p-1 text-gray-400 hover:bg-gray-100 hover:text-red-500"
                  title="Hapus baris"
                >
                  <X className="h-4 w-4" />
                </button>
              )}
            </div>
          ))}
          {usesSerial && (
            <button
              type="button"
              onClick={() => setNewSerialNumbers((prev) => [...prev, ""])}
              className="inline-flex items-center gap-1.5 rounded-md border border-dashed border-gray-300 px-3 py-1.5 text-sm text-gray-600 hover:bg-gray-50"
            >
              <Plus className="h-4 w-4" /> Tambah Baris
            </button>
          )}
          {addItemsError && (
            <p className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{addItemsError}</p>
          )}
          <div className="flex justify-end gap-3 pt-2">
            <button
              type="button"
              onClick={() => { setAddItemsOpen(false); setAddItemsError(""); }}
              className="rounded-md border border-gray-300 px-4 py-2 text-sm text-gray-700 hover:bg-gray-50"
            >
              Batal
            </button>
            <button
              type="button"
              onClick={handleAddItems}
              disabled={addItemsMutation.isPending}
              className="inline-flex items-center gap-1 rounded-md bg-slate-800 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {addItemsMutation.isPending ? "Menyimpan..." : "Simpan"}
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

/** Kartu info kecil dalam grid */
function InfoCard({ icon: Icon, label, value, onClick }) {
  return (
    <div className={`rounded-lg border border-gray-200 bg-white p-4 ${onClick ? "cursor-pointer hover:border-blue-300 hover:shadow-sm" : ""}`} onClick={onClick}>
      <div className="mb-2 flex items-center gap-2">
        <Icon className="h-4 w-4 text-gray-400" />
        <p className="text-xs font-medium uppercase text-gray-500">{label}</p>
      </div>
      <p className="text-sm font-medium text-slate-700">{value}</p>
    </div>
  );
}
