import { useRef } from "react";
import { FileUp } from "lucide-react";

/**
 * Tombol ikon untuk memilih dokumen tertandatangan (PDF atau gambar) pada baris tabel.
 * Klik tidak ikut membuka baris. File yang sama bisa dipilih lagi.
 *
 * @param {object} props
 * @param {(file: File) => void} props.onFile
 */
export default function UploadDocumentButton({ onFile }) {
  const inputRef = useRef(null);
  return (
    <button type="button" onClick={(e) => { e.stopPropagation(); inputRef.current?.click(); }}
      className="rounded-md p-1 text-purple-600 hover:bg-purple-50" title="Unggah Dokumen Tertandatangan">
      <FileUp className="h-4 w-4" />
      <input type="file" ref={inputRef} accept=".pdf,.png,.jpg,.jpeg" className="hidden"
        onClick={(e) => e.stopPropagation()}
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = "";
          if (file) onFile(file);
        }} />
    </button>
  );
}
