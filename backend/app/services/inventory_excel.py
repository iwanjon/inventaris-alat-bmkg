"""Template dan parsing file Excel untuk import unit inventaris.

Format per sheet (form layout), satu sheet = satu unit:
- Kolom A: label field, Kolom B: nilai
- Baris header "Nomor Seri", diikuti daftar nomor seri di kolom B (satu per baris)
Sheet bernama "Petunjuk" tidak diproses.
"""
import re
import zipfile
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.datavalidation import DataValidation

from app.services.serial_numbers import MAX_ITEMS_WITHOUT_SERIAL, NO_SERIAL

GUIDE_SHEET_NAME = "petunjuk"
TEMPLATE_UNIT_SHEETS = 5
TEMPLATE_SERIAL_ROWS = 10
# Dipakai jika baris header "Nomor Seri" tidak ditemukan
DEFAULT_SERIAL_START_ROW = 13

# Mapping label sheet → field key (case-insensitive, whitespace-normalized)
LABEL_MAP = {
    "nama unit": "item_name",
    "nama unit (wajib)": "item_name",
    "merek": "brand",
    "merek (wajib)": "brand",
    "model": "model",
    "model (wajib)": "model",
    "spesifikasi": "specifications",
    "tahun pengadaan": "procurement_year",
    "tahun pengadaan (wajib)": "procurement_year",
    "bulan pengadaan": "procurement_month",
    "bulan pengadaan (wajib)": "procurement_month",
    "supplier": "supplier",
    "divisi": "division",
    "divisi (wajib)": "division",
    "jumlah total": "total_quantity",
    "jumlah total (wajib)": "total_quantity",
    "status bmn": "bmn_status",
    "status bmn (opsional)": "bmn_status",
    "catatan": "notes",
    "pakai sn": "has_serial_number",
    "pakai sn (ya/tidak)": "has_serial_number",
}

VALID_DIVISIONS = frozenset({"Gempa Bumi", "Tsunami", "Percepatan Tanah"})


# ═══════════ TEMPLATE ═══════════

_UNIT_FIELDS = [
    # (label, wajib)
    ("Nama Unit (Wajib)", True),
    ("Merek (Wajib)", True),
    ("Model (Wajib)", True),
    ("Spesifikasi", False),
    ("Tahun Pengadaan (Wajib)", True),
    ("Bulan Pengadaan (Wajib)", True),
    ("Supplier", False),
    ("Divisi (Wajib)", True),
    ("Jumlah Total (Wajib)", True),
    # Label ini sengaja tidak memuat teks "nomor seri" (dipakai untuk mencari tabelnya)
    ("Pakai SN (Ya/Tidak)", True),
    ("Status BMN", False),
    ("Catatan", False),
]

_DIVISION_FORMULA = '"Gempa Bumi,Tsunami,Percepatan Tanah"'
_MONTH_FORMULA = '"1,2,3,4,5,6,7,8,9,10,11,12"'
_SERIAL_FORMULA = '"Ya,Tidak"'

_HEADER_FONT = Font(name="Calibri", bold=True, size=14)
_SECTION_FONT = Font(name="Calibri", bold=True, size=11)
_LABEL_FONT = Font(name="Calibri", bold=True, size=10)
_REQUIRED_LABEL_FONT = Font(name="Calibri", bold=True, size=10, color="C00000")
_NORMAL_FONT = Font(name="Calibri", size=10)
_THIN_BORDER = Border(
    left=Side(style="thin"), right=Side(style="thin"),
    top=Side(style="thin"), bottom=Side(style="thin"),
)
_HEADER_FILL = PatternFill(start_color="D9E2F3", end_color="D9E2F3", fill_type="solid")

# Isi sheet Petunjuk: (teks, font); teks kosong = baris kosong
_BLANK = ("", _NORMAL_FONT)
_GUIDE_ROWS = [
    ("PETUNJUK PENGISIAN TEMPLATE IMPORT UNIT INVENTARIS", _HEADER_FONT),
    _BLANK,
    ("Format Template:", _SECTION_FONT),
    ("• Setiap sheet (kecuali sheet \"Petunjuk\" ini) mewakili 1 (satu) unit inventaris.", _NORMAL_FONT),
    ("• Sheet \"Petunjuk\" ini TIDAK akan diproses saat import.", _NORMAL_FONT),
    _BLANK,
    ("Cara Pengisian:", _SECTION_FONT),
    ("1. Pilih sheet Unit_1, Unit_2, … untuk mengisi data unit yang ingin ditambahkan.", _NORMAL_FONT),
    ("2. Isi nilai di KOLOM B. KOLOM A adalah label/nama field. JANGAN DIUBAH.", _NORMAL_FONT),
    ("3. Field bertanda (Wajib) dan berwarna merah HARUS diisi.", _NORMAL_FONT),
    ("4. Pakai SN = Ya: isi Nomor Seri (SN) setiap barang. Jumlah baris SN harus SAMA PERSIS dengan Jumlah Total.", _NORMAL_FONT),
    ("5. Pakai SN = Tidak (mis. kabel): KOSONGKAN tabel Nomor Seri. Cukup isi Jumlah Total.", _NORMAL_FONT),
    ("6. Nomor seri TIDAK BOLEH duplikat dalam satu file. Satu unit tidak boleh mencampur barang ber-SN dan tanpa SN.", _NORMAL_FONT),
    ("7. Jika jumlah barang lebih dari 10 (baris default), tambahkan baris baru di bawah daftar Nomor Seri.", _NORMAL_FONT),
    ("8. Simpan file, lalu upload melalui tombol \"Import Excel\".", _NORMAL_FONT),
    _BLANK,
    ("Field Wajib (harus diisi):", _SECTION_FONT),
    ("• Nama Unit          : nama unit inventaris (contoh: Sensor Suhu, Akselerograf)", _NORMAL_FONT),
    ("• Merek              : merek alat (contoh: Campbell, Kinemetrics)", _NORMAL_FONT),
    ("• Model              : tipe/model alat (contoh: CS215, ETNA 2)", _NORMAL_FONT),
    ("• Tahun Pengadaan    : tahun perolehan, format 4 digit (contoh: 2024)", _NORMAL_FONT),
    ("• Bulan Pengadaan    : bulan perolehan, angka 1-12 (contoh: 3 untuk Maret)", _NORMAL_FONT),
    ("• Divisi             : pilih salah satu: Gempa Bumi / Tsunami / Percepatan Tanah", _NORMAL_FONT),
    ("• Jumlah Total       : jumlah barang fisik dalam unit ini (minimal 1)", _NORMAL_FONT),
    ("• Pakai SN           : Ya (setiap barang punya nomor seri) atau Tidak. Bawaan: Ya.", _NORMAL_FONT),
    ("• Nomor Seri         : wajib jika Pakai SN = Ya, kosong jika Tidak.", _NORMAL_FONT),
    _BLANK,
    ("Field Opsional:", _SECTION_FONT),
    ("• Spesifikasi        : deskripsi teknis alat", _NORMAL_FONT),
    ("• Supplier           : nama penyedia/pemasok alat", _NORMAL_FONT),
    ("• Status BMN         : status BMN unit (default: BMN Pusat)", _NORMAL_FONT),
    ("• Catatan            : informasi tambahan", _NORMAL_FONT),
    _BLANK,
    ("Contoh Pengisian (Unit_1):", _SECTION_FONT),
    ("  Nama Unit          : Sensor Suhu", _NORMAL_FONT),
    ("  Merek              : Campbell", _NORMAL_FONT),
    ("  Model              : CS215", _NORMAL_FONT),
    ("  Spesifikasi        : Sensor suhu digital -40°C s.d 60°C", _NORMAL_FONT),
    ("  Tahun Pengadaan    : 2024", _NORMAL_FONT),
    ("  Bulan Pengadaan    : 3", _NORMAL_FONT),
    ("  Supplier           : PT. Alat Sensor Indonesia", _NORMAL_FONT),
    ("  Divisi             : Gempa Bumi", _NORMAL_FONT),
    ("  Jumlah Total       : 5", _NORMAL_FONT),
    ("  Pakai SN           : Ya", _NORMAL_FONT),
    ("  Catatan            : Dipasang di Stasiun BMKG Bandung", _NORMAL_FONT),
    ("  Nomor Seri:", _NORMAL_FONT),
    ("    1. SN-CS215-001", _NORMAL_FONT),
    ("    2. SN-CS215-002", _NORMAL_FONT),
    ("    3. SN-CS215-003", _NORMAL_FONT),
    ("    4. SN-CS215-004", _NORMAL_FONT),
    ("    5. SN-CS215-005", _NORMAL_FONT),
]


def _write_guide_sheet(ws) -> None:
    ws.title = "Petunjuk"
    ws.column_dimensions["A"].width = 85
    for row, (text, font) in enumerate(_GUIDE_ROWS, 1):
        cell = ws.cell(row=row, column=1, value=text or None)
        cell.font = font
    ws.protection.sheet = True


def _add_list_validation(ws, cell, formula: str, title: str, message: str) -> None:
    validation = DataValidation(type="list", formula1=formula, allow_blank=True)
    validation.error = message
    validation.errorTitle = title
    ws.add_data_validation(validation)
    validation.add(cell)


def _write_unit_fields(ws) -> None:
    for row, (label, required) in enumerate(_UNIT_FIELDS, 1):
        label_cell = ws.cell(row=row, column=1, value=label)
        label_cell.font = _REQUIRED_LABEL_FONT if required else _LABEL_FONT
        label_cell.alignment = Alignment(vertical="center")

        value_cell = ws.cell(row=row, column=2)
        value_cell.font = _NORMAL_FONT
        value_cell.border = _THIN_BORDER

        if "Status BMN" in label:
            value_cell.value = "BMN Pusat"
        if "Divisi" in label:
            _add_list_validation(ws, value_cell, _DIVISION_FORMULA, "Divisi Tidak Valid",
                                 "Pilih salah satu: Gempa Bumi / Tsunami / Percepatan Tanah")
        if "Bulan" in label:
            _add_list_validation(ws, value_cell, _MONTH_FORMULA, "Bulan Tidak Valid", "Pilih bulan 1-12")
        if "Pakai SN" in label:
            value_cell.value = "Ya"
            _add_list_validation(ws, value_cell, _SERIAL_FORMULA, "Pilihan Tidak Valid", "Pilih Ya atau Tidak")
        if "Tahun" in label or "Bulan" in label or "Jumlah" in label:
            value_cell.number_format = "0"


def _write_serial_table(ws, header_row: int) -> None:
    for column, text in enumerate(["No", "Nomor Seri (jika Pakai SN = Ya)"], 1):
        header = ws.cell(row=header_row, column=column, value=text)
        header.font = Font(name="Calibri", bold=True, size=10,
                           color="C00000" if column == 2 else "000000")
        header.fill = _HEADER_FILL
        header.border = _THIN_BORDER
        header.alignment = Alignment(horizontal="center")

    for number in range(1, TEMPLATE_SERIAL_ROWS + 1):
        row = header_row + number
        number_cell = ws.cell(row=row, column=1, value=number)
        number_cell.font = _NORMAL_FONT
        number_cell.alignment = Alignment(horizontal="center")
        number_cell.border = _THIN_BORDER

        serial_cell = ws.cell(row=row, column=2)
        serial_cell.font = _NORMAL_FONT
        serial_cell.border = _THIN_BORDER


def _write_unit_sheet(ws) -> None:
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 48

    _write_unit_fields(ws)

    # Satu baris pemisah, lalu tabel nomor seri
    separator_row = len(_UNIT_FIELDS) + 1
    ws.cell(row=separator_row, column=1).font = _NORMAL_FONT
    _write_serial_table(ws, separator_row + 1)


def build_template() -> BytesIO:
    """Generate template .xlsx: 1 sheet Petunjuk + 5 sheet unit kosong (format form)."""
    wb = Workbook()
    _write_guide_sheet(wb.active)
    for index in range(1, TEMPLATE_UNIT_SHEETS + 1):
        _write_unit_sheet(wb.create_sheet(title=f"Unit_{index}"))

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output


# ═══════════ PARSING ═══════════

MAX_IMPORT_SIZE = 5 * 1024 * 1024  # 5 MB
# Isi file .xlsx adalah arsip zip; batasi ukurannya setelah dibuka
MAX_IMPORT_UNPACKED_SIZE = 50 * 1024 * 1024


class ImportFileError(Exception):
    """File impor ditolak; pesannya aman ditampilkan ke pengguna."""


def open_import_workbook(stream) -> Workbook:
    """Buka file impor setelah memeriksa ukurannya; ImportFileError jika tidak layak."""
    contents = stream.read(MAX_IMPORT_SIZE + 1)
    if len(contents) > MAX_IMPORT_SIZE:
        raise ImportFileError(f"Ukuran file Excel maksimal {MAX_IMPORT_SIZE // (1024 * 1024)} MB")
    try:
        with zipfile.ZipFile(BytesIO(contents)) as archive:
            unpacked = sum(entry.file_size for entry in archive.infolist())
        if unpacked > MAX_IMPORT_UNPACKED_SIZE:
            raise ImportFileError("Isi file Excel terlalu besar")
        return load_workbook(filename=BytesIO(contents), read_only=False, data_only=True)
    except ImportFileError:
        raise
    except Exception as error:
        raise ImportFileError("Gagal membaca file Excel. Pastikan file .xlsx tidak rusak.") from error

def _clean_label(label: str) -> str:
    """Normalize label: lowercase, collapse whitespace, strip trailing *."""
    return re.sub(r'\s+', ' ', str(label).strip().lower().rstrip("*"))


def _find_serial_start_row(ws) -> int:
    """Baris pertama daftar nomor seri (tepat di bawah header "Nomor Seri")."""
    for row in range(1, 20):
        val_a = str(ws.cell(row=row, column=1).value or "").lower()
        val_b = str(ws.cell(row=row, column=2).value or "").lower()
        if "nomor seri" in val_b or "nomor seri" in val_a:
            return row + 1
    return DEFAULT_SERIAL_START_ROW


def _read_fields(ws, end_row: int) -> dict[str, str]:
    """Baca field unit dari kolom A-B, baris 1 sampai sebelum `end_row`."""
    fields: dict[str, str] = {}
    for row in range(1, end_row):
        label = ws.cell(row=row, column=1).value
        value = ws.cell(row=row, column=2).value
        if label is None:
            continue
        key = LABEL_MAP.get(_clean_label(str(label)))
        if key:
            fields[key] = str(value).strip() if value is not None else ""
    return fields


def _read_serial_numbers(ws, start_row: int) -> list[str]:
    """Baca nomor seri dari kolom B sampai baris kosong pertama."""
    serial_numbers: list[str] = []
    row = start_row
    while True:
        value = ws.cell(row=row, column=2).value
        if value is None or str(value).strip() == "":
            return serial_numbers
        serial_numbers.append(str(value).strip())
        row += 1


def _parse_number(
    fields: dict[str, str], key: str, errors: list[str], *,
    label: str, minimum: int, maximum: int | None, range_message: str, format_hint: str,
) -> int:
    """Parse field angka wajib; pesan kesalahan ditambahkan ke `errors`."""
    raw = fields.get(key, "").strip()
    if not raw:
        errors.append(f"{label} kosong")
        return 0
    try:
        number = int(float(raw))
    except (ValueError, TypeError):
        errors.append(f"{label} '{raw}' tidak valid ({format_hint})")
        return 0
    if number < minimum or (maximum is not None and number > maximum):
        errors.append(f"{label} '{raw}' {range_message}")
    return number


def _validate_fields(fields: dict[str, str]) -> tuple[dict, list[str]]:
    """Validasi field unit (selain nama). Return (nilai siap pakai, daftar kesalahan)."""
    errors: list[str] = []

    brand = fields.get("brand", "").strip()
    if not brand:
        errors.append("Merek kosong")

    model = fields.get("model", "").strip()
    if not model:
        errors.append("Model kosong")

    procurement_year = _parse_number(
        fields, "procurement_year", errors, label="Tahun Pengadaan",
        minimum=2000, maximum=2100, range_message="di luar rentang 2000-2100",
        format_hint="harus angka 4 digit",
    )
    procurement_month = _parse_number(
        fields, "procurement_month", errors, label="Bulan Pengadaan",
        minimum=1, maximum=12, range_message="di luar rentang 1-12",
        format_hint="harus angka 1-12",
    )

    division = fields.get("division", "").strip()
    if not division:
        errors.append("Divisi kosong")
    elif division not in VALID_DIVISIONS:
        errors.append(f"Divisi '{division}' tidak valid (harus: Gempa Bumi / Tsunami / Percepatan Tanah)")

    quantity = _parse_number(
        fields, "total_quantity", errors, label="Jumlah Total",
        minimum=1, maximum=None, range_message="harus >= 1", format_hint="harus angka",
    )

    values = {
        "brand": brand,
        "model": model,
        "procurement_year": procurement_year,
        "procurement_month": procurement_month,
        "supplier": fields.get("supplier", "").strip() or None,
        "total_quantity": quantity,
        "specifications": fields.get("specifications", "").strip(),
        "division": division,
        "bmn_status": fields.get("bmn_status") or "BMN Pusat",
        "notes": fields.get("notes", "").strip() or None,
    }
    return values, errors


def _duplicates_text(serial_numbers: list[str]) -> str:
    return ", ".join(dict.fromkeys(serial_numbers))


def _uses_serial(choice: str | None, serial_numbers: list[str]) -> bool | None:
    """Pilihan "Pakai SN". None jika isinya bukan Ya/Tidak.

    Template lama tidak punya baris ini: dianggap Tidak jika tabel kosong atau hanya "-".
    """
    if choice is None:
        return any(sn != NO_SERIAL for sn in serial_numbers)
    return {"": True, "ya": True, "tidak": False}.get(choice.strip().lower())


def _check_serial_numbers(serial_numbers: list[str], quantity: int, seen: set[str]) -> str | None:
    """Pesan kesalahan daftar nomor seri unit yang memakai SN, atau None jika valid."""
    if not serial_numbers:
        return "Nomor Seri wajib diisi (pilih Pakai SN = Tidak jika barang tanpa nomor seri). Dilewati."

    if len(serial_numbers) != quantity:
        return (
            f"Jumlah Nomor Seri ({len(serial_numbers)}) "
            f"tidak sesuai dengan Jumlah Total ({quantity}), dilewati"
        )

    if NO_SERIAL in serial_numbers:
        return "Satu unit tidak boleh mencampur barang ber-SN dan tanpa SN ('-'). Dilewati."

    seen_local: set[str] = set()
    local_duplicates: list[str] = []
    for sn in serial_numbers:
        if sn in seen_local:
            local_duplicates.append(sn)
        seen_local.add(sn)
    if local_duplicates:
        return f"Nomor Seri duplikat dalam satu unit: {_duplicates_text(local_duplicates)}. Dilewati."

    # Duplikat antar sheet
    cross_duplicates = [sn for sn in serial_numbers if sn in seen]
    if cross_duplicates:
        return f"Nomor Seri sudah digunakan di unit lain: {_duplicates_text(cross_duplicates)}. Dilewati."

    return None


def _check_without_serial(serial_numbers: list[str], quantity: int) -> str | None:
    """Pesan kesalahan unit tanpa SN, atau None jika valid. Tanda "-" boleh ada."""
    if any(sn != NO_SERIAL for sn in serial_numbers):
        return "Pakai SN = Tidak, tetapi tabel Nomor Seri berisi nomor. Kosongkan tabel atau pilih Ya. Dilewati."
    if serial_numbers and len(serial_numbers) != quantity:
        return f"Jumlah tanda '-' ({len(serial_numbers)}) tidak sesuai dengan Jumlah Total ({quantity}), dilewati"
    if quantity > MAX_ITEMS_WITHOUT_SERIAL:
        return f"Jumlah Total maksimal {MAX_ITEMS_WITHOUT_SERIAL} untuk barang tanpa nomor seri. Dilewati."
    return None


def parse_unit_sheet(ws, sheet_name: str, seen_serials: set[str]) -> tuple[dict | None, str | None]:
    """Parse satu sheet unit.

    Return (data ComponentCreate, None) jika valid, atau (None, pesan kesalahan).
    Nomor seri sheet yang valid ditambahkan ke `seen_serials`.
    """
    serial_start_row = _find_serial_start_row(ws)
    fields = _read_fields(ws, serial_start_row)
    serial_numbers = _read_serial_numbers(ws, serial_start_row)

    item_name = fields.get("item_name", "").strip() or str(sheet_name).strip()
    if not item_name:
        return None, f"Sheet '{sheet_name}': Nama Unit kosong, dilewati"

    values, errors = _validate_fields(fields)
    if errors:
        return None, f"Sheet '{sheet_name}': {'; '.join(errors)}. Dilewati."

    quantity = values["total_quantity"]
    uses_serial = _uses_serial(fields.get("has_serial_number"), serial_numbers)
    if uses_serial is None:
        return None, f"Sheet '{sheet_name}': Pakai SN harus diisi Ya atau Tidak. Dilewati."

    if uses_serial:
        serial_error = _check_serial_numbers(serial_numbers, quantity, seen_serials)
    else:
        serial_error = _check_without_serial(serial_numbers, quantity)
        serial_numbers = []
    if serial_error:
        return None, f"Sheet '{sheet_name}': {serial_error}"

    seen_serials.update(serial_numbers)

    return {
        "item_name": item_name, "serial_number": None, "serial_numbers": serial_numbers,
        "has_serial_number": uses_serial, **values,
    }, None
