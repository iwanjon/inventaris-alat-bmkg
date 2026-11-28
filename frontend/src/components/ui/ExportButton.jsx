import { useState } from "react";
import { FileDown, FileSpreadsheet, Loader2 } from "lucide-react";
import { toast } from "sonner";

/**
 * Tombol export data tabel ke PDF atau Excel.
 * Mendukung data langsung (array) atau fungsi async fetchData untuk mengambil seluruh data lintas halaman.
 *
 * @param {object} props
 * @param {object[]} [props.data]       - Array data langsung (fallback)
 * @param {() => Promise<object[]>} [props.fetchData] - Fungsi async pengambil seluruh data filter
 * @param {object[]} props.columns     - Definisi kolom: [{ key, header, render? }]
 * @param {string}   props.filename    - Nama file (tanpa ekstensi)
 * @param {"pdf"|"excel"|"csv"} props.type - Jenis export
 * @param {string}   [props.title]     - Judul laporan (hanya untuk PDF)
 */
export default function ExportButton({ data, fetchData, columns, filename, type, title }) {
  const [isExporting, setIsExporting] = useState(false);

  const icon = isExporting ? (
    <Loader2 className="h-4 w-4 animate-spin text-slate-500" />
  ) : type === "pdf" ? (
    <FileDown className="h-4 w-4" />
  ) : (
    <FileSpreadsheet className="h-4 w-4" />
  );

  const label = isExporting ? "Mengekspor..." : LABELS[type];

  async function handleExport() {
    if (isExporting) return;

    if (fetchData) {
      try {
        setIsExporting(true);
        const rows = await fetchData();
        if (!rows || rows.length === 0) {
          toast.info("Tidak ada data untuk diekspor");
          return;
        }
        await exportRows(rows);
        const txCount = rows.filter((r) => !r._isSubRow).length;
        toast.success(`Berhasil mengekspor ${txCount} data (${type.toUpperCase()})`);
      } catch (err) {
        console.error("Export error:", err);
        toast.error("Gagal mengekspor data: " + (err.message || "Terjadi kesalahan"));
      } finally {
        setIsExporting(false);
      }
    } else if (data && data.length > 0) {
      try {
        await exportRows(data);
      } catch (err) {
        console.error("Export error:", err);
        toast.error("Gagal mengekspor data: " + (err.message || "Terjadi kesalahan"));
      }
    }
  }

  function exportRows(rows) {
    if (type === "pdf") return exportPDF(rows, columns, filename, title);
    if (type === "csv") return exportCSV(rows, columns, filename);
    return exportExcel(rows, columns, filename);
  }

  const isDisabled = isExporting || (!fetchData && (!data || data.length === 0));

  return (
    <button
      type="button"
      onClick={handleExport}
      disabled={isDisabled}
      className="flex items-center gap-1.5 rounded-md border border-gray-300 bg-white px-3 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-50 active:bg-gray-100 transition-colors disabled:cursor-not-allowed disabled:opacity-50 shadow-sm"
      title={`Ekspor seluruh data ke ${LABELS[type]}`}
    >
      {icon} {label}
    </button>
  );
}

const LABELS = { pdf: "PDF", excel: "Excel", csv: "CSV" };

/** Baris tabel ({ judul kolom: isi }) untuk Excel dan CSV */
function toSheetRows(data, columns) {
  return data.map((row) => {
    const obj = {};
    columns.forEach((col) => {
      const val = col.render ? col.render(row) : row[col.key];
      obj[col.header] = typeof val === "object" && val?.props?.children ? String(val.props.children) : (val ?? "");
    });
    return obj;
  });
}

/** Teks yang diawali = + - @ akan dijalankan Excel sebagai rumus; beri tanda kutip di depannya. */
function asPlainText(value) {
  return typeof value === "string" && value !== "-" && /^[=+\-@\t\r]/.test(value) ? `'${value}` : value;
}

/** Export data ke CSV (UTF-8, pemisah koma) */
async function exportCSV(data, columns, filename) {
  const XLSX = await import("xlsx"); // pustaka besar: diunduh saat dipakai
  const rows = toSheetRows(data, columns).map((row) =>
    Object.fromEntries(Object.entries(row).map(([key, value]) => [key, asPlainText(value)]))
  );
  const csv = XLSX.utils.sheet_to_csv(XLSX.utils.json_to_sheet(rows));
  // BOM di awal agar Excel membaca huruf non-ASCII dengan benar
  const url = URL.createObjectURL(new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `${filename}.csv`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Export data ke PDF */
async function exportPDF(data, columns, filename, title) {
  const [{ jsPDF }, { default: autoTable }] = await Promise.all([import("jspdf"), import("jspdf-autotable")]);
  const useLandscape = columns.length > 7;
  const doc = new jsPDF({
    orientation: useLandscape ? "landscape" : "portrait",
    unit: "mm",
    format: "a4",
  });
  doc.setFontSize(14);
  doc.text(title || "Laporan BMKG", 14, 15);
  doc.setFontSize(10);
  doc.text(`Tanggal: ${new Date().toLocaleDateString("id-ID")}`, 14, 22);

  const head = [columns.map((c) => c.header)];
  const body = [];

  data.forEach((row) => {
    if (row._isSubRow) {
      // Baris sub-row (hanya kolom yang TIDAK di-span oleh baris induk)
      const subCells = [];
      columns.forEach((col) => {
        if (!row._spanKeys || !row._spanKeys.includes(col.key)) {
          const val = col.render ? col.render(row) : row[col.key];
          subCells.push(typeof val === "object" && val?.props?.children ? String(val.props.children) : (val ?? ""));
        }
      });
      body.push(subCells);
    } else if (row._rowSpan && row._rowSpan > 1) {
      // Baris induk dengan rowSpan
      const mainCells = [];
      columns.forEach((col) => {
        const val = col.render ? col.render(row) : row[col.key];
        const textVal = typeof val === "object" && val?.props?.children ? String(val.props.children) : (val ?? "");
        if (row._spanKeys && row._spanKeys.includes(col.key)) {
          mainCells.push({
            content: textVal,
            rowSpan: row._rowSpan,
            styles: { valign: "middle" },
          });
        } else {
          mainCells.push(textVal);
        }
      });
      body.push(mainCells);
    } else {
      // Baris biasa (1 transaksi 1 baris)
      const cells = columns.map((col) => {
        const val = col.render ? col.render(row) : row[col.key];
        if (typeof val === "object" && val?.props?.children) return String(val.props.children);
        return val ?? "";
      });
      body.push(cells);
    }
  });

  autoTable(doc, {
    head,
    body,
    startY: 28,
    styles: { fontSize: useLandscape ? 7 : 8, cellPadding: 1.5, overflow: "linebreak", valign: "middle" },
    headStyles: { fillColor: [30, 41, 59] },
    columnStyles: { text: { cellWidth: "wrap" } },
  });
  doc.save(`${filename}.pdf`);
}

/** Export data ke Excel */
async function exportExcel(data, columns, filename) {
  const XLSX = await import("xlsx");
  const ws = XLSX.utils.json_to_sheet(toSheetRows(data, columns));

  // Buat merge range untuk baris yang memiliki _rowSpan
  const merges = [];
  data.forEach((row, idx) => {
    const rIndex = idx + 1; // 1-based index (0 adalah header tabel)
    if (row._rowSpan && row._rowSpan > 1) {
      columns.forEach((col, cIdx) => {
        if (row._spanKeys && row._spanKeys.includes(col.key)) {
          merges.push({
            s: { r: rIndex, c: cIdx },
            e: { r: rIndex + row._rowSpan - 1, c: cIdx },
          });
        }
      });
    }
  });

  if (merges.length > 0) {
    ws["!merges"] = merges;
  }

  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, "Data");
  XLSX.writeFile(wb, `${filename}.xlsx`);
}
