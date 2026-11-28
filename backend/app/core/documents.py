"""Generate dokumen verifikasi (Berita Acara Serah Terima Barang) dalam bentuk PDF.

Dokumen terdiri atas 2 bagian (atau lebih halaman jika lampiran panjang):
1. Kop BMKG, judul BAST, tanggal, identitas kedua pihak, Pasal 1-3, pernyataan
   penutup, dan kolom tanda tangan.
2. Lampiran daftar barang (No, Nama Barang, Merk, Type, Jumlah, Serial Number,
   ditambah kolom Kondisi untuk pengembalian) beserta kolom tanda tangan.

Deskripsi barang dan tujuan peminjaman diambil dari transaksi peminjaman
(field `item_description` dan `purpose`), bukan teks hardcode.
"""
import math
import struct
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import CellBordersLayout

from app.core.constants import MONTHS_ID
from app.services.serial_numbers import NO_SERIAL

ASSETS_DIR = Path(__file__).resolve().parent.parent.parent / "assets"
LOGO_PATH = ASSETS_DIR / "logo_bmkg.png"

TITLE_BORROW = "BERITA ACARA SERAH TERIMA BARANG"
TITLE_RETURN = "BERITA ACARA SERAH TERIMA BARANG (PENGEMBALIAN)"
TITLE_HANDOVER = "BERITA ACARA SERAH TERIMA BARANG (PELIMPAHAN)"

ARTICLE_3_TEXT = (
    "Lampiran Berita Acara Serah Terima yang ditandatangani oleh PIHAK PERTAMA dan "
    "PIHAK KEDUA, merupakan bagian yang tidak terpisahkan dalam Berita Acara ini."
)
CLOSING_TEXT = (
    "Demikian Serah Terima Barang ini kami selenggarakan dengan seksama dan dalam keadaan "
    "sebenarnya pada hari dan tanggal tersebut di atas untuk dipergunakan sebagaimana perlunya. "
    "Berita Acara Serah Terima ini akan ditinjau kembali apabila dikemudian hari ternyata "
    "terdapat kekeliruan."
)
# Tinggi minimum (mm) agar blok tanda tangan tidak terpotong antar halaman
SIGNATURE_BLOCK_HEIGHT = 46


def _format_date_id(d):
    if not d:
        return "-"
    return f"{d.day} {MONTHS_ID[d.month - 1]} {d.year}"


def _png_size(path) -> tuple | None:
    """Baca dimensi (width, height) dalam piksel dari file PNG."""
    try:
        with open(path, "rb") as f:
            data = f.read(26)
        if data[:8] != b"\x89PNG\r\n\x1a\n":
            return None
        w, h = struct.unpack(">II", data[16:24])
        return w, h
    except Exception:
        return None


class BASTPDF(FPDF):
    """PDF BAST dengan header kop dan footer nomor halaman."""

    def header(self):
        # Kop hanya ditampilkan di halaman pertama
        if self.page_no() > 1:
            return
        if LOGO_PATH.exists():
            size = _png_size(LOGO_PATH)
            if size and size[0] > 0:
                w_px, h_px = size
                h = self.epw * (h_px / w_px)
                try:
                    self.image(str(LOGO_PATH), x=15, y=8, w=self.epw, h=h)
                    self.set_y(8 + h + 2)
                    return
                except Exception:
                    pass
        self._text_header()

    def _text_header(self):
        self.set_font("Helvetica", "B", 14)
        self.cell(0, 7, "BADAN METEOROLOGI, KLIMATOLOGI, DAN GEOFISIKA", ln=1, align="C")
        self.set_font("Helvetica", "", 9)
        self.cell(0, 5, "SISTEM INVENTARIS ALAT SENSOR BMKG", ln=1, align="C")
        self.ln(2)

    def footer(self):
        self.set_y(-15)
        self.set_font("Helvetica", "I", 8)
        self.cell(0, 10, f"Halaman {self.page_no()}", align="C")

    def _line_height(self, text: str, width: float, font_size: float) -> int:
        """Hitung jumlah baris yang dibutuhkan teks pada lebar kolom tertentu."""
        if not text:
            return 1
        padding = 1.6
        available = max(width - padding, 1)
        lines = 0
        for seg in str(text).split("\n"):
            lines += max(1, math.ceil(self.get_string_width(seg) / available))
        return lines


def _new_pdf() -> BASTPDF:
    pdf = BASTPDF(orientation="P", unit="mm", format="A4")
    pdf.set_margins(15, 15, 15)
    pdf.set_auto_page_break(auto=True, margin=20)
    pdf.set_font("Helvetica", "", 10)
    return pdf


# ═══════════ BLOK DOKUMEN ═══════════

def _party_block(pdf: BASTPDF, label: str, party: dict):
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 6, label, ln=1)
    rows = [
        ("Nama", party["name"] or "-"),
        ("NIP/NIK", party["id_no"] or "-"),
        ("Jabatan", party["position"] or "-"),
        ("Instansi/Unit", party["institution"] or "-"),
    ]
    label_width = 32
    colon_width = 4
    value_width = pdf.epw - label_width - colon_width

    for key, value in rows:
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(label_width, 6, key, ln=0)
        pdf.cell(colon_width, 6, ":", ln=0, align="C")
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(value_width, 6, str(value), ln=1)
    pdf.ln(2)


def _article(pdf: BASTPDF, number: int, text: str):
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 6, f"Pasal {number}", ln=1)
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(0, 6, text, align="J")


def _nip_line(id_no) -> str:
    return f"NIP. {id_no}" if (id_no and str(id_no).strip() != "-") else ""


def _signature_block(pdf: BASTPDF, left: tuple[str, dict], right: tuple[str, dict]):
    """Gambar blok tanda tangan secara utuh tanpa terpotong antar halaman.

    `left` dan `right` adalah (label pihak, data pihak).
    """
    if pdf.get_y() + SIGNATURE_BLOCK_HEIGHT > pdf.page_break_trigger:
        pdf.add_page()

    half = pdf.epw / 2

    def row(left_text: str, right_text: str, bold: bool = False):
        y = pdf.get_y()
        pdf.set_font("Helvetica", "B" if bold else "", 10)
        pdf.set_xy(pdf.l_margin, y)
        pdf.cell(half, 6, left_text, align="C")
        pdf.set_xy(pdf.l_margin + half, y)
        pdf.cell(half, 6, right_text, align="C")
        pdf.ln(6)

    (left_label, left_party), (right_label, right_party) = left, right
    row(left_label, right_label, bold=True)
    row("", "")
    row("", "")
    row("", "")
    row(left_party["name"] or "", right_party["name"] or "")
    row(_nip_line(left_party["id_no"]), _nip_line(right_party["id_no"]))

    pdf.ln(4)


def _draw_attachment(pdf: BASTPDF, rows, with_condition: bool, date_val):
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Lampiran", ln=1, align="C")
    pdf.cell(0, 6, "Berita Acara Serah Terima Barang", ln=1, align="C")
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(0, 5, f"Tanggal : {_format_date_id(date_val)}", ln=1, align="C")
    pdf.ln(3)

    pdf.set_font("Helvetica", "B", 9)
    pdf.cell(0, 6, "Daftar Barang dalam Kegiatan ini", ln=1)
    pdf.ln(1)

    # Lebar kolom (total = 180 mm = epw A4 dengan margin 15)
    if with_condition:
        widths = (10, 34, 22, 24, 14, 42, 34)
        headers = ["No", "Nama Barang", "Merk", "Type", "Jumlah", "Serial Number", "Kondisi"]
        aligns = ("CENTER", "LEFT", "LEFT", "LEFT", "CENTER", "LEFT", "LEFT")
    else:
        widths = (10, 40, 26, 28, 18, 58)
        headers = ["No", "Nama Barang", "Merk", "Type", "Jumlah", "Serial Number"]
        aligns = ("CENTER", "LEFT", "LEFT", "LEFT", "CENTER", "LEFT")

    with pdf.table(col_widths=widths, text_align=aligns, line_height=4.5) as table:
        header_row = table.row()
        pdf.set_font("Helvetica", "B", 8.5)
        for h in headers:
            header_row.cell(h)

        pdf.set_font("Helvetica", "", 8.5)
        for cells, is_first, is_last in rows:
            border = CellBordersLayout.LEFT | CellBordersLayout.RIGHT
            if is_first:
                border |= CellBordersLayout.TOP
            if is_last:
                border |= CellBordersLayout.BOTTOM

            data_row = table.row()
            for cell_val in cells:
                data_row.cell(
                    str(cell_val if cell_val is not None else "-"),
                    border=border,
                )


def _render_document(
    *, title: str, date_val, party1: dict, party2: dict,
    article1_text: str, article2_text: str,
    rows, with_condition: bool,
    sign_left: tuple[str, dict], sign_right: tuple[str, dict],
) -> bytes:
    pdf = _new_pdf()
    pdf.add_page()

    # Judul & tanggal
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 9, title, ln=1, align="C")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, f"Pada Tanggal {_format_date_id(date_val)}, kami yang bertanda tangan di bawah ini:", ln=1, align="L")
    pdf.ln(3)

    # Pihak
    _party_block(pdf, "1. PIHAK PERTAMA", party1)
    _party_block(pdf, "2. PIHAK KEDUA", party2)

    # Pasal
    _article(pdf, 1, article1_text)
    pdf.ln(2)
    _article(pdf, 2, article2_text)
    pdf.ln(2)
    _article(pdf, 3, ARTICLE_3_TEXT)

    # Penutup + tanda tangan (mencoba muat di halaman 1 tanpa paksa add_page)
    pdf.ln(3)
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(0, 5.5, CLOSING_TEXT, align="J")
    pdf.ln(4)
    _signature_block(pdf, sign_left, sign_right)

    # Lampiran
    pdf.add_page()
    _draw_attachment(pdf, rows, with_condition, date_val)

    pdf.ln(6)
    _signature_block(pdf, sign_left, sign_right)

    return bytes(pdf.output())


# ═══════════ DATA DOKUMEN ═══════════

def _person_dict(person, name_attribute: str) -> dict:
    """Identitas pihak dari data petugas atau peminjam."""
    if not person:
        return {"name": "-", "id_no": "-", "position": "-", "institution": "-"}
    return {
        "name": getattr(person, name_attribute) or "-",
        "id_no": person.nip or "-",
        "position": person.position or "-",
        "institution": person.institution or "-",
    }


def _officer_dict(officer) -> dict:
    return _person_dict(officer, "officer_name")


def _borrower_dict(borrower) -> dict:
    return _person_dict(borrower, "borrower_name")


def _serial_rows(serials: list, conditions: list[str] | None = None) -> tuple[list[str], list[str] | None]:
    """Kolom nomor seri (dan kondisi) untuk satu unit.

    Barang bernomor seri mendapat satu baris masing-masing. Barang tanpa nomor seri
    diringkas menjadi satu baris per kondisi: "Tanpa SN (8 barang)".
    """
    conditions_given = conditions is not None
    conditions = conditions or ["-"] * len(serials)
    named, unnamed = [], {}
    for serial, condition in zip(serials, conditions):
        # Data lama bisa berisi beberapa nomor seri dalam satu isian, dipisah baris baru
        parts = [part.strip() for part in str(serial or "").splitlines() if part.strip()]
        for part in parts or [NO_SERIAL]:
            if part == NO_SERIAL:
                unnamed[condition] = unnamed.get(condition, 0) + 1
            else:
                named.append((part, condition))

    named += [
        ("Tanpa SN" if count == 1 else f"Tanpa SN ({count} barang)", condition)
        for condition, count in unnamed.items()
    ]
    if not named:
        named = [("-", "-")]
    return [s for s, _ in named], [c for _, c in named] if conditions_given else None


def _item_rows(number: int, name, brand, model, quantity: str, serial_numbers: list[str],
               conditions: list[str] | None = None) -> list:
    """Baris tabel lampiran untuk satu unit: satu baris per nomor seri.

    Kolom unit hanya diisi pada baris pertama. Return [(sel, baris_pertama, baris_terakhir)].
    """
    rows = []
    last_i = len(serial_numbers) - 1
    for i, sn in enumerate(serial_numbers):
        is_first = i == 0
        unit_cells = (str(number), name, brand, model, quantity) if is_first else ("",) * 5
        cells = (*unit_cells, sn)
        if conditions is not None:
            cells = (*cells, conditions[i] if i < len(conditions) else "-")
        rows.append((cells, is_first, i == last_i))
    return rows


def _component_columns(comp) -> tuple:
    """(nama, merk, type) unit, "-" jika unit tidak ada."""
    if not comp:
        return "-", "-", "-"
    return comp.item_name, comp.brand, comp.model


def _borrow_rows(tx) -> list:
    rows = []
    for idx, d in enumerate(tx.borrow_details or [], 1):
        comp = d.inventory_component
        raw_sns = [
            bdi.inventory_item.serial_number
            for bdi in (d.borrow_detail_items or [])
            if bdi.inventory_item
        ]
        if not raw_sns and comp:
            raw_sns = [comp.serial_number]
        serials, _ = _serial_rows(raw_sns)
        rows.extend(_item_rows(idx, *_component_columns(comp), str(d.quantity), serials))
    return rows


def _return_rows(ret) -> list:
    rows = []
    for idx, d in enumerate(ret.return_details or [], 1):
        comp = d.inventory_component
        raw_sns = []
        raw_conds = []
        for rdi in (d.return_detail_items or []):
            inv = rdi.inventory_item
            raw_sns.append(inv.serial_number if inv else "-")
            raw_conds.append(rdi.condition or "-")
        if not raw_sns and comp:
            raw_sns = [comp.serial_number]
            raw_conds = ["-"]
        serials, conditions = _serial_rows(raw_sns, raw_conds)
        rows.extend(_item_rows(idx, *_component_columns(comp), str(d.quantity), serials, conditions))
    return rows


def _handover_rows(h) -> list:
    """Barang pelimpahan dikelompokkan per (nama, merk, type)."""
    items_by_comp = {}
    for hi in (h.items or []):
        if hasattr(hi, "inventory_item") and hi.inventory_item:
            item = hi.inventory_item
            key = _component_columns(item.component if hasattr(item, "component") else None)
            sn = item.serial_number or "-"
        else:
            key = (getattr(hi, "component_name", "-") or "-", "-", "-")
            sn = getattr(hi, "serial_number", "-") or "-"
        items_by_comp.setdefault(key, []).append(sn)

    rows = []
    for idx, (key, raw_sns) in enumerate(items_by_comp.items(), 1):
        serials, _ = _serial_rows(raw_sns)
        rows.extend(_item_rows(idx, *key, str(len(raw_sns)), serials))
    return rows


# ═══════════ DOKUMEN ═══════════

def generate_borrow_document(tx) -> bytes:
    """Generate PDF BAST untuk peminjaman.

    Pihak Pertama = petugas (penyerah). Pihak Kedua = peminjam (penerima).
    """
    officer = _officer_dict(tx.officer)
    borrower = _borrower_dict(tx.borrower)
    description = tx.item_description or "-"
    purpose = tx.purpose or "-"

    return _render_document(
        title=TITLE_BORROW,
        date_val=tx.borrow_date,
        party1=officer,
        party2=borrower,
        article1_text=(
            f"PIHAK PERTAMA menyerahkan kepada PIHAK KEDUA {description} "
            f"sebagaimana daftar terlampir."
        ),
        article2_text=(
            f"PIHAK KEDUA menerima {description} tersebut untuk digunakan dalam rangka "
            f"{purpose}."
        ),
        rows=_borrow_rows(tx),
        with_condition=False,
        sign_left=("PIHAK KEDUA", borrower),
        sign_right=("PIHAK PERTAMA", officer),
    )


def generate_return_document(ret) -> bytes:
    """Generate PDF BAST untuk pengembalian.

    Pihak Pertama = peminjam (yang mengembalikan). Pihak Kedua = petugas (penerima).
    Tata letak tanda tangan dibalik: PIHAK PERTAMA kiri, PIHAK KEDUA kanan.
    """
    tx = ret.borrow_transaction
    officer = _officer_dict(ret.officer)
    borrower = _borrower_dict(tx.borrower if tx else None)
    description = (tx.item_description if tx else None) or "-"
    purpose = (tx.purpose if tx else None) or "-"

    return _render_document(
        title=TITLE_RETURN,
        date_val=ret.return_date,
        party1=borrower,
        party2=officer,
        article1_text=(
            f"PIHAK PERTAMA menyerahkan kembali kepada PIHAK KEDUA {description} "
            f"sebagaimana daftar terlampir."
        ),
        article2_text=(
            f"PIHAK KEDUA menerima kembali {description} tersebut yang sebelumnya digunakan "
            f"dalam rangka {purpose}."
        ),
        rows=_return_rows(ret),
        with_condition=True,
        sign_left=("PIHAK PERTAMA", borrower),
        sign_right=("PIHAK KEDUA", officer),
    )


def generate_handover_document(h) -> bytes:
    """Generate PDF BAST untuk pelimpahan barang ke UPT.

    Pihak Pertama = petugas (penyerah). Pihak Kedua = UPT Penerima.
    """
    officer = _officer_dict(h.officer if hasattr(h, "officer") else None)
    if hasattr(h, "officer_name") and h.officer_name and officer["name"] == "-":
        officer["name"] = h.officer_name

    upt_name = h.upt_receiver if hasattr(h, "upt_receiver") else "-"
    recipient_name = getattr(h, "recipient_name", None)
    recipient_nip = getattr(h, "recipient_nip", None)

    recipient = {
        "name": recipient_name if recipient_name else f"Pimpinan / Perwakilan {upt_name}",
        "id_no": recipient_nip if recipient_nip else "-",
        "position": "Penerima UPT",
        "institution": upt_name,
    }

    return _render_document(
        title=TITLE_HANDOVER,
        date_val=h.handover_date,
        party1=officer,
        party2=recipient,
        article1_text=(
            "PIHAK PERTAMA menyerahkan kepada PIHAK KEDUA barang inventaris "
            "sebagaimana daftar terlampir."
        ),
        article2_text=(
            f"PIHAK KEDUA menerima barang inventaris tersebut untuk digunakan dalam rangka "
            f"operasional dan pelayanan di lingkungan {upt_name}."
        ),
        rows=_handover_rows(h),
        with_condition=False,
        sign_left=("PIHAK KEDUA", recipient),
        sign_right=("PIHAK PERTAMA", officer),
    )
