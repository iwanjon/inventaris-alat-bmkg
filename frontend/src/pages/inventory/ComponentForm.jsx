import { useState, useEffect } from "react";
import { useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import Modal from "@/components/ui/Modal";
import { Loader2, Hash, Camera, X } from "lucide-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { inventoryApi } from "@/api/inventory";
import { uploadPhoto } from "@/api/upload";
import { MONTHS } from "@/lib/constants";
import Incremental from "@/components/ui/Incremental";

/** Schema validasi form komponen */
const componentSchema = z.object({
  item_name: z.string().min(1, "Nama unit wajib diisi").max(100, "Maksimal 100 karakter"),
  brand: z.string().min(1, "Merek wajib diisi").max(100, "Maksimal 100 karakter"),
  model: z.string().min(1, "Model wajib diisi").max(100, "Maksimal 100 karakter"),
  procurement_year: z
    .string()
    .min(1, "Tahun pengadaan wajib diisi")
    .refine((v) => /^\d{4}$/.test(v), "Format tahun tidak valid (contoh: 2024)"),
  procurement_month: z.string().min(1, "Bulan pengadaan wajib diisi"),
  supplier: z.string().max(150).optional().or(z.literal("")),
  total_quantity: z.coerce.number().min(1, "Jumlah minimal 1"),
  specifications: z.string().optional().or(z.literal("")),
  division: z.enum(["Gempa Bumi", "Tsunami", "Percepatan Tanah"], { required_error: "Divisi wajib dipilih" }),
  notes: z.string().optional().or(z.literal("")),
});

/**
 * Form tambah/edit komponen inventaris.
 */
export default function ComponentForm({ open, onClose, editData, onSuccess }) {
  const queryClient = useQueryClient();
  const isEdit = !!editData;

  const {
    register, handleSubmit, reset, control,
    formState: { errors },
  } = useForm({
    resolver: zodResolver(componentSchema),
    defaultValues: { item_name: "", brand: "", model: "",
      procurement_year: "", procurement_month: "", supplier: "", total_quantity: 1, specifications: "", division: "Gempa Bumi", notes: "" },
  });

  const watchedQuantity = useWatch({ control, name: "total_quantity" }) || 1;
  const [serialNumbers, setSerialNumbers] = useState([{ id: null, sn: "" }]);
  const [snError, setSnError] = useState("");
  // Apakah barang unit ini punya nomor seri; bawaan Ya agar SN tidak terlewat
  const [usesSerial, setUsesSerial] = useState(true);

  // Photo state
  const [photoFile, setPhotoFile] = useState(null);
  const [photoPreview, setPhotoPreview] = useState("");
  const [photoFullUrl, setPhotoFullUrl] = useState("");
  const [photoAbsPath, setPhotoAbsPath] = useState("");
  const [uploading, setUploading] = useState(false);

  useEffect(() => {
    setUsesSerial(editData ? editData.has_serial_number !== false : true);
    setSnError("");
    if (editData) {
      reset({
        item_name: editData.item_name || "",
        brand: editData.brand || "",
        model: editData.model || "",
        procurement_year: editData.procurement_year ? String(editData.procurement_year) : "",
        procurement_month: editData.procurement_month ? String(editData.procurement_month) : "",
        supplier: editData.supplier || "",
        total_quantity: editData.total_quantity || 1,
        specifications: editData.specifications || "",
        division: editData.division || "Gempa Bumi",
        bmn_status: editData.bmn_status || "BMN Pusat",
        notes: editData.notes || "",
      });
      // The list response no longer embeds items, so fetch them to pre-fill the SN inputs.
      inventoryApi.getItems(editData.id).then((res) => {
        const items = res?.data?.data || [];
        setSerialNumbers(items.map((it) => ({ id: it.id, sn: it.serial_number || "" })));
      }).catch(() => setSerialNumbers([{ id: null, sn: "" }]));
      setPhotoFile(null);
      setPhotoPreview("");
      setPhotoFullUrl(editData.photo_url || "");
      setPhotoAbsPath(editData.photo_path || "");
    } else {
      reset({ item_name: "", brand: "", model: "",
        procurement_year: "", procurement_month: "", supplier: "", total_quantity: 1, specifications: "", division: "Gempa Bumi", bmn_status: "BMN Pusat", notes: "" });
      setSerialNumbers([{ id: null, sn: "" }]);
      setPhotoFile(null);
      setPhotoPreview("");
      setPhotoFullUrl("");
      setPhotoAbsPath("");
    }
  }, [editData, reset, open]);

  useEffect(() => {
    if (isEdit) return; // edit mode: SN list is driven by fetched items, not quantity
    const qty = Number(watchedQuantity) || 1;
    setSerialNumbers((prev) => {
      if (prev.length === qty) return prev;
      const arr = prev.slice(0, qty);
      while (arr.length < qty) arr.push({ id: null, sn: "" });
      return arr;
    });
  }, [watchedQuantity, isEdit]);

  async function handleUploadPhoto() {
    if (!photoFile) return { full_url: photoFullUrl, absolute_path: photoAbsPath };
    setUploading(true);
    try {
      const result = await uploadPhoto(photoFile);
      setPhotoFullUrl(result.full_url);
      setPhotoAbsPath(result.absolute_path);
      return result;
    } catch (err) {
      throw err;
    } finally {
      setUploading(false);
    }
  }

  const mutation = useMutation({
    mutationFn: async (data) => {
      let finalPhoto = { full_url: photoFullUrl, absolute_path: photoAbsPath };
      if (photoFile && !photoFullUrl) {
        finalPhoto = await handleUploadPhoto();
      }
      const payload = {
        ...data,
        bmn_status: data.bmn_status || "BMN Pusat",
        has_serial_number: usesSerial,
        procurement_year: data.procurement_year ? Number(data.procurement_year) : undefined,
        procurement_month: data.procurement_month ? Number(data.procurement_month) : undefined,
        photo_url: finalPhoto.full_url || undefined,
        photo_path: finalPhoto.absolute_path || undefined,
      };
      if (isEdit) {
        // Jumlah tidak bisa diubah di form ini, jadi tidak dikirim. Nilai di form bisa
        // sudah usang (atau 1 untuk unit berjumlah 0) dan akan mengubah jumlah barang.
        delete payload.total_quantity;
        // Edit mode: send serial number updates for existing items (by id)
        if (usesSerial) {
          payload.items = serialNumbers.map((x) => ({ id: x.id, serial_number: x.sn.trim() || null }));
        }
      } else if (usesSerial) {
        // Create mode: send serial numbers for the new items
        payload.serial_numbers = serialNumbers.map((x) => x.sn.trim() || null);
      }
      return isEdit
        ? inventoryApi.updateComponent(editData.id, payload)
        : inventoryApi.createComponent(payload);
    },
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ["components"] }); onSuccess?.(); },
  });

  function onSubmit(data) {
    setSnError("");
    if (!usesSerial) {
      mutation.mutate(data);
      return;
    }

    // Validasi SN: tidak boleh kosong, bukan "-", dan tidak boleh duplikat
    const trimmedSns = serialNumbers.map((x) => x.sn.trim());
    const emptyIndexes = [];
    const seen = new Set();
    const dupes = new Set();

    trimmedSns.forEach((sn, i) => {
      if (!sn || sn === "-") emptyIndexes.push(i + 1);
      else if (seen.has(sn)) dupes.add(sn);
      else seen.add(sn);
    });

    if (emptyIndexes.length > 0) {
      setSnError(`Nomor seri barang ke-${emptyIndexes.join(", ")} belum diisi.`);
      return;
    }
    if (dupes.size > 0) {
      setSnError(`Serial number duplikat: ${[...dupes].join(", ")}. Setiap SN harus unik.`);
      return;
    }

    mutation.mutate(data);
  }

  return (
    <Modal open={open} onClose={onClose} title={isEdit ? "Edit Unit" : "Tambah Unit"} maxWidth="max-w-xl">
      <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
        {/* Nama + Merek */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700">Nama Unit <span className="text-red-500">*</span></label>
            <input type="text" placeholder="Contoh: UPS CTBTO" className={`w-full rounded-md border px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-slate-400 ${errors.item_name ? "border-red-400" : "border-gray-300"}`} {...register("item_name")} />
            {errors.item_name && <p className="mt-1 text-xs text-red-500">{errors.item_name.message}</p>}
          </div>
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700">Merek <span className="text-red-500">*</span></label>
            <input type="text" placeholder="Contoh: APC" className={`w-full rounded-md border px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-slate-400 ${errors.brand ? "border-red-400" : "border-gray-300"}`} {...register("brand")} />
            {errors.brand && <p className="mt-1 text-xs text-red-500">{errors.brand.message}</p>}
          </div>
        </div>

        {/* Model */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700">Model <span className="text-red-500">*</span></label>
            <input type="text" placeholder="Contoh: Smart UPS - Battery Pack" className={`w-full rounded-md border px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-slate-400 ${errors.model ? "border-red-400" : "border-gray-300"}`} {...register("model")} />
            {errors.model && <p className="mt-1 text-xs text-red-500">{errors.model.message}</p>}
          </div>
        </div>

        {/* Spesifikasi (optional) */}
        <div>
          <label className="mb-1 block text-sm font-medium text-gray-700">Spesifikasi</label>
          <textarea rows={4} placeholder="Masukkan spesifikasi teknis komponen... (opsional)" className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-slate-400" {...register("specifications")} />
        </div>

        {/* Divisi & Status BMN */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700">Divisi <span className="text-red-500">*</span></label>
            <select className={`w-full rounded-md border px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-slate-400 ${errors.division ? "border-red-400" : "border-gray-300"}`} {...register("division")}>
              <option value="Gempa Bumi">Gempa Bumi</option>
              <option value="Tsunami">Tsunami</option>
              <option value="Percepatan Tanah">Percepatan Tanah</option>
            </select>
            {errors.division && <p className="mt-1 text-xs text-red-500">{errors.division.message}</p>}
          </div>
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700">Status BMN</label>
            <input
              type="text"
              readOnly
              className="w-full rounded-md border border-gray-200 bg-gray-100 px-3 py-2 text-sm font-medium text-gray-600 cursor-not-allowed outline-none"
              {...register("bmn_status")}
            />
            <p className="mt-1 text-[11px] text-gray-400">Default BMN Pusat (statis)</p>
          </div>
        </div>

        {/* Tahun + Bulan Pengadaan */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700">Tahun Pengadaan <span className="text-red-500">*</span></label>
            <input type="text" placeholder="Contoh: 2024" maxLength={4} className={`w-full rounded-md border px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-slate-400 ${errors.procurement_year ? "border-red-400" : "border-gray-300"}`} {...register("procurement_year")} />
            {errors.procurement_year && <p className="mt-1 text-xs text-red-500">{errors.procurement_year.message}</p>}
          </div>
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700">Bulan Pengadaan <span className="text-red-500">*</span></label>
            <select className={`w-full rounded-md border px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-slate-400 ${errors.procurement_month ? "border-red-400" : "border-gray-300"}`} {...register("procurement_month")}>
              <option value="">Pilih Bulan</option>
              {MONTHS.map((m, i) => (
                <option key={i + 1} value={i + 1}>{m}</option>
              ))}
            </select>
            {errors.procurement_month && <p className="mt-1 text-xs text-red-500">{errors.procurement_month.message}</p>}
          </div>
        </div>

        {/* Supplier */}
        <div>
          <label className="mb-1 block text-sm font-medium text-gray-700">Supplier</label>
          <input type="text" placeholder="Contoh: CTBTO" className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-slate-400" {...register("supplier")} />
        </div>

        {/* Nomor seri: dipakai atau tidak */}
        <fieldset>
          <legend className="mb-1 block text-sm font-medium text-gray-700">
            Apakah barang ini memiliki Nomor Seri? <span className="text-red-500">*</span>
          </legend>
          <div className="space-y-1.5">
            {[
              { value: true, label: "Ya", hint: "setiap barang wajib diisi nomor serinya" },
              { value: false, label: "Tidak", hint: "contoh: kabel, adaptor, baut" },
            ].map((option) => (
              <label key={option.label} className="flex cursor-pointer items-center gap-2 text-sm text-gray-700">
                <input type="radio" name="uses_serial" checked={usesSerial === option.value}
                  onChange={() => { setUsesSerial(option.value); setSnError(""); }}
                  className="h-4 w-4" />
                <span className="font-medium">{option.label}</span>
                <span className="text-xs text-gray-400">{option.hint}</span>
              </label>
            ))}
          </div>
        </fieldset>

        {/* Jumlah */}
        <div>
          <label className="mb-1 block text-sm font-medium text-gray-700">Jumlah Total <span className="text-red-500">*</span></label>
          <input
            type="number"
            min={1}
            readOnly={isEdit}
            className={`w-full rounded-md border px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-slate-400 ${isEdit ? "border-gray-200 bg-gray-100 text-gray-600 cursor-not-allowed" : "border-gray-300"} ${errors.total_quantity ? "border-red-400" : ""}`}
            {...register("total_quantity")}
          />
          {isEdit && <p className="mt-1 text-[11px] text-gray-400">Jumlah total tidak bisa diubah di sini. Gunakan "Tambah Barang" di halaman detail unit.</p>}
          {errors.total_quantity && <p className="mt-1 text-xs text-red-500">{errors.total_quantity.message}</p>}
        </div>

        {/* Gambar Unit */}
        <div>
          <label className="mb-1 block text-sm font-medium text-gray-700">Gambar</label>
          <p className="mb-2 text-xs text-gray-500">Upload foto/gambar komponen (opsional).</p>
          <div className="flex flex-wrap items-start gap-4">
            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm text-gray-600 hover:bg-gray-50">
              <Camera className="h-4 w-4" />
              <span>{photoFile || photoFullUrl ? "Ganti Gambar" : "Pilih Gambar"}</span>
              <input type="file" accept="image/jpeg,image/png,image/webp"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (!file) return;
                  setPhotoFile(file);
                  setPhotoPreview(URL.createObjectURL(file));
                  setPhotoFullUrl("");
                  setPhotoAbsPath("");
                }}
                className="hidden" />
            </label>
            {(photoPreview || photoFullUrl) && (
              <div className="relative inline-block">
                <img src={photoPreview || photoFullUrl} alt="Pratinjau" className="h-24 w-24 rounded-md border border-gray-200 object-cover" />
                <button type="button" onClick={() => { setPhotoFile(null); setPhotoPreview(""); setPhotoFullUrl(""); setPhotoAbsPath(""); }}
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

        {/* Input Serial Number per barang */}
        {!usesSerial && (
          <p className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-gray-600">
            {isEdit
              ? "Barang unit ini disimpan tanpa nomor seri."
              : `${Number(watchedQuantity) || 1} barang tanpa nomor seri akan dibuat.`}
          </p>
        )}

        {usesSerial && watchedQuantity > 0 && (
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-4">
            <h4 className="mb-3 text-sm font-semibold text-gray-700 flex items-center gap-1.5">
              <Hash className="h-4 w-4 text-gray-400" /> Nomor Seri per Barang <span className="text-red-500">*</span> ({serialNumbers.length} barang)
            </h4>
            <p className="mb-3 text-xs text-gray-500">
              {isEdit
                ? "Ubah nomor seri setiap barang yang sudah ada."
                : "Wajib diisi. Isi serial number untuk setiap barang fisik."}
            </p>
            <div className="max-h-36 overflow-y-auto rounded-md border border-gray-200 bg-white p-2">
              <Incremental items={serialNumbers}>
                {(visible, more) => (
                  <>
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                      {visible.map((entry, idx) => (
                        <div key={idx} className="flex items-center gap-2">
                          <span className="w-6 text-xs font-medium text-gray-400 text-right">{idx + 1}.</span>
                          <input
                            type="text"
                            value={entry.sn}
                            onChange={(e) => {
                              setSerialNumbers((prev) =>
                                prev.map((x, i) => (i === idx ? { ...x, sn: e.target.value } : x))
                              );
                            }}
                            placeholder={`SN barang ke-${idx + 1}`}
                            className="flex-1 rounded-md border border-gray-300 px-2.5 py-1.5 text-xs outline-none focus:ring-1 focus:ring-slate-400 font-mono"
                            required={!isEdit}
                          />
                        </div>
                      ))}
                    </div>
                    {more}
                  </>
                )}
              </Incremental>
            </div>
            {snError && (
              <p className="mt-2 text-xs text-red-500">{snError}</p>
            )}
          </div>
        )}

        {/* Catatan */}
        <div>
          <label className="mb-1 block text-sm font-medium text-gray-700">Catatan</label>
          <textarea rows={3} placeholder="Opsional" className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-slate-400" {...register("notes")} />
        </div>

        {mutation.isError && (
          <div className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{mutation.error?.response?.data?.message || mutation.error?.response?.data?.detail || "Gagal menyimpan data"}</div>
        )}

        <div className="flex justify-end gap-3 pt-2">
          <button type="button" onClick={onClose} className="rounded-md border border-gray-300 px-4 py-2 text-sm text-gray-700 hover:bg-gray-50">Batal</button>
          <button type="submit" disabled={mutation.isPending} className="flex items-center gap-1 rounded-md bg-slate-800 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-60">
            {mutation.isPending ? <><Loader2 className="h-4 w-4 animate-spin" /> Menyimpan...</> : isEdit ? "Simpan Perubahan" : "Tambah Komponen"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
