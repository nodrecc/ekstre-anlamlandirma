import csv
from datetime import datetime
from decimal import Decimal
import json
from io import StringIO
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import NamedTemporaryFile

from PySide6.QtCore import Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QPalette, QShortcut, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QCompleter, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton,
    QSpinBox, QSplitter, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)
import xlwt

from account_catalog import read_zirve_accounts
from evren_client import (
    ACCOUNT_TYPES, BASE_URL, BATCH_SIZE, CATEGORIES, COUNTERPARTY_ROLES, MODELS,
    classify, classify_accounts, classify_counterparties, endpoint_url,
)
from local_assistant import row_shapes, suggest_start
from statements import CURRENCIES, FIELDS, Mapping, detect, normalized, parse_date, read_sheets
from storage import Store, matches_pattern, movement_direction
from voucher_history import journal_entries, learn_from_voucher, voucher_entries


def fill(table, headers, rows):
    table.blockSignals(True)
    table.clear()
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for j, value in enumerate(row):
            item = QTableWidgetItem("" if value is None else str(value))
            if item.text():
                item.setToolTip(item.text())
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            table.setItem(i, j, item)
    table.blockSignals(False)


ACCOUNT_CODE_ROLE = Qt.ItemDataRole.UserRole


def attach_account_completer(editor, model):
    completer = QCompleter(model, editor)
    completer.setCompletionRole(ACCOUNT_CODE_ROLE)
    completer.setFilterMode(Qt.MatchFlag.MatchStartsWith)
    completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    completer.setMaxVisibleItems(8)
    completer.popup().setObjectName("accountSuggestions")
    completer.popup().setMinimumWidth(340)
    editor.setCompleter(completer)
    return completer


class AccountCodeDelegate(QStyledItemDelegate):
    def __init__(self, model, parent):
        super().__init__(parent)
        self.model = model

    def createEditor(self, parent, option, index):
        editor = QLineEdit(parent)
        editor.setObjectName("accountCell")
        completer = attach_account_completer(editor, self.model)
        completer.activated[str].connect(lambda code: self.accept_code(editor, code))
        return editor

    def accept_code(self, editor, code):
        editor.setText(code)
        self.commitData.emit(editor)
        self.closeEditor.emit(editor)


def configure_appearance(app):
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    palette = app.palette()
    for role, color in {
        "Window": "#ebf3f6", "WindowText": "#172f43", "Base": "#ffffff",
        "AlternateBase": "#f2f9f8", "Text": "#172f43", "Button": "#ffffff",
        "ButtonText": "#172f43", "Highlight": "#08655d", "HighlightedText": "#ffffff",
        "ToolTipBase": "#152f46", "ToolTipText": "#ffffff",
    }.items():
        palette.setColor(QPalette.ColorGroup.Active, getattr(QPalette.ColorRole, role), QColor(color))
        palette.setColor(QPalette.ColorGroup.Inactive, getattr(QPalette.ColorRole, role), QColor(color))
    app.setPalette(palette)
    app.setStyleSheet("""
        QWidget#hero {
            background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                stop:0 #102236, stop:0.57 #173a54, stop:1 #126659);
            border-radius: 14px;
        }
        QLabel#ledgerMark {
            color: #85f3d7; background: #163d49; border: 1px solid #549a90;
            border-radius: 12px; border-bottom-left-radius: 3px;
            font-size: 26px; font-weight: 600;
        }
        QLabel#headline { color: #f6faff; font-size: 27px; font-weight: 700; }
        QLabel#heroSubtitle { color: #c3dfeb; }
        QWidget#panel { background: #fbfeff; border: 1px solid #cbdde5; border-radius: 12px; }
        QPushButton, QComboBox, QLineEdit, QSpinBox {
            min-height: 28px; padding: 3px 9px;
        }
        QLineEdit, QComboBox, QSpinBox {
            background: #ffffff; border: 1px solid #bdcfd8; border-radius: 7px;
        }
        QComboBox::drop-down { width: 20px; }
        QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border-color: #197e75; }
        QPushButton {
            color: #18384d; background: #ffffff; border: 1px solid #bfd2da;
            border-bottom: 2px solid #a8bfc9; border-radius: 9px;
        }
        QPushButton:hover { background: #e9f6f3; border-color: #82aea8; }
        QPushButton[primary="true"], QPushButton[tone="export"], QPushButton[tone="review"] {
            font-weight: 600; border-radius: 12px; border-bottom-left-radius: 3px;
            padding-left: 12px; padding-right: 12px;
        }
        QPushButton[primary="true"] {
            color: #ffffff; background: #086d61; border-color: #086d61; border-bottom-color: #054b45;
        }
        QPushButton[primary="true"]:hover { background: #075a51; }
        QPushButton[tone="export"] {
            color: #35260e; background: #ffd481; border-color: #dbab55; border-bottom-color: #ba8735;
        }
        QPushButton[tone="export"]:hover { background: #ffe0a0; }
        QPushButton[tone="review"] {
            color: #ffffff; background: #5144a1; border-color: #5144a1; border-bottom-color: #3c2e7c;
        }
        QPushButton[tone="review"]:hover { background: #453789; }
        QPushButton[tone="rule"] {
            color: #453789; background: #f2effc; border-color: #d6ceed; border-bottom-color: #bfb2e2;
        }
        QPushButton[tone="rule"]:hover { background: #e8e1f9; }
        QPushButton[tone="danger"] {
            color: #9b2d48; background: #fffafb; border-color: #eed6dc; border-bottom-color: #e4bec8;
        }
        QPushButton[tone="danger"]:hover { background: #ffedf1; }
        QPushButton:pressed { border-bottom-width: 1px; }
        QPushButton:focus { border-color: #245db8; }
        QPushButton:disabled {
            color: #6a7882; background: #e6edf0; border-color: #d7e1e5;
        }
        QLineEdit#accountInput { border-top-right-radius: 0; border-bottom-right-radius: 0; }
        QPushButton#applyAccount { border-top-left-radius: 0; border-bottom-left-radius: 0; }
        QLineEdit#accountCell { min-height: 0; padding: 0 5px; border-radius: 3px; }
        QListView#accountSuggestions {
            border: 1px solid #82aea8; background: #ffffff;
            selection-background-color: #08655d; selection-color: #ffffff;
        }
        QListView#accountSuggestions::item { padding: 5px 9px; }
        QLabel#summary {
            background: #e0f2ed; color: #155248; padding: 8px 12px;
            border-radius: 7px; border-left: 3px solid #279888;
        }
        QTableWidget { gridline-color: #deebef; border: 1px solid #cfdee4; }
        QTabWidget::pane { border: 1px solid #cbdde5; background: #ffffff; }
        QTabBar::tab {
            background: #e1ecf1; color: #334f61; padding: 8px 17px;
            border-top: 3px solid transparent; border-top-left-radius: 8px;
            border-top-right-radius: 8px; margin-right: 3px;
        }
        QTabBar::tab:selected { background: #ffffff; color: #114b45; border-top-color: #279888; }
        QTabBar::tab:hover:!selected { background: #d7ece8; }
        QHeaderView::section {
            background: #ddebf2; color: #1c3d52; font-weight: 600;
            border: 0; border-bottom: 1px solid #bfd3df; padding: 6px;
        }
    """)


def signature(rows, start):
    if start < 2:
        return None
    row = rows[start - 2]
    if any(parse_date(value) for value in row):
        return None
    labels = [normalized(value) for value in row]
    return json.dumps(labels, ensure_ascii=False) if sum(bool(label) for label in labels) >= 2 else None


class MappingDialog(QDialog):
    suggestion_finished = Signal(object, str)

    def __init__(self, parent, rows, current):
        super().__init__(parent)
        self.setWindowTitle("Sütun eşleştirme")
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        available = parent.screen().availableGeometry()
        self.resize(min(1420, available.width() - 45), min(850, available.height() - 65))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(splitter, 1)
        preview_panel = QWidget()
        preview_layout = QVBoxLayout(preview_panel)
        preview_layout.setContentsMargins(0, 0, 4, 0)
        preview_layout.addWidget(QLabel("Excel önizlemesi"))
        self.preview = QTableWidget()
        self.preview.setMinimumWidth(330)
        self.preview.setAlternatingRowColors(True)
        self.preview.horizontalHeader().setMinimumSectionSize(42)
        self.preview.setHorizontalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
        preview_layout.addWidget(self.preview, 1)
        self.fit = QPushButton("Sütunları ekrana sığdır")
        preview_layout.addWidget(self.fit)
        splitter.addWidget(preview_panel)
        settings = QWidget()
        settings.setMaximumWidth(330)
        form = QFormLayout(settings)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        splitter.addWidget(settings)
        splitter.setStretchFactor(0, 1)
        splitter.setCollapsible(0, False)
        splitter.setCollapsible(1, False)
        splitter.setSizes([1000, 305])
        self.start = QSpinBox()
        self.start.setRange(1, max(len(rows), 1))
        self.start.setValue(min(current.start, max(len(rows), 1)))
        form.addRow("İlk hareket satırı", self.start)
        self.end = QSpinBox()
        self.end.setRange(0, len(rows))
        self.end.setSpecialValueText("Dosya sonuna kadar")
        self.end.setValue(current.end)
        form.addRow("Son hareket satırı", self.end)
        self.width = max((len(row) for row in rows), default=0)
        self.columns = {}
        for field, label in FIELDS.items():
            combo = QComboBox()
            form.addRow(label, combo)
            self.columns[field] = combo
        self.currency = QComboBox()
        self.currency.addItems(["Belirsiz", *sorted(set(CURRENCIES.values()))])
        self.currency.setCurrentText(current.currency or "Belirsiz")
        form.addRow("Varsayılan para birimi", self.currency)
        self.order = QComboBox()
        for title, key in (("Otomatik", "auto"), ("Eskiden yeniye", "asc"), ("Yeniden eskiye", "desc")):
            self.order.addItem(title, key)
        self.order.setCurrentIndex(self.order.findData(current.order))
        form.addRow("Satır sırası", self.order)
        self.ask = QPushButton("Yerel yapay zekâya sor")
        self.apply_suggestion = QPushButton("Önerilen satırı uygula")
        self.apply_suggestion.setEnabled(False)
        self.ai_status = QLabel()
        self.ai_status.setWordWrap(True)
        form.addRow(self.ask)
        form.addRow(self.ai_status)
        form.addRow(self.apply_suggestion)
        layout.addWidget(QLabel("İşaretli tutar veya giriş ve çıkış sütunlarının ikisini seçin."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.validate)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        def show_rows(start):
            first = max(0, start - 4)
            sample = rows[first:first + 45]
            fill(self.preview, [str(i + 1) for i in range(self.width)], sample)
            self.preview.setVerticalHeaderLabels([str(i) for i in range(first + 1, first + len(sample) + 1)])
            if sample:
                for col in range(self.width):
                    item = self.preview.item(start - 1 - first, col)
                    if item:
                        item.setBackground(QColor("#d7eee8"))
                        item.setForeground(QColor("#134940"))
                self.preview.scrollToItem(self.preview.item(max(0, start - 1 - first), 0))

        def refresh():
            start = self.start.value()
            header = rows[start - 2] if start > 1 else ()
            indexes = {field: combo.currentIndex() for field, combo in self.columns.items()}
            for field, combo in self.columns.items():
                combo.clear()
                combo.addItem("—")
                for index in range(self.width):
                    sample = str(header[index] or "")[:60] if index < len(header) else ""
                    combo.addItem(f"{index + 1}  {sample}")
                combo.setCurrentIndex(max(indexes[field], 0))
            show_rows(start)

        def fit():
            header = self.preview.horizontalHeader()
            fitted = header.sectionResizeMode(0) == QHeaderView.ResizeMode.Stretch
            header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive if fitted else QHeaderView.ResizeMode.Stretch)
            self.fit.setText("Sütunları ekrana sığdır" if fitted else "Sütunları genişlet")
            if fitted:
                for index in range(self.width):
                    header.resizeSection(index, 155)

        refresh()
        for field, index in current.columns.items():
            self.columns[field].setCurrentIndex(index + 1)
        self.start.valueChanged.connect(refresh)
        self.fit.clicked.connect(fit)
        if self.width:
            fit()
        self.ask.clicked.connect(lambda: self.request_suggestion(rows))
        self.suggestion_finished.connect(self.show_suggestion)
        self.apply_suggestion.clicked.connect(self.use_suggestion)
        self.show_rows = show_rows
        self.refresh_preview = refresh

    def request_suggestion(self, rows):
        current = self.start.value()
        shapes = row_shapes(rows, current)
        self.ask.setEnabled(False)
        self.apply_suggestion.setEnabled(False)
        self.ai_status.setText("Yerel model satır yapısını inceliyor…")
        finished = self.suggestion_finished

        def run():
            try:
                result, error = suggest_start(shapes, current), ""
            except (ValueError, OSError, KeyError) as failure:
                result, error = None, str(failure)
            try:
                finished.emit(result, error)
            except RuntimeError:
                pass

        QThreadPool.globalInstance().start(run)

    def show_suggestion(self, result, error):
        self.ask.setEnabled(True)
        if not result:
            self.ai_status.setText(error)
            return
        self.suggested_row, model = result
        self.ai_status.setText(f"Önerilen başlangıç: {self.suggested_row}. satır · {model}")
        self.show_rows(self.suggested_row)
        self.apply_suggestion.setEnabled(True)

    def use_suggestion(self):
        self.start.setValue(self.suggested_row)
        self.refresh_preview()
        self.apply_suggestion.setEnabled(False)

    def validate(self):
        columns = {field: combo.currentIndex() - 1 for field, combo in self.columns.items() if combo.currentIndex() > 0}
        signed = "amount" in columns
        separate = {"credit", "debit"} <= columns.keys()
        end = self.end.value()
        if ("date" not in columns or len(set(columns.values())) != len(columns)
                or (signed and ("credit" in columns or "debit" in columns))
                or (not signed and (not separate or "direction" in columns))
                or (end and end < self.start.value())):
            QMessageBox.warning(self, "Eşleştirmeyi kontrol edin", "Tarih ve tutar sütunlarını, benzersiz sütun seçimlerini ve satır aralığını kontrol edin.")
            return
        currency = self.currency.currentText() if self.currency.currentIndex() else ""
        self.mapping = Mapping(self.start.value(), columns, currency, end, self.order.currentData())
        self.accept()


def write_xls(path, rows):
    if len(rows) > 65535:
        raise ValueError("Bir XLS sayfası en fazla 65.535 hareket alabilir.")
    book = xlwt.Workbook(encoding="utf-8")
    sheet = book.add_sheet("Sayfa1")
    headers = ["Tarih", "Fiş No", "İşlem Açıklaması", "Borç", "Alacak", "", "İşlem Tutarı", "Karşılık Hesap Kodu"]
    date_style = xlwt.easyxf(num_format_str="DD.MM.YYYY")
    money_style = xlwt.easyxf(num_format_str="#,##0.00")
    for index, width in enumerate((14, 10, 56, 18, 18, 5, 19, 24)):
        sheet.col(index).width = width * 256
    for index, title in enumerate(headers):
        if title:
            sheet.write(0, index, title)
    for index, row in enumerate(rows, 1):
        amount = Decimal(row["amount"])
        sheet.write(index, 0, datetime.fromisoformat(row["date"]).date(), date_style)
        sheet.write(index, 1, index)
        sheet.write(index, 2, row["description"])
        sheet.write(index, 3, float(max(amount, 0)), money_style)
        sheet.write(index, 4, float(max(-amount, 0)), money_style)
        sheet.write(index, 6, float(amount), money_style)
        sheet.write(index, 7, row["code"])
    with NamedTemporaryFile(dir=Path(path).parent, suffix=".xls", delete=False) as temp:
        temporary = Path(temp.name)
    try:
        book.save(str(temporary))
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class EvrenReviewDialog(QDialog):
    finished_request = Signal(object, str)

    def __init__(self, parent, candidates, accounts, *, counterparty=False, local_codes=None):
        super().__init__(parent)
        self.candidates, self.accounts = candidates, accounts
        self.counterparty = counterparty
        self.local_codes = local_codes
        self.choices = []
        self.setWindowTitle("EVREN · Cari çakışmaları incele" if counterparty else "EVREN önerileri")
        if local_codes is not None:
            self.setWindowTitle("EVREN · İkinci görüş")
        self.resize(1110 if counterparty else 980, 500)
        layout = QVBoxLayout(self)
        notice = QLabel(
            "EVREN’e yalnız geçici aday etiketleri, gönderici/alıcı rolleri ve giriş/çıkış yönü gider. "
            "Açıklama, firma adları ve hesap kodları bilgisayarda kalır."
            if counterparty else
            "EVREN’e yalnız işlem işaretleri ve genel işlem türleri gönderilir. "
            "Önerilen kodları kaydetmeden önce satırları inceleyin."
        )
        notice.setWordWrap(True)
        if local_codes is not None:
            notice.setText("EVREN’e işlem işaretleri, hareketin yönü ve maskeli hesap adayları gönderilir. Dönen adayın gerçek kodu bilgisayarda bulunur.")
        layout.addWidget(notice)
        form = QFormLayout()
        layout.addLayout(form)
        self.url = QLineEdit(os.getenv("EVREN_BASE_URL") or BASE_URL)
        self.url.setPlaceholderText("EVREN panelindeki API Base URL")
        self.api_key = QLineEdit(os.getenv("EVREN_API_KEY", ""))
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setPlaceholderText("EVREN API anahtarı")
        self.model = QComboBox()
        self.model.addItems(MODELS)
        self.batch = QComboBox()
        for start in range(0, len(candidates), BATCH_SIZE):
            end = min(start + BATCH_SIZE, len(candidates))
            self.batch.addItem(f"{start + 1}–{end} / {len(candidates)}", start)
        form.addRow("API adresi", self.url)
        form.addRow("API anahtarı", self.api_key)
        form.addRow("Model", self.model)
        form.addRow("Gönderilecek grup", self.batch)
        self.table = QTableWidget()
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(34)
        layout.addWidget(self.table, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Kapat")
        self.ask = buttons.addButton("EVREN’e gönder", QDialogButtonBox.ButtonRole.ActionRole)
        self.apply_button = buttons.addButton("Seçili kodları uygula", QDialogButtonBox.ButtonRole.AcceptRole)
        self.apply_button.setVisible(local_codes is None)
        self.apply_button.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.batch.currentIndexChanged.connect(self.preview)
        self.ask.clicked.connect(self.request)
        self.finished_request.connect(self.show_results)
        self.preview()

    def selected_batch(self):
        start = self.batch.currentData()
        return self.candidates[start:start + BATCH_SIZE]

    def preview(self):
        self.choices.clear()
        self.apply_button.setEnabled(False)
        self.status.setText("")
        self.fill_rows()

    def fill_rows(self, results=None):
        rows = []
        for i, (row, features, options) in enumerate(self.selected_batch(), 1):
            category = results[str(i)] if results is not None else None
            local_code = self.local_codes.get(row["line"]) if self.local_codes is not None else None
            comparison = ""
            if self.counterparty:
                direction = "Giriş" if features["yon"] == "giris" else "Çıkış"
                roles = [f"{alias}: {COUNTERPARTY_ROLES[role]}" for alias, role in features["adaylar"].items()]
                evidence = " · ".join([direction, *roles])
                label = "Belirsiz" if results is not None else "Bekliyor"
                if category:
                    code, = options[category]
                    label = " · ".join(part for part in (category, code, self.accounts.get(code)) if part)
            elif self.local_codes is not None and options:
                labels = [f"{alias}: {ACCOUNT_TYPES[kind]}" for alias, kind in features["adaylar"].items()]
                evidence = " · ".join([*features["isaretler"], *labels])
                label = "Belirsiz" if results is not None else "Bekliyor"
                if category:
                    code, = options[category]
                    label = " · ".join(part for part in (code, self.accounts.get(code)) if part)
                    comparison = ("Aynı kod" if code == local_code else "Farklı kod") if local_code else "EVREN adayı"
            else:
                evidence = ", ".join(features["isaretler"])
                label = CATEGORIES[category][1] if category else ("Öneri yok" if results is not None else "Bekliyor")
            local_label = local_code or "Öneri yok" if self.local_codes is not None else ""
            rows.append((row["line"], row["description"], evidence, label, local_label))
            if self.local_codes is not None:
                rows[-1] += (comparison,)
        evidence_header = "Gönderilecek yön ve roller" if self.counterparty else "Gönderilen işaretler"
        suggestion_header = "Önerilen cari hesap" if self.counterparty else "İşlem türü"
        account_header = "Yerel hesap önerisi" if self.local_codes is not None else "Uygulanacak hesap"
        headers = ["Satır", "Açıklama", evidence_header, suggestion_header, account_header]
        if self.local_codes is not None:
            headers[3] = "EVREN önerisi"
            headers.append("Karşılaştırma")
        fill(self.table, headers, rows)
        widths = (55, 240, 250, 220) if self.counterparty else (55, 235, 150, 235)
        for idx, width in enumerate(widths):
            self.table.setColumnWidth(idx, width)
        self.table.horizontalHeader().setStretchLastSection(True)

    def request(self):
        url, api_key, model = self.url.text().strip(), self.api_key.text().strip(), self.model.currentText()
        try:
            endpoint_url(url)
            if not api_key:
                raise ValueError("EVREN API anahtarını girin.")
        except ValueError as error:
            self.status.setText(str(error))
            return
        self.preview()
        self.ask.setEnabled(False)
        self.batch.setEnabled(False)
        self.status.setText("EVREN önerileri bekleniyor…")
        batch = [(str(i), features, options) for i, (_, features, options) in enumerate(self.selected_batch(), 1)]
        requests = {}
        for key, features, options in batch:
            request_model = classify_counterparties if self.counterparty else classify
            if self.local_codes is not None and options:
                request_model = classify_accounts
            requests.setdefault(request_model, []).append((key, features))
        finished = self.finished_request

        def run():
            try:
                result, error = {}, ""
                for request_model, rows in requests.items():
                    records = [{"id": str(i), **features} for i, (_, features) in enumerate(rows, 1)]
                    suggestions = request_model(url, api_key, model, records)
                    result.update((key, suggestions[str(i)]) for i, (key, _) in enumerate(rows, 1))
            except ValueError as failure:
                result, error = None, str(failure)
            try:
                finished.emit(result, error)
            except RuntimeError:
                pass

        QThreadPool.globalInstance().start(run)

    def show_results(self, results, error):
        self.ask.setEnabled(True)
        self.batch.setEnabled(True)
        if error:
            self.status.setText(error)
            return
        self.fill_rows(results)
        if self.local_codes is not None:
            count = sum(category is not None for category in results.values())
            self.status.setText(f"{count} satır için EVREN görüşü geldi.")
            return
        for i, (row, _, options) in enumerate(self.selected_batch()):
            category = results[str(i + 1)]
            if category is None:
                continue
            choice = QComboBox(self.table)
            choice.addItem("Hesap seçin")
            for code in options[category]:
                name = self.accounts.get(code)
                choice.addItem(f"{code} · {name}" if name else code, code)
            choice.setAccessibleName(f'{row["line"]}. satır karşılık hesabı')
            self.table.setCellWidget(i, 4, choice)
            self.choices.append((row, category, choice))
            choice.currentIndexChanged.connect(self.update_apply)
        self.update_apply()
        proposal_type = "cari hesap" if self.counterparty else "işlem türü"
        self.status.setText(f"{len(self.choices)} satıra {proposal_type} önerildi."
                            if self.choices else "Bu grupta öneri üretilmedi.")

    def update_apply(self):
        self.apply_button.setEnabled(bool(self.approved()))

    def approved(self):
        return [(row, category, choice.currentData()) for row, category, choice in self.choices
                if choice.currentData() is not None]


class Window(QMainWindow):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.db = store.db
        self.setWindowTitle("Ekstre Anlamlandırma")
        self.resize(1180, 720)
        self.setAcceptDrops(True)
        body = QWidget()
        self.setCentralWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(18, 15, 18, 15)
        layout.setSpacing(12)
        hero = QWidget()
        hero.setObjectName("hero")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(20, 12, 20, 13)
        hero_layout.setSpacing(14)
        mark = QLabel("▤")
        mark.setObjectName("ledgerMark")
        mark.setFixedSize(48, 48)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_layout.addWidget(mark)
        hero_text = QVBoxLayout()
        hero_text.setSpacing(3)
        hero_layout.addLayout(hero_text, 1)
        title = QLabel("Ekstre Anlamlandırma")
        title.setObjectName("headline")
        subtitle = QLabel("Banka hareketleri ve Zirve aktarımı")
        subtitle.setObjectName("heroSubtitle")
        hero_text.addWidget(title)
        hero_text.addWidget(subtitle)
        layout.addWidget(hero)
        panel = QWidget()
        panel.setObjectName("panel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(12, 10, 12, 10)
        layout.addWidget(panel)
        controls = QHBoxLayout()
        panel_layout.addLayout(controls)
        controls.addWidget(QLabel("Mükellef"))
        self.taxpayer = QComboBox()
        controls.addWidget(self.taxpayer, 1)
        self.add_button(controls, "Mükellef ekle", self.add_taxpayer)
        self.add_button(controls, "Hesap planı", self.manage_accounts)
        self.add_button(controls, "Ekstre yükle", self.choose_files, primary=True)
        self.reset_data_button = self.add_button(controls, "Tüm verileri sıfırla", self.reset_data, tone="danger")
        controls = QHBoxLayout()
        panel_layout.addLayout(controls)
        controls.addWidget(QLabel("Ekstre"))
        self.source = QComboBox()
        controls.addWidget(self.source, 3)
        self.sheet = QComboBox()
        controls.addWidget(self.sheet, 1)
        self.add_button(controls, "Sütunları eşleştir", self.remap)
        self.add_button(controls, "Orijinali kaydet", self.save_original)
        self.delete_source_button = self.add_button(controls, "Seçili ekstreyi sil", self.delete_source, tone="danger")
        self.add_button(controls, "Zirve XLS taslağı", self.export, tone="export")
        self.summary = QLabel()
        self.summary.setObjectName("summary")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)
        movement_page = QWidget()
        movement_layout = QVBoxLayout(movement_page)
        movement_layout.setContentsMargins(8, 8, 8, 8)
        self.movements, self.issues, self.raw = (QTableWidget() for _ in range(3))
        movement_layout.addWidget(self.movements, 1)
        code_controls = QHBoxLayout()
        movement_layout.addLayout(code_controls)
        code_controls.addWidget(QLabel("Karşılık hesap kodu"))
        self.code_field = QLineEdit()
        self.code_field.setObjectName("accountInput")
        self.code_field.setPlaceholderText("Örn. 120")
        self.code_field.setMaximumWidth(200)
        self.code_options = QStandardItemModel(self)
        attach_account_completer(self.code_field, self.code_options)
        self.movements.setItemDelegateForColumn(8, AccountCodeDelegate(self.code_options, self.movements))
        self.movements.setEditTriggers(self.movements.editTriggers() | QAbstractItemView.EditTrigger.AnyKeyPressed)
        self.code_field.returnPressed.connect(self.apply_code)
        code_entry = QHBoxLayout()
        code_entry.setSpacing(0)
        code_entry.addWidget(self.code_field)
        self.add_button(code_entry, "Satıra yaz", self.apply_code, primary=True).setObjectName("applyAccount")
        code_controls.addLayout(code_entry)
        self.add_button(code_controls, "Kod listesini yapıştır", self.paste_codes)
        self.add_button(code_controls, "Kural oluştur", self.create_rule, tone="rule")
        self.add_button(code_controls, "Önerileri incele", self.review_rules, tone="review")
        self.add_button(code_controls, "Kuralları yönet", self.manage_rules, tone="rule")
        self.add_button(code_controls, "Geçmiş fişten öğren", self.learn_rules, tone="rule")
        code_controls.addStretch()
        for table in (self.movements, self.issues, self.raw):
            table.setAlternatingRowColors(True)
            table.verticalHeader().setDefaultSectionSize(30)
            table.horizontalHeader().setStretchLastSection(True)
        tabs.addTab(movement_page, "Hareketler")
        tabs.addTab(self.issues, "Hata kontrolü")
        tabs.addTab(self.raw, "Ham satırlar")
        paste = QShortcut(QKeySequence.StandardKey.Paste, self.movements)
        paste.setContext(Qt.ShortcutContext.WidgetShortcut)
        paste.activated.connect(self.paste_codes)
        self.taxpayer.currentIndexChanged.connect(self.refresh_sources)
        self.source.currentIndexChanged.connect(self.refresh_sheets)
        self.sheet.currentIndexChanged.connect(self.refresh_tables)
        self.movements.itemChanged.connect(self.save_code)
        self.refresh_taxpayers()

    def add_button(self, layout, label, action, primary=False, *, tone=None):
        button = QPushButton(label)
        if primary:
            button.setProperty("primary", True)
        if tone:
            button.setProperty("tone", tone)
        button.clicked.connect(action)
        layout.addWidget(button)
        return button

    def populate(self, combo, items, selected=None):
        combo.blockSignals(True)
        combo.clear()
        for name, key in items:
            combo.addItem(name, key)
        if selected is not None and combo.findData(selected) >= 0:
            combo.setCurrentIndex(combo.findData(selected))
        combo.blockSignals(False)

    def refresh_taxpayers(self, selected=None):
        self.populate(self.taxpayer, ((r["name"], r["id"]) for r in self.db.execute("SELECT * FROM taxpayer ORDER BY name")), selected)
        self.reset_data_button.setEnabled(self.taxpayer.count() > 0)
        self.refresh_sources()

    def refresh_sources(self, _index=None, selected=None):
        query = self.db.execute("SELECT id,name FROM source WHERE taxpayer=? ORDER BY id DESC", (self.taxpayer.currentData(),))
        self.populate(self.source, ((r["name"], r["id"]) for r in query), selected)
        self.refresh_sheets()

    def refresh_sheets(self, _index=None):
        self.delete_source_button.setEnabled(self.source.currentData() is not None)
        result = self.db.execute(
            "SELECT name FROM sheet WHERE source=? ORDER BY EXISTS("
            "SELECT 1 FROM movement WHERE movement.source=sheet.source AND movement.sheet=sheet.name"
            ") DESC, rowid", (self.source.currentData(),),
        )
        self.populate(self.sheet, ((row[0], row[0]) for row in result))
        self.refresh_tables()

    def keys(self):
        return self.source.currentData(), self.sheet.currentData()

    def source_row(self):
        return self.db.execute("SELECT * FROM source WHERE id=? AND taxpayer=?",
                               (self.source.currentData(), self.taxpayer.currentData())).fetchone()

    def raw_rows(self):
        source = self.source_row()
        if source and self.sheet.currentData() is not None:
            try:
                return read_sheets(source["original"], source["name"]).get(self.sheet.currentData(), [])
            except Exception:
                return []
        return []

    def refresh_tables(self, _index=None):
        accounts = self.store.accounts(self.taxpayer.currentData())
        if accounts != getattr(self, "accounts", None):
            self.accounts = accounts
            self.code_options.clear()
            for code, name in accounts.items():
                option = QStandardItem(f"{code}  ·  {name}" if name else code)
                option.setData(code, ACCOUNT_CODE_ROLE)
                option.setToolTip(option.text())
                self.code_options.appendRow(option)
        items = list(self.db.execute("SELECT * FROM movement WHERE source=? AND sheet=? ORDER BY line", self.keys()))
        issues = list(self.db.execute("SELECT line,message FROM issue WHERE source=? AND sheet=? ORDER BY line", self.keys()))
        warning_rows = {line for line, message in issues if not message.startswith("Bilgi:")}
        self.movements.blockSignals(True)
        values = []
        for row in items:
            amount = Decimal(row["amount"])
            values.append((row["line"], row["date"], row["description"], max(amount, 0),
                           max(-amount, 0), row["balance"], row["currency"] or "Belirsiz",
                           "Kontrol" if row["line"] in warning_rows else "", row["code"], self.account_name(row["code"])))
        fill(self.movements, ["Satır", "Tarih", "Açıklama", "Giriş", "Çıkış", "Bakiye", "Birim", "Durum",
                              "Karşılık hesap kodu", "Hesap adı"], values)
        self.movements.blockSignals(True)
        dark = self.movements.palette().color(QPalette.ColorRole.Base).lightness() < 128
        warning_background = QColor("#46252c" if dark else "#ffe3e3")
        warning_text = QColor("#fff1f2" if dark else "#481820")
        for index, row in enumerate(items):
            item = self.movements.item(index, 8)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            for column in (3, 4, 5):
                self.movements.item(index, column).setTextAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if row["line"] in warning_rows:
                for column in range(self.movements.columnCount()):
                    item = self.movements.item(index, column)
                    item.setBackground(warning_background)
                    item.setForeground(warning_text)
            elif not dark:
                for column, color in ((3, "#08655d"), (4, "#99451f")):
                    if values[index][column]:
                        self.movements.item(index, column).setForeground(QColor(color))
        self.movements.blockSignals(False)
        for column, width in enumerate((54, 150, 258, 80, 80, 83, 65, 67, 145, 140)):
            self.movements.setColumnWidth(column, width)
        fill(self.issues, ["Kaynak satır", "Açıklama"], issues)
        rows = self.raw_rows()
        width = max((len(row) for row in rows), default=0)
        fill(self.raw, [str(i + 1) for i in range(width)], rows)
        if self.source.currentData():
            warning_count = sum(not issue[1].startswith("Bilgi:") for issue in issues)
            summary = f"{len(items)} hareket  ·  {warning_count} kontrol kaydı  ·  {len(rows)} ham satır"
            if not items and issues:
                summary += f"\n{issues[0][1]}"
            self.summary.setText(summary)
        else:
            self.summary.setText("Bir mükellef ekleyin veya seçin, ardından bir ekstre yükleyin.")

    def add_taxpayer(self):
        name, accepted = QInputDialog.getText(self, "Mükellef ekle", "Firma adı")
        if accepted and name.strip():
            try:
                with self.db:
                    cursor = self.db.execute("INSERT INTO taxpayer(name) VALUES(?)", (name.strip(),))
                self.refresh_taxpayers(cursor.lastrowid)
            except sqlite3.IntegrityError:
                QMessageBox.warning(self, "Mükellef", "Bu firma adı zaten kayıtlı.")

    def choose_files(self):
        if self.taxpayer.currentData() is None:
            QMessageBox.information(self, "Mükellef seçin", "Ekstre yüklemek için önce bir mükellef ekleyin.")
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "Ekstre seç", "", "Ekstreler (*.xls *.xlsx *.csv)")
        self.import_paths(paths)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        if self.taxpayer.currentData() is None:
            QMessageBox.information(self, "Mükellef seçin", "Ekstre yüklemek için önce bir mükellef ekleyin.")
            return
        event.acceptProposedAction()
        self.import_paths([url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()])

    def import_paths(self, paths):
        taxpayer = self.taxpayer.currentData()
        selected = None
        for name in paths:
            path = Path(name)
            try:
                if path.suffix.lower() not in (".xls", ".xlsx", ".csv"):
                    raise ValueError("XLS, XLSX veya CSV seçin.")
                data = path.read_bytes()
                selected, new = self.store.add_source(taxpayer, path.name, data)
                previous = {}
                if not new:
                    previous = dict(self.db.execute("SELECT name,mapping FROM sheet WHERE source=?", (selected,)))
                    if previous and all(previous.values()):
                        self.statusBar().showMessage(f"{path.name} bu mükellefte zaten kayıtlı.", 6000)
                        continue
                try:
                    sheets = read_sheets(data, path.name)
                except Exception as error:
                    self.store.replace_sheet(selected, "Dosya", [], None, f"Dosya açılamadı. Orijinal saklandı. {error}")
                    continue
                for sheet, rows in sheets.items():
                    if previous.get(sheet):
                        continue
                    mapping = detect(rows, path.name)
                    for line in range(2, min(len(rows), 151) + 1):
                        stored = self.db.execute("SELECT mapping FROM profile WHERE taxpayer=? AND signature=?",
                                                 (taxpayer, signature(rows, line))).fetchone()
                        if stored:
                            profile = Mapping(**json.loads(stored[0]))
                            profile.currency = mapping.currency if mapping else ""
                            mapping = profile
                            mapping.start = line
                            break
                    self.store.replace_sheet(selected, sheet, rows, mapping)
                if previous.get("Dosya", False) is None and "Dosya" not in sheets:
                    with self.db:
                        self.db.execute("DELETE FROM issue WHERE source=? AND sheet='Dosya'", (selected,))
                        self.db.execute("DELETE FROM sheet WHERE source=? AND name='Dosya' AND mapping IS NULL", (selected,))
            except (OSError, ValueError, sqlite3.Error) as error:
                QMessageBox.warning(self, "Ekstre yükleme", f"{path.name}\n{error}")
        self.refresh_sources(selected=selected)

    def remap(self):
        rows = self.raw_rows()
        if not rows:
            QMessageBox.information(self, "Sütun eşleştirme", "Eşleştirilecek hareket tablosu bulunamadı.")
            return
        current = self.db.execute("SELECT mapping FROM sheet WHERE source=? AND name=?", self.keys()).fetchone()
        mapping = (Mapping(**json.loads(current[0])) if current and current[0]
                   else detect(rows, self.source_row()["name"]) or Mapping(2, {}))
        dialog = MappingDialog(self, rows, mapping)
        if dialog.exec():
            self.store.replace_sheet(*self.keys(), rows, dialog.mapping)
            key = signature(rows, dialog.mapping.start)
            values = vars(dialog.mapping)
            if key:
                profile = {**values, "end": 0, "currency": ""}
                with self.db:
                    self.db.execute("INSERT OR REPLACE INTO profile VALUES(?,?,?)",
                                    (self.taxpayer.currentData(), key, json.dumps(profile)))
            self.refresh_tables()

    def save_original(self):
        source = self.source_row()
        if source:
            path, _ = QFileDialog.getSaveFileName(self, "Orijinali kaydet", source["name"])
            if path:
                try:
                    Path(path).write_bytes(source["original"])
                except OSError as error:
                    QMessageBox.warning(self, "Orijinal kaydedilemedi", str(error))

    def reset_data(self):
        taxpayer_count, source_count = self.db.execute(
            "SELECT (SELECT COUNT(*) FROM taxpayer), (SELECT COUNT(*) FROM source)",
        ).fetchone()
        if not taxpayer_count:
            return
        answer = QMessageBox.question(
            self, "Tüm verileri sıfırla",
            f"Uygulamadaki {taxpayer_count} mükellef ve {source_count} ekstre kalıcı olarak silinsin mi?\n\n"
            "Ekstre hareketleri, hesap planları, kayıtlı kurallar ve içe aktarma eşleştirmeleri de silinecek. "
            "Bilgisayarınızdaki orijinal dosyalar korunur.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.store.reset_data()
        except sqlite3.Error as error:
            QMessageBox.warning(self, "Veriler sıfırlanamadı", str(error))
            return
        self.code_field.clear()
        self.refresh_taxpayers()
        self.statusBar().showMessage("Uygulama verileri sıfırlandı.", 6000)

    def delete_source(self):
        taxpayer = self.taxpayer.currentData()
        source = self.source.currentData()
        if source is None:
            return
        try:
            record = self.db.execute(
                "SELECT name,digest FROM source WHERE id=? AND taxpayer=?", (source, taxpayer),
            ).fetchone()
            if record is not None:
                answer = QMessageBox.question(
                    self, "Seçili ekstreyi sil",
                    f'{self.taxpayer.currentText()} mükellefine ait “{record["name"]}” silinsin mi?\n\n'
                    "Ekstreye ait tüm sayfalar ve işlenmiş hareketler uygulamadan silinecek.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
            deleted = record is not None and self.store.delete_source(taxpayer, source, record["digest"])
        except sqlite3.Error as error:
            QMessageBox.warning(self, "Ekstre silinemedi", str(error))
            return
        self.refresh_sources()
        message = "Ekstre silindi." if deleted else "Ekstre kaydı artık mevcut değil."
        self.statusBar().showMessage(message, 6000)

    def save_code(self, item):
        if item.column() == 8:
            line = int(self.movements.item(item.row(), 0).text())
            code = item.text().strip()
            with self.db:
                self.db.execute("UPDATE movement SET code=? WHERE source=? AND sheet=? AND line=?",
                                (code, *self.keys(), line))
            signals_blocked = self.movements.blockSignals(True)
            item.setToolTip(code)
            self.show_account_name(item.row(), code)
            self.movements.blockSignals(signals_blocked)

    def account_name(self, code):
        if not code or not self.accounts:
            return ""
        return self.accounts.get(code, "Planda yok")

    def show_account_name(self, row, code):
        item = self.movements.item(row, 9)
        name = self.account_name(code)
        item.setText(name)
        item.setToolTip(name)

    def apply_code(self):
        if self.update_codes([self.code_field.text().strip()]):
            self.code_field.clear()

    def paste_codes(self):
        text = QApplication.clipboard().text().rstrip("\r\n")
        if not text.strip():
            self.statusBar().showMessage("Panoda yapıştırılacak hesap kodu bulunamadı.", 4000)
            return
        if "\t" in text:
            QMessageBox.information(self, "Hesap kodlarını yapıştır", "Excel’de yalnızca hesap kodu sütununu kopyalayın.")
            return
        self.update_codes([line.strip() for line in text.splitlines()])

    def update_codes(self, codes):
        first = self.movements.currentRow()
        if first < 0 or first + len(codes) > self.movements.rowCount():
            QMessageBox.information(self, "Karşılık hesap kodu",
                                    "Hareket tablosunda başlangıç satırını seçin. Kod listesi kalan satır sayısını aşmamalı.")
            return False
        source, sheet = self.keys()
        updates = [(code, source, sheet, int(self.movements.item(index, 0).text()))
                   for index, code in enumerate(codes, first)]
        with self.db:
            self.db.executemany("UPDATE movement SET code=? WHERE source=? AND sheet=? AND line=?", updates)
        self.movements.blockSignals(True)
        for index, code in enumerate(codes, first):
            item = self.movements.item(index, 8)
            item.setText(code)
            item.setToolTip(code)
            self.show_account_name(index, code)
        self.movements.blockSignals(False)
        self.statusBar().showMessage(f"{len(codes)} hareketin hesap kodu güncellendi.", 4000)
        return True

    def manage_accounts(self):
        taxpayer = self.taxpayer.currentData()
        if taxpayer is None:
            QMessageBox.information(self, "Hesap planı", "Önce bir mükellef ekleyin veya seçin.")
            return
        dialog = QDialog(self)
        taxpayer_name = self.taxpayer.currentText()
        dialog.setWindowTitle(f"Hesap planı · {taxpayer_name}")
        dialog.resize(760, 560)
        layout = QVBoxLayout(dialog)
        help_text = QLabel("Zirve Excel'ini doğrudan yükleyebilir veya hesap kodu ve adı sütunlarını yapıştırabilirsiniz.")
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        table = QTableWidget()
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        layout.addWidget(table, 1)
        selection_buttons = QHBoxLayout()
        layout.addLayout(selection_buttons)
        form = QFormLayout()
        layout.addLayout(form)
        code_field, name_field = QLineEdit(), QLineEdit()
        form.addRow("Hesap kodu", code_field)
        form.addRow("Hesap adı", name_field)
        status = QLabel()
        layout.addWidget(status)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)

        def refresh_selection():
            count = len(table.selectionModel().selectedRows())
            choose_all.setEnabled(count < table.rowCount())
            clear_all.setEnabled(count > 0)
            remove_selected.setEnabled(count > 0)

        def refresh():
            accounts = self.store.accounts(taxpayer)
            fill(table, ["Hesap kodu", "Hesap adı"], list(accounts.items()))
            table.setColumnWidth(0, 170)
            table.horizontalHeader().setStretchLastSection(True)
            status.setText(f"{len(accounts)} kayıtlı hesap")
            refresh_selection()

        def save(entries):
            entries = list(entries)
            if not entries or any(len(entry) != 2 for entry in entries):
                QMessageBox.warning(dialog, "Hesap planı", "Hesap kodu ve hesap adı olmak üzere iki sütun girin.")
                return
            accounts = self.store.accounts(taxpayer)
            changes = sum(code.strip() in accounts and accounts[code.strip()] != name.strip() for code, name in entries)
            if changes and QMessageBox.question(dialog, "Hesap planı", f"{changes} mevcut hesabın adı güncellensin mi?") != QMessageBox.StandardButton.Yes:
                return
            try:
                saved = self.store.save_accounts(taxpayer, entries)
            except ValueError as error:
                QMessageBox.warning(dialog, "Hesap planı", str(error))
                return
            refresh()
            status.setText(f"{saved} hesap kaydedildi · {table.rowCount()} kayıtlı hesap")

        def paste():
            entries = (row for row in csv.reader(StringIO(QApplication.clipboard().text()), dialect="excel-tab")
                       if any(cell.strip() for cell in row))
            save(entries)

        def import_zirve():
            filename, _ = QFileDialog.getOpenFileName(dialog, "Zirve hesap planını aç", "", "Excel hesap planı (*.xlsx *.xls)")
            if not filename:
                return
            try:
                entries = read_zirve_accounts(Path(filename))
            except Exception as error:
                QMessageBox.warning(dialog, "Hesap planı açılamadı", str(error))
                return
            save(entries)

        def select(row, _column):
            code_field.setText(table.item(row, 0).text())
            name_field.setText(table.item(row, 1).text())

        def remove():
            codes = [index.data() for index in table.selectionModel().selectedRows()]
            if not codes:
                return
            answer = QMessageBox.question(
                dialog, "Hesapları plandan kaldır",
                f"“{taxpayer_name}” mükellefinin hesap planından {len(codes)} hesap kaldırılsın mı?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            try:
                self.store.delete_accounts(taxpayer, codes)
            except sqlite3.Error as error:
                QMessageBox.warning(dialog, "Hesaplar kaldırılamadı", str(error))
                return
            code_field.clear()
            name_field.clear()
            refresh()

        table.cellClicked.connect(select)
        choose_all = self.add_button(selection_buttons, "Tümünü seç", table.selectAll)
        clear_all = self.add_button(selection_buttons, "Seçimi kaldır", table.clearSelection)
        remove_selected = self.add_button(selection_buttons, "Seçili hesapları kaldır", remove)
        table.itemSelectionChanged.connect(refresh_selection)
        selection_buttons.addStretch()
        self.add_button(buttons, "Zirve Excel’i yükle", import_zirve, primary=True)
        self.add_button(buttons, "Hesabı kaydet", lambda: save([(code_field.text(), name_field.text())]))
        self.add_button(buttons, "Excel'den yapıştır", paste)
        buttons.addStretch()
        self.add_button(buttons, "Kapat", dialog.accept)
        refresh()
        dialog.exec()
        self.refresh_tables()

    def create_rule(self):
        index = self.movements.currentRow()
        row = self.db.execute(
            "SELECT * FROM movement WHERE source=? AND sheet=? AND line=?",
            (*self.keys(), int(self.movements.item(index, 0).text()) if index >= 0 else None),
        ).fetchone()
        direction = movement_direction(row["amount"]) if row else 0
        if not row or not row["code"] or not row["currency"] or not normalized(row["description"]) or not direction:
            QMessageBox.information(self, "Kural oluştur",
                                    "Açıklaması, para birimi, işlem yönü ve karşılık hesap kodu belli olan bir hareket seçin.")
            return
        taxpayer = self.taxpayer.currentData()
        original = normalized(row["description"])
        scoped_rows = [(movement, normalized(movement["description"])) for movement in
                       self.store.movements_in_rule_scope(taxpayer, *self.keys(), row["currency"], direction)]
        dialog = QDialog(self)
        dialog.setWindowTitle("Mükellefe özel hesap kodu kuralı")
        dialog.resize(920, 560)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        layout.addLayout(form)
        form.addRow("Mükellef", QLabel(self.taxpayer.currentText()))
        form.addRow("Kod ve kapsam", QLabel(f'{row["code"]}  ·  {row["currency"]}  ·  {"Giriş" if direction > 0 else "Çıkış"}'))
        mode = QComboBox()
        mode.addItem("Açıklamanın tamamı eşleşsin", "exact")
        mode.addItem("Açıklama bu kelime veya ifadeyi içersin", "contains")
        form.addRow("Eşleşme", mode)
        pattern = QLineEdit(row["description"].strip())
        form.addRow("Açıklama kalıbı", pattern)
        hint = QLabel("Kural, yalnızca bu mükellefte ve yukarıdaki işlem yönü ile para biriminde öneri üretir.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        preview_status = QLabel()
        preview_status.setObjectName("summary")
        preview_status.setWordWrap(True)
        layout.addWidget(preview_status)
        preview = QTableWidget()
        preview.setAlternatingRowColors(True)
        layout.addWidget(preview, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        save = buttons.addButton("Kuralı kaydet", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Vazgeç")
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        def refresh_preview():
            key = normalized(pattern.text())
            kind = mode.currentData()
            hits = [movement for movement, text in scoped_rows if matches_pattern(text, key, kind)]
            blanks = sum(not movement["code"] for movement in hits)
            valid = matches_pattern(original, key, kind)
            save.setEnabled(valid)
            if valid:
                preview_status.setText(f"Bu ekstre sayfasında {len(hits)} eşleşme · {blanks} kodu boş · {len(hits) - blanks} kodu dolu")
            else:
                preview_status.setText("Kaydetmek için kalıp seçili hareketin açıklamasıyla eşleşmeli.")
            fill(preview, ["Satır", "Açıklama", "Tutar", "Mevcut kod"],
                 [(movement["line"], movement["description"], movement["amount"], movement["code"] or "Boş")
                  for movement in hits])
            header = preview.horizontalHeader()
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            preview.setColumnWidth(0, 60)
            preview.setColumnWidth(2, 105)
            preview.setColumnWidth(3, 115)
            if kind == "contains":
                hint.setText("Ortak kelimeyi veya ifadeyi yazın. Örneğin uzun bir şirket açıklamasından tekrar eden bölümü seçin.")
            else:
                hint.setText("Tam açıklama, aynı açıklamayla gelen hareketleri bulur. Ortak bir ifade aramak için İçerir seçeneğini kullanın.")

        def commit():
            key = normalized(pattern.text())
            kind = mode.currentData()
            if not matches_pattern(original, key, kind):
                QMessageBox.warning(dialog, "Kalıbı kontrol edin", "Kalıp seçili hareketin açıklamasıyla eşleşmeli.")
                return
            previous = self.db.execute(
                "SELECT code FROM account_rule WHERE taxpayer=? AND mode=? AND pattern=? AND currency=? AND direction=?",
                (taxpayer, kind, key, row["currency"], direction),
            ).fetchone()
            if previous and previous["code"] != row["code"]:
                answer = QMessageBox.question(dialog, "Mevcut kuralı güncelle",
                                              f'Bu kuralın kodu {previous["code"]}. Yeni kod {row["code"]} olarak kaydedilsin mi?')
                if answer != QMessageBox.StandardButton.Yes:
                    return
            self.store.save_rule(taxpayer, kind, pattern.text(), row["currency"], direction, row["code"])
            dialog.accept()

        save.clicked.connect(commit)
        pattern.textChanged.connect(refresh_preview)
        mode.currentIndexChanged.connect(refresh_preview)
        refresh_preview()
        if dialog.exec():
            self.statusBar().showMessage("Kural kaydedildi. Önerileri inceleyerek seçili ekstreye uygulayabilirsiniz.", 6000)

    def review_rules(self):
        taxpayer = self.taxpayer.currentData()
        source, sheet = self.keys()
        matches, conflicts = self.store.reviewable_rule_proposals(taxpayer, source, sheet)
        opinion_rows, _ = self.store.evren_second_opinions(taxpayer, source, sheet)
        opinion_lines = {row["line"] for row, _, _ in opinion_rows}
        transfer_lines = {row["line"] for row, _, _ in self.store.evren_counterparty_candidates(taxpayer, source, sheet)}
        evren_lines = transfer_lines | opinion_lines
        pending, unknown = self.db.execute(
            "SELECT count(*), count(CASE WHEN currency='' THEN 1 END) "
            "FROM movement WHERE source=? AND sheet=? AND code=''", (source, sheet),
        ).fetchone()
        plan_count = sum(evidence.startswith("Hesap planı · ") for _, _, evidence in matches)
        summary = (f"{pending} kodu boş · {len(matches) - plan_count} kural önerisi · {plan_count} hesap planı önerisi"
                   f" · {len(conflicts)} çakışma · {pending - len(matches) - len(conflicts)} önerisiz")
        if unknown:
            summary += f"\n{unknown} boş satırda para birimi belirsiz."
        dialog = QDialog(self)
        dialog.setWindowTitle("Hesap kodu önerilerini incele")
        dialog.resize(1120, 590)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(summary))
        if evren_lines:
            guidance = QLabel("İkinci görüş almak istediğiniz satırları EVREN sütununda işaretleyin.")
            guidance.setWordWrap(True)
            layout.addWidget(guidance)
        table = QTableWidget()
        table.verticalHeader().setDefaultSectionSize(34)
        layout.addWidget(table, 1)
        listed = {row["line"] for row, *_ in matches + conflicts}
        extra_bills = [row for row, _, _ in opinion_rows if row["line"] not in listed]
        review_rows = [row for row, *_ in matches + conflicts] + extra_bills
        fill(table, ["Uygula", "Satır", "Açıklama", "Tutar", "Birim", "Hesap kodu", "Öneri kaynağı", "EVREN"],
             [("", row["line"], row["description"], row["amount"], row["currency"], code, rule, "")
              for row, code, rule in matches] +
             [("", row["line"], row["description"], row["amount"], row["currency"], "", "Çakışma · hesap seçin", "")
              for row, _ in conflicts] +
             [("", row["line"], row["description"], row["amount"], row["currency"], "", "Fatura ödemesi", "")
              for row in extra_bills])
        table.setColumnHidden(7, not evren_lines)
        for index, (_, _, evidence) in enumerate(matches):
            item = table.item(index, 0)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked if evidence.startswith("Hesap planı · ") else Qt.CheckState.Checked)
        conflict_choices = []
        evren_items = {}
        if conflicts:
            accounts = self.store.accounts(taxpayer)
            for index, (row, codes) in enumerate(conflicts, start=len(matches)):
                choice = QComboBox(table)
                choice.addItem(f"Hesap seçin ({len(codes)} aday)")
                for code in codes:
                    name = accounts.get(code)
                    choice.addItem(f"{code} · {name}" if name else code, code)
                choice.setAccessibleName(f'{row["line"]}. satır karşılık hesabı')
                table.setCellWidget(index, 5, choice)
                conflict_choices.append((row, choice))
        for index, row in enumerate(review_rows):
            if row["line"] in evren_lines:
                item = table.item(index, 7)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked)
                evren_items[row["line"]] = item
        for column, width in enumerate((62, 58, 300, 105, 65, 230)):
            table.setColumnWidth(column, width)
        table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        table.setColumnWidth(7, 72)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        evren = buttons.addButton("EVREN ile öner", QDialogButtonBox.ButtonRole.ActionRole)
        evren.setEnabled(pending > len(matches) + len(conflicts) and bool(self.accounts))
        evren.clicked.connect(lambda: dialog.done(2))
        ask_conflicts = buttons.addButton("Seçilenleri EVREN’e sor", QDialogButtonBox.ButtonRole.ActionRole)
        ask_conflicts.setVisible(bool(evren_items))
        ask_conflicts.clicked.connect(lambda: dialog.done(3))
        choose_evren = buttons.addButton("Tüm EVREN satırlarını seç", QDialogButtonBox.ButtonRole.ActionRole)
        choose_evren.setVisible(bool(evren_items))
        choose_all = buttons.addButton("Tümünü seç", QDialogButtonBox.ButtonRole.ActionRole)
        clear_all = buttons.addButton("Seçimi kaldır", QDialogButtonBox.ButtonRole.ActionRole)
        apply = buttons.addButton("Seçili önerileri uygula", QDialogButtonBox.ButtonRole.AcceptRole)

        def update_apply():
            selected = sum(table.item(i, 0).checkState() == Qt.CheckState.Checked for i in range(len(matches)))
            has_choices = any(choice.currentData() is not None for _, choice in conflict_choices)
            has_evren_selection = any(item.checkState() == Qt.CheckState.Checked for item in evren_items.values())
            apply.setEnabled(selected > 0 or has_choices)
            ask_conflicts.setEnabled(has_evren_selection)
            choose_evren.setEnabled(any(item.checkState() != Qt.CheckState.Checked for item in evren_items.values()))
            clear_all.setEnabled(selected > 0 or has_choices or has_evren_selection)
            choose_all.setEnabled(selected < len(matches))

        def toggle_all(state):
            table.blockSignals(True)
            for i in range(len(matches)):
                table.item(i, 0).setCheckState(state)
            if state == Qt.CheckState.Unchecked:
                for item in evren_items.values():
                    item.setCheckState(state)
            table.blockSignals(False)
            if state == Qt.CheckState.Unchecked:
                for _, choice in conflict_choices:
                    choice.setCurrentIndex(0)
            update_apply()

        def select_evren_items():
            table.blockSignals(True)
            for item in evren_items.values():
                item.setCheckState(Qt.CheckState.Checked)
            table.blockSignals(False)
            update_apply()

        table.itemChanged.connect(update_apply)
        for _, choice in conflict_choices:
            choice.currentIndexChanged.connect(update_apply)
        choose_all.clicked.connect(lambda: toggle_all(Qt.CheckState.Checked))
        choose_evren.clicked.connect(select_evren_items)
        clear_all.clicked.connect(lambda: toggle_all(Qt.CheckState.Unchecked))
        update_apply()
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Kapat")
        buttons.rejected.connect(dialog.reject)
        apply.clicked.connect(dialog.accept)
        layout.addWidget(buttons)
        action = dialog.exec()
        if action == 2:
            self.review_evren(taxpayer, source, sheet)
        elif action == 3:
            lines = {line for line, item in evren_items.items() if item.checkState() == Qt.CheckState.Checked}
            if lines - transfer_lines:
                candidates, codes = self.store.evren_second_opinions(taxpayer, source, sheet, lines - transfer_lines)
                if candidates:
                    EvrenReviewDialog(self, candidates, self.store.accounts(taxpayer), local_codes=codes).exec()
            if lines & transfer_lines:
                self.review_evren(taxpayer, source, sheet, counterparty_lines=lines & transfer_lines)
        elif action == QDialog.DialogCode.Accepted:
            selected = [match for index, match in enumerate(matches)
                        if table.item(index, 0).checkState() == Qt.CheckState.Checked]
            selected_conflicts = [(row, choice.currentData()) for row, choice in conflict_choices
                                  if choice.currentData() is not None]
            applied = self.store.apply_rule_proposals(taxpayer, source, sheet, selected, selected_conflicts)
            self.refresh_tables()
            self.statusBar().showMessage(f"{applied} hareketin hesap kodu güncellendi.", 6000)

    def review_evren(self, taxpayer, source, sheet, *, counterparty_lines=None):
        counterparty = counterparty_lines is not None
        if counterparty:
            candidates = self.store.evren_counterparty_candidates(taxpayer, source, sheet, counterparty_lines)
            empty_message = "Seçili satırlarda EVREN’e uygun açık cari transfer çakışması kalmadı."
        else:
            regular, options = self.store.evren_candidates(taxpayer, source, sheet)
            candidates = [(row, features, options) for row, features in regular]
            empty_message = "Güvenle maskelenebilen ve hesap planında adayı bulunan önerisiz satır yok."
        if not candidates:
            QMessageBox.information(self, "EVREN önerileri", empty_message)
            return
        dialog = EvrenReviewDialog(self, candidates, self.store.accounts(taxpayer), counterparty=counterparty)
        if dialog.exec():
            approved = dialog.approved()
            applied = self.store.apply_evren_proposals(
                taxpayer, source, sheet, approved, reviewed_conflicts=candidates if counterparty else None,
            )
            self.refresh_tables()
            message = f"{applied} hareketin hesap kodu güncellendi."
            if applied < len(approved):
                message += f" Veri veya kurallar değiştiği için {len(approved) - applied} seçim atlandı."
            self.statusBar().showMessage(message, 6000)

    def edit_saved_rule(self, parent, rule):
        dialog = QDialog(parent)
        dialog.setWindowTitle("Kuralı düzenle")
        dialog.resize(550, 240)
        layout = QFormLayout(dialog)
        pattern = QLineEdit(rule["label"])
        mode = QComboBox()
        mode.addItem("Tam açıklama", "exact")
        mode.addItem("İçerir", "contains")
        mode.setCurrentIndex(mode.findData(rule["mode"]))
        currency = QComboBox()
        currency.addItems(sorted(set(CURRENCIES.values()) | {rule["currency"]}))
        currency.setCurrentText(rule["currency"])
        direction = QComboBox()
        direction.addItem("Giriş", 1)
        direction.addItem("Çıkış", -1)
        direction.setCurrentIndex(direction.findData(rule["direction"]))
        code = QLineEdit(rule["code"])
        attach_account_completer(code, self.code_options)
        layout.addRow("Açıklama kalıbı", pattern)
        layout.addRow("Eşleşme", mode)
        layout.addRow("Para birimi", currency)
        layout.addRow("Yön", direction)
        layout.addRow("Hesap kodu", code)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Vazgeç")
        save = buttons.addButton("Kaydet", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.rejected.connect(dialog.reject)
        layout.addRow(buttons)

        def commit():
            try:
                self.store.update_rule(rule, mode.currentData(), pattern.text(), currency.currentText(),
                                       direction.currentData(), code.text())
            except (ValueError, sqlite3.Error) as error:
                QMessageBox.warning(dialog, "Kural kaydedilemedi", str(error))
                return
            dialog.accept()

        save.clicked.connect(commit)
        return dialog.exec() == QDialog.DialogCode.Accepted

    def manage_rules(self):
        taxpayer = self.taxpayer.currentData()
        if taxpayer is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Kurallar · {self.taxpayer.currentText()}")
        dialog.resize(820, 470)
        layout = QVBoxLayout(dialog)
        table = QTableWidget()
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        layout.addWidget(table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        choose_all = buttons.addButton("Tümünü seç", QDialogButtonBox.ButtonRole.ActionRole)
        clear = buttons.addButton("Seçimi kaldır", QDialogButtonBox.ButtonRole.ActionRole)
        edit = buttons.addButton("Kuralı düzenle", QDialogButtonBox.ButtonRole.ActionRole)
        remove = buttons.addButton("Seçili kuralları sil", QDialogButtonBox.ButtonRole.ActionRole)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("Kapat")
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        rules = []

        def selected():
            return [rules[index.row()] for index in table.selectionModel().selectedRows()]

        def update_buttons():
            count = len(selected())
            choose_all.setEnabled(count < len(rules))
            clear.setEnabled(count > 0)
            edit.setEnabled(count == 1)
            remove.setEnabled(count > 0)

        def refresh():
            rules[:] = self.store.account_rules(taxpayer)
            fill(table, ["Açıklama kalıbı", "Eşleşme", "Birim", "Yön", "Hesap kodu"],
                 [(rule["label"], "Tam açıklama" if rule["mode"] == "exact" else "İçerir",
                   rule["currency"], "Giriş" if rule["direction"] > 0 else "Çıkış", rule["code"]) for rule in rules])
            table.setColumnWidth(0, 290)
            table.horizontalHeader().setStretchLastSection(True)
            table.clearSelection()
            update_buttons()

        def delete():
            chosen = selected()
            if not chosen or QMessageBox.question(dialog, "Kuralları sil",
                    f"Seçili {len(chosen)} kural silinsin mi?", defaultButton=QMessageBox.StandardButton.No
            ) != QMessageBox.StandardButton.Yes:
                return
            try:
                removed = self.store.delete_rules(chosen)
            except sqlite3.Error as error:
                QMessageBox.warning(dialog, "Kurallar silinemedi", str(error))
                return
            refresh()
            self.statusBar().showMessage(f"{removed} kural silindi.", 6000)

        def edit_selected():
            chosen = selected()
            if len(chosen) == 1 and self.edit_saved_rule(dialog, chosen[0]):
                refresh()
                self.statusBar().showMessage("Kural güncellendi.", 6000)

        choose_all.clicked.connect(table.selectAll)
        clear.clicked.connect(table.clearSelection)
        edit.clicked.connect(edit_selected)
        remove.clicked.connect(delete)
        table.itemSelectionChanged.connect(update_buttons)
        refresh()
        dialog.exec()

    def learn_rules(self):
        taxpayer = self.taxpayer.currentData()
        rows = list(self.db.execute("SELECT * FROM movement WHERE source=? AND sheet=? ORDER BY line", self.keys()))
        if not rows or not any(row["currency"] for row in rows):
            QMessageBox.information(self, "Geçmiş fişten öğren",
                                    "Bir ham ekstre seçin ve para birimini Sütunları eşleştir ekranında doğrulayın.")
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Zirve yevmiyesini veya muhasebe fişini aç", "",
            "Zirve kayıtları (*.xlsx *.xls *.pdf);;Yevmiye Excel (*.xlsx *.xls);;Muhasebe fişi PDF (*.pdf)",
        )
        if not path:
            return
        try:
            file = Path(path)
            entries = list(voucher_entries(file) if file.suffix.lower() == ".pdf" else journal_entries(file))
        except Exception as error:
            QMessageBox.warning(self, "Geçmiş fiş açılamadı", str(error))
            return
        if not entries:
            QMessageBox.information(self, "Geçmiş fişten öğren",
                                    "Dosyada okunabilir Zirve banka hareketi bulunamadı. Detay hesapları açık Yevmiye Excel'i veya metin içeren Muhasebe Fişi PDF'si seçin.")
            return
        bank_accounts = {code: name for code, name, *_ in entries if code.split(".")[0] == "102"}
        options = [f"{code} — {name}" for code, name in sorted(bank_accounts.items())]
        if options:
            choice, accepted = QInputDialog.getItem(self, "Banka hesabını seç", "Fişteki banka hesabı", options)
            bank_code = choice.split(" — ", 1)[0]
        else:
            bank_code, accepted = QInputDialog.getText(self, "Banka hesabını seç", "Fişteki banka hesap kodu")
        if not accepted:
            return
        bank_code = bank_code.strip()
        bank_dates = [entry[2] for entry in entries if entry[0] == bank_code]
        first_date = min(row["date"][:10] for row in rows)
        history_currency = None
        if bank_dates and max(bank_dates) < first_date:
            currencies = sorted({row["currency"] for row in rows if row["currency"]})
            history_currency, accepted = QInputDialog.getItem(
                self, "Geçmiş dönemden öneri",
                "Geçmiş yevmiyedeki banka hesabının para birimini seçin.",
                currencies, 0, False,
            )
            if not accepted:
                return
        elif bank_dates and min(bank_dates) > max(row["date"][:10] for row in rows):
            QMessageBox.information(self, "Dönem uyuşmuyor",
                                    "Yevmiye seçili ekstreden sonraki bir döneme ait.")
            return
        try:
            candidates, skipped, paired = learn_from_voucher(entries, bank_code, rows, history_currency)
        except ValueError as error:
            QMessageBox.information(self, "Geçmiş fişten öğren", str(error))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Geçmiş fişten öğren · {self.taxpayer.currentText()}")
        dialog.resize(1120, 620)
        layout = QVBoxLayout(dialog)
        summary_text = (f"{len(candidates)} geçmiş dönem önerisi" if history_currency
                        else f"{paired} hareket doğrulandı  ·  {len(candidates)} kural adayı")
        summary = QLabel(f"{summary_text}  ·  {len(skipped)} inceleme kaydı")
        summary.setObjectName("summary")
        layout.addWidget(summary)
        guidance_text = (
            "Geçmiş yevmiye güncel ekstreyle açıklama, işlem yönü ve para birimi üzerinden karşılaştırıldı. "
            "Kaydetmek istediğiniz adayları seçin, ardından Önerileri incele ekranını açın."
            if history_currency else
            "Ayırt edici firma ifadelerini ve hesap kodlarını kontrol edin. Kaydetmek istediğiniz adayları seçin."
        )
        if history_currency and not candidates:
            guidance_text = "Geçmiş yevmiyede güncel ekstreye uygulanabilecek bir kural adayı bulunamadı."
        guidance = QLabel(guidance_text)
        guidance.setWordWrap(True)
        layout.addWidget(guidance)
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)
        rules = QTableWidget()
        tabs.addTab(rules, "Kural adayları")
        existing = self.store.account_rules(taxpayer)
        index = {(rule["mode"], rule["pattern"], rule["currency"], rule["direction"]): rule["code"] for rule in existing}
        values = []
        selectable = set()
        for i, candidate in enumerate(candidates):
            pattern = normalized(candidate.label)
            prior = index.get((candidate.mode, pattern, candidate.currency, candidate.direction))
            status = "Yeni"
            if prior:
                status = "Zaten kayıtlı" if prior == candidate.code else f"Kayıtlı kod {prior} · elle inceleyin"
            else:
                selectable.add(i)
                if any(rule["mode"] == "contains" and rule["currency"] == candidate.currency
                       and rule["direction"] == candidate.direction and rule["code"] != candidate.code
                       and matches_pattern(pattern, rule["pattern"], "contains") for rule in existing):
                    status = "Daha geniş bir kuralla çakışabilir"
            values.append(("", candidate.label, "İçerir" if candidate.mode == "contains" else "Tam açıklama",
                           candidate.currency, "Giriş" if candidate.direction > 0 else "Çıkış",
                           candidate.code, candidate.count, status))
        fill(rules, ["Kaydet", "Açıklama kalıbı", "Eşleşme", "Birim", "Yön", "Karşı hesap", "Hareket", "Durum"], values)
        for row in selectable:
            item = rules.item(row, 0)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
        for col, width in enumerate((66, 320, 104, 67, 65, 102, 75, 250)):
            rules.setColumnWidth(col, width)
        reviews = QTableWidget()
        tabs.addTab(reviews, "İnceleme kayıtları")
        fill(reviews, ["Tarih", "Tutar", "Açıklama"], skipped)
        reviews.horizontalHeader().setStretchLastSection(True)
        if not candidates and skipped:
            tabs.setCurrentWidget(reviews)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Kapat")
        choose_all = buttons.addButton("Tümünü seç", QDialogButtonBox.ButtonRole.ActionRole)
        clear_all = buttons.addButton("Seçimi kaldır", QDialogButtonBox.ButtonRole.ActionRole)
        save = buttons.addButton("Seçili kuralları kaydet", QDialogButtonBox.ButtonRole.AcceptRole)
        save.setEnabled(False)

        def refresh_buttons():
            selected = sum(rules.item(row, 0).checkState() == Qt.CheckState.Checked for row in selectable)
            save.setEnabled(selected > 0)
            clear_all.setEnabled(selected > 0)
            choose_all.setEnabled(selected < len(selectable))

        def toggle_all(state):
            rules.blockSignals(True)
            for row in selectable:
                rules.item(row, 0).setCheckState(state)
            rules.blockSignals(False)
            refresh_buttons()

        rules.itemChanged.connect(refresh_buttons)
        choose_all.clicked.connect(lambda: toggle_all(Qt.CheckState.Checked))
        clear_all.clicked.connect(lambda: toggle_all(Qt.CheckState.Unchecked))
        refresh_buttons()
        buttons.rejected.connect(dialog.reject)
        save.clicked.connect(dialog.accept)
        layout.addWidget(buttons)
        if dialog.exec():
            saved = self.store.save_historical_rules(taxpayer, [candidates[i] for i in sorted(selectable)
                if rules.item(i, 0).checkState() == Qt.CheckState.Checked])
            self.statusBar().showMessage(f"{saved} kural kaydedildi. Yeni ekstrede Önerileri incele ile kullanabilirsiniz.", 6500)

    def export(self):
        rows = list(self.db.execute("SELECT * FROM movement WHERE source=? AND sheet=? ORDER BY line", self.keys()))
        if not rows or any(row["currency"] != "TRY" or not row["code"] for row in rows):
            QMessageBox.information(self, "Zirve XLS taslağı",
                                    "Seçili sayfa için doğrulanmış TRY ve her hareketin karşılık hesap kodu gerekiyor. Hesap kodunu Hareketler ekranında düzenleyin.")
            return
        warnings = self.db.execute("SELECT 1 FROM issue WHERE source=? AND sheet=? AND message NOT LIKE 'Bilgi:%'", self.keys()).fetchone()
        accounts = self.store.accounts(self.taxpayer.currentData())
        unknown = sorted({row["code"] for row in rows if accounts and row["code"] not in accounts})
        notices = []
        if unknown:
            codes = ", ".join(unknown[:8])
            notices.append(f"Hesap planında bulunmayan kodlar: {codes}" +
                           (f" ve {len(unknown) - 8} kod daha." if len(unknown) > 8 else "."))
        if warnings:
            notices.append("Hata kontrolünde inceleme gerektiren kayıtlar var.")
        if notices and QMessageBox.question(self, "XLS öncesi kontrol", "\n".join(notices + ["", "XLS taslağı oluşturulsun mu?"])) != QMessageBox.StandardButton.Yes:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Zirve XLS taslağını kaydet", "Zirve_Taslak.xls", "Excel 97–2003 (*.xls)")
        if path:
            try:
                write_xls(Path(path).with_suffix(".xls"), rows)
            except (OSError, ValueError) as error:
                QMessageBox.warning(self, "XLS kaydedilemedi", str(error))


def main():
    app = QApplication(sys.argv)
    configure_appearance(app)
    base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "EkstreAnlamlandirma"
    base.mkdir(parents=True, exist_ok=True)
    window = Window(Store(base / "ekstre.sqlite3"))
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
