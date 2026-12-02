import sys
from datetime import datetime, time
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv
from psycopg import errors
from PySide6.QtCore import QDateTime, Qt, QTimer
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QInputDialog,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from database import Database
from reports import MONTHS, duration_text, export_excel, export_pdf, total_charge


THEME = """
QWidget { color: #203536; font-family: "Segoe UI"; font-size: 10pt; }
QMainWindow, QDialog { background: #F4F7F6; }
QWidget#mainContent { background: #F4F7F6; }
QLabel { background: transparent; }
QLabel#brand { color: #FFFFFF; font-size: 19pt; font-weight: 700; }
QLabel#subtitle { color: #D8E9E5; font-size: 9pt; }
QLabel#sectionTitle { color: #173B3F; font-size: 14pt; font-weight: 700; }
QLabel#metric { color: #173B3F; font-size: 20pt; font-weight: 700; }
QLabel#muted { color: #69807D; }
QFrame#header { background: #173B3F; border-radius: 12px; }
QFrame#card { background: #FFFFFF; border: 1px solid #E1E9E7; border-radius: 10px; }
QLineEdit, QTextEdit, QDateTimeEdit, QSpinBox, QComboBox {
  background: #FFFFFF; border: 1px solid #D4E0DD; border-radius: 6px; padding: 7px;
}
QComboBox QAbstractItemView { background: #FFFFFF; selection-background-color: #E5EFEC; }
QPushButton {
  background: #F1F2F4; color: #202124; border: 1px solid #E1E3E6;
  border-radius: 12px; padding: 9px 15px; font-weight: 600;
}
QPushButton:hover { background: #E7E9ED; border-color: #D5D8DE; }
QPushButton:pressed { background: #DDE1E6; }
QPushButton:focus { border-color: #8998B1; }
QPushButton:disabled { background: #F5F5F5; color: #A0A4AA; border-color: #EBEDF0; }
QPushButton#primary {
  background: #151719; color: #FFFFFF; border-color: #151719;
  border-radius: 12px; padding: 11px 18px;
}
QPushButton#primary:hover { background: #2B2E32; border-color: #2B2E32; }
QPushButton#primary:pressed { background: #08090A; border-color: #08090A; }
QPushButton#primary:disabled { background: #A0A4AA; border-color: #A0A4AA; }
QPushButton#danger { background: #F1F2F4; color: #202124; }
QPushButton#danger:hover { background: #E7E9ED; border-color: #D5D8DE; }
QTableWidget { background: #FFFFFF; border: 1px solid #E1E9E7; border-radius: 8px; gridline-color: #EDF1F0; }
QHeaderView::section { background: #EAF1EF; color: #385351; border: 0; padding: 9px; font-weight: 600; }
"""


def format_local(value):
    return value.astimezone().strftime("%d/%m/%Y %H:%M") if value else "Em andamento"


def activity_duration(activity, now=None):
    end = activity["ended_at"] or now or datetime.now().astimezone()
    return max(0, int((end - activity["started_at"]).total_seconds()))


def overlap_duration(activity, period_start, period_end):
    activity_start = activity["started_at"].astimezone()
    activity_end = (activity["ended_at"] or period_end).astimezone()
    start = max(activity_start, period_start)
    end = min(activity_end, period_end)
    return max(0, int((end - start).total_seconds()))


class ActivityDialog(QDialog):
    def __init__(self, activity, contractors, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Corrigir registro")
        self.setMinimumWidth(440)
        layout = QFormLayout(self)

        self.started_at = QDateTimeEdit()
        self.started_at.setCalendarPopup(True)
        self.started_at.setDisplayFormat("dd/MM/yyyy HH:mm")
        self.started_at.setDateTime(QDateTime.fromSecsSinceEpoch(int(activity["started_at"].timestamp())))
        self.ended_at = QDateTimeEdit()
        self.ended_at.setCalendarPopup(True)
        self.ended_at.setDisplayFormat("dd/MM/yyyy HH:mm")
        if activity["ended_at"]:
            self.ended_at.setDateTime(QDateTime.fromSecsSinceEpoch(int(activity["ended_at"].timestamp())))
        else:
            self.ended_at.setDateTime(QDateTime.currentDateTime())

        self.description = QLineEdit(activity["description"])
        self.contractor_name = QComboBox()
        self.contractor_name.setEditable(True)
        self.contractor_name.setInsertPolicy(QComboBox.NoInsert)
        self.contractor_name.addItems(contractors)
        self.contractor_name.setCurrentText(activity["contractor_name"])
        self.observations = QTextEdit(activity["observations"])
        self.observations.setFixedHeight(90)
        self.open_activity = QComboBox()
        self.open_activity.addItem("Finalizada", False)
        self.open_activity.addItem("Em andamento", True)
        self.open_activity.setCurrentIndex(1 if activity["ended_at"] is None else 0)
        self.open_activity.currentIndexChanged.connect(self._toggle_end_time)

        layout.addRow("Início", self.started_at)
        layout.addRow("Situação", self.open_activity)
        layout.addRow("Término", self.ended_at)
        layout.addRow("Descrição", self.description)
        layout.addRow("Contratante", self.contractor_name)
        layout.addRow("Observações", self.observations)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)
        self._toggle_end_time()

    def _toggle_end_time(self):
        self.ended_at.setEnabled(not self.open_activity.currentData())

    def values(self):
        start = self.started_at.dateTime().toPython().astimezone()
        end = None
        if not self.open_activity.currentData():
            end = self.ended_at.dateTime().toPython().astimezone()
        return (
            start,
            end,
            self.description.text(),
            self.observations.toPlainText(),
            self.contractor_name.currentText(),
        )


class AuditDialog(QDialog):
    def __init__(self, entries, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Histórico de alterações")
        self.resize(650, 400)
        layout = QVBoxLayout(self)
        text = QTextEdit()
        text.setReadOnly(True)
        if entries:
            sections = []
            for entry in entries:
                before = entry["before_data"]
                after = entry["after_data"]
                sections.append(
                    f"Alterado em {format_local(entry['changed_at'])} — {entry['changed_by']}\n"
                    f"Antes: início {before['started_at']}, término {before['ended_at']}, "
                    f"contratante: {before.get('contractor_name', '')}, "
                    f"descrição: {before['description']}\n"
                    f"Depois: início {after['started_at']}, término {after['ended_at']}, "
                    f"contratante: {after.get('contractor_name', '')}, "
                    f"descrição: {after['description']}\n"
                    f"Observações: {after['observations']}"
                )
            text.setPlainText("\n\n" + ("—" * 50 + "\n\n").join(sections))
        else:
            text.setPlainText("Nenhuma correção foi registrada para esta atividade.")
        layout.addWidget(text)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)


class ReportProfileDialog(QDialog):
    FIELDS = (
        ("provider_name", "Prestador / MEI"),
        ("provider_document", "CPF/CNPJ do prestador"),
        ("company_name", "Empresa contratante"),
        ("company_document", "CNPJ da contratante"),
        ("collaborator_name", "Nome do colaborador"),
    )

    def __init__(self, profile, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Dados para os relatórios")
        self.setMinimumWidth(440)
        layout = QFormLayout(self)
        layout.addRow(QLabel("Estas informações serão incluídas nos próximos relatórios."))
        self.inputs = {}
        for key, label in self.FIELDS:
            field = QLineEdit(profile.get(key, ""))
            field.setPlaceholderText(label)
            self.inputs[key] = field
            layout.addRow(label, field)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def values(self):
        return {key: field.text().strip() for key, field in self.inputs.items()}


class MainWindow(QMainWindow):
    def __init__(self, db):
        super().__init__()
        self.db = db
        self.activities = []
        self.hourly_rate = Decimal("0")
        self.setWindowTitle("Controle de Ponto | Olieplan")
        self.resize(1120, 780)
        self._build_ui()
        self.refresh()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._update_active_duration)
        self.timer.start(30_000)

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("mainContent")
        outer = QVBoxLayout(root)
        outer.setContentsMargins(26, 22, 26, 24)
        outer.setSpacing(16)

        header = QFrame()
        header.setObjectName("header")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(22, 18, 22, 18)
        identity = QVBoxLayout()
        brand = QLabel("Controle de Ponto")
        brand.setObjectName("brand")
        subtitle = QLabel("OLIEPLAN  |  Gestão de atividades e horas")
        subtitle.setObjectName("subtitle")
        identity.addWidget(brand)
        identity.addWidget(subtitle)
        header_layout.addLayout(identity)
        header_layout.addStretch()
        self.rate_label = QLabel("Selecione um contratante")
        self.rate_label.setStyleSheet("color: white; font-weight: 600;")
        header_layout.addWidget(self.rate_label)
        self.rate_button = QPushButton("Configurar tarifa")
        self.rate_button.clicked.connect(self.configure_rate)
        header_layout.addWidget(self.rate_button)
        profile_button = QPushButton("Dados do relatório")
        profile_button.clicked.connect(self.configure_report_profile)
        header_layout.addWidget(profile_button)
        outer.addWidget(header)

        metrics = QHBoxLayout()
        self.status_card, self.status_value = self._metric_card("Cronômetro do contratante")
        self.today_card, self.today_value = self._metric_card("Horas de hoje")
        self.month_card, self.month_value = self._metric_card("Total do mês")
        for card in (self.status_card, self.today_card, self.month_card):
            metrics.addWidget(card)
        outer.addLayout(metrics)

        form_card = QFrame()
        form_card.setObjectName("card")
        form_layout = QVBoxLayout(form_card)
        form_layout.setContentsMargins(18, 14, 18, 16)
        form_layout.addWidget(self._section_label("Nova atividade"))
        row = QHBoxLayout()
        self.description_input = QLineEdit()
        self.description_input.setPlaceholderText("Descrição do trabalho (ex.: atualização do site)")
        row.addWidget(self.description_input, 2)
        self.contractor_input = QComboBox()
        self.contractor_input.setEditable(True)
        self.contractor_input.setInsertPolicy(QComboBox.NoInsert)
        self.contractor_input.lineEdit().setPlaceholderText("Selecione ou digite o contratante")
        self.contractor_input.activated.connect(lambda *_: self.refresh())
        self.contractor_input.lineEdit().editingFinished.connect(self.refresh)
        row.addWidget(self.contractor_input, 2)
        self.start_button = QPushButton("▶  Iniciar atividade")
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self.start_activity)
        self.finish_button = QPushButton("■  Finalizar")
        self.finish_button.setObjectName("danger")
        self.finish_button.clicked.connect(self.finish_activity)
        row.addWidget(self.start_button)
        row.addWidget(self.finish_button)
        form_layout.addLayout(row)
        self.observations_input = QLineEdit()
        self.observations_input.setPlaceholderText("Observações, chamados ou pendências")
        form_layout.addWidget(self.observations_input)
        outer.addWidget(form_card)

        history_card = QFrame()
        history_card.setObjectName("card")
        history_layout = QVBoxLayout(history_card)
        history_layout.setContentsMargins(18, 14, 18, 16)
        title_row = QHBoxLayout()
        title_row.addWidget(self._section_label("Histórico de atividades"))
        title_row.addStretch()
        title_row.addWidget(QLabel("Mês"))
        self.month_picker = QComboBox()
        for month, name in enumerate(MONTHS, start=1):
            self.month_picker.addItem(name.capitalize(), month)
        current = datetime.now()
        self.month_picker.setCurrentIndex(current.month - 1)
        self.month_picker.currentIndexChanged.connect(self.refresh)
        title_row.addWidget(self.month_picker)
        title_row.addWidget(QLabel("Ano"))
        self.year_picker = QSpinBox()
        self.year_picker.setRange(2026, max(2036, current.year + 10))
        self.year_picker.setValue(max(2026, current.year))
        self.year_picker.setButtonSymbols(QSpinBox.UpDownArrows)
        self.year_picker.setMinimumWidth(100)
        self.year_picker.valueChanged.connect(self.refresh)
        title_row.addWidget(self.year_picker)
        title_row.addWidget(QLabel("Contratante"))
        self.contractor_filter = QComboBox()
        self.contractor_filter.addItem("Todos", None)
        self.contractor_filter.setMinimumWidth(180)
        self.contractor_filter.setToolTip(
            "Este contratante será usado para filtrar o histórico e as exportações."
        )
        self.contractor_filter.currentIndexChanged.connect(self.refresh)
        title_row.addWidget(self.contractor_filter)
        history_layout.addLayout(title_row)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Início", "Término", "Duração", "Contratante", "Descrição", "Observações"]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 145)
        self.table.setColumnWidth(1, 145)
        self.table.setColumnWidth(2, 95)
        self.table.setColumnWidth(3, 165)
        self.table.setColumnWidth(4, 220)
        self.table.setAlternatingRowColors(True)
        history_layout.addWidget(self.table, 1)

        actions = QHBoxLayout()
        actions.addStretch()
        edit_button = QPushButton("Corrigir registro")
        edit_button.clicked.connect(self.edit_activity)
        audit_button = QPushButton("Ver alterações")
        audit_button.clicked.connect(self.show_audit)
        actions.addWidget(edit_button)
        actions.addWidget(audit_button)
        history_layout.addLayout(actions)
        outer.addWidget(history_card, 1)

        report_card = QFrame()
        report_card.setObjectName("card")
        report_layout = QHBoxLayout(report_card)
        report_layout.setContentsMargins(18, 12, 18, 12)
        report_info = QLabel("Exportação somente do contratante selecionado")
        report_info.setObjectName("muted")
        report_layout.addWidget(report_info)
        report_layout.addStretch()
        excel_button = QPushButton("Excel | Memória de cálculo")
        excel_button.clicked.connect(lambda: self.export_report("excel"))
        pdf_button = QPushButton("PDF | Relatório para aprovação")
        pdf_button.clicked.connect(lambda: self.export_report("pdf"))
        report_layout.addWidget(excel_button)
        report_layout.addWidget(pdf_button)
        outer.addWidget(report_card)

        self.setCentralWidget(root)
        self.setStyleSheet(THEME)

    def _metric_card(self, title):
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 12, 18, 12)
        label = QLabel(title)
        label.setObjectName("muted")
        value = QLabel("—")
        value.setObjectName("metric")
        layout.addWidget(label)
        layout.addWidget(value)
        return card, value

    @staticmethod
    def _section_label(text):
        label = QLabel(text)
        label.setObjectName("sectionTitle")
        return label

    def refresh(self):
        selected = (
            (self.year_picker.value(), self.month_picker.currentData())
            if hasattr(self, "year_picker")
            else None
        )
        selected_contractor = (
            self.contractor_filter.currentData()
            if hasattr(self, "contractor_filter")
            else None
        )
        self.activities = self.db.list_activities()
        if hasattr(self, "contractor_filter"):
            self._refresh_contractor_options(selected_contractor)
        if not self.contractor_input.currentText().strip():
            active_contractor = next(
                (
                    item["contractor_name"]
                    for item in self.activities
                    if item["ended_at"] is None
                ),
                "",
            )
            if active_contractor:
                self.contractor_input.setCurrentText(active_contractor)
        visible = self.activities
        if selected:
            year, month = selected
            visible = [
                item for item in visible
                if (item["started_at"].astimezone().year, item["started_at"].astimezone().month)
                == (year, month)
            ]
        if selected_contractor:
            visible = [
                item for item in visible
                if item["contractor_name"] == selected_contractor
            ]

        self.table.setRowCount(len(visible))
        for row, activity in enumerate(visible):
            self.table.setItem(row, 0, QTableWidgetItem(format_local(activity["started_at"])))
            self.table.setItem(row, 1, QTableWidgetItem(format_local(activity["ended_at"])))
            self.table.setItem(row, 2, QTableWidgetItem(duration_text(activity_duration(activity))))
            self.table.setItem(row, 3, QTableWidgetItem(activity["contractor_name"]))
            self.table.setItem(row, 4, QTableWidgetItem(activity["description"]))
            self.table.setItem(row, 5, QTableWidgetItem(activity["observations"]))
            self.table.item(row, 0).setData(Qt.UserRole, activity["id"])
            if activity["ended_at"] is None:
                for column in range(6):
                    self.table.item(row, column).setBackground(QColor("#E2F3EE"))

        selected_activity_contractor = self.contractor_input.currentText().strip()
        active = next(
            (
                item
                for item in self.activities
                if item["ended_at"] is None
                and item["contractor_name"].strip().casefold()
                == selected_activity_contractor.casefold()
            ),
            None,
        )
        self.status_value.setText(
            f"Ativo · {duration_text(activity_duration(active))}"
            if active
            else ("Parado" if selected_activity_contractor else "Selecione contratante")
        )
        self.start_button.setEnabled(bool(selected_activity_contractor) and active is None)
        self.finish_button.setEnabled(active is not None)
        now = datetime.now().astimezone()
        if selected_activity_contractor:
            self.hourly_rate = self.db.get_contractor_rate(selected_activity_contractor)
            self.rate_label.setText(
                f"Tarifa: R$ {self.hourly_rate:.2f}".replace(".", ",") + "/h"
            )
            self.rate_label.setToolTip(f"Tarifa de {selected_activity_contractor}")
            self.rate_button.setEnabled(True)
            day_start = datetime.combine(now.date(), time.min).astimezone()
            today_seconds = sum(
                overlap_duration(item, day_start, now)
                for item in self.activities
                if item["contractor_name"].strip().casefold()
                == selected_activity_contractor.casefold()
            )
            self.today_value.setText(duration_text(today_seconds))
            month_rows = self.db.monthly_activities(
                now.year, now.month, selected_activity_contractor
            )
            month_value = total_charge(month_rows, self.hourly_rate)
            self.month_value.setText(f"R$ {month_value:.2f}".replace(".", ","))
        else:
            self.hourly_rate = Decimal("0")
            self.rate_label.setText("Selecione um contratante")
            self.rate_label.setToolTip("")
            self.rate_button.setEnabled(False)
            self.today_value.setText("—")
            self.month_value.setText("—")

    def _refresh_contractor_options(self, selected_contractor):
        contractors = self.db.list_contractors()

        self.contractor_filter.blockSignals(True)
        self.contractor_filter.clear()
        self.contractor_filter.addItem("Todos", None)
        for contractor in contractors:
            self.contractor_filter.addItem(contractor, contractor)
        filter_index = self.contractor_filter.findData(selected_contractor)
        self.contractor_filter.setCurrentIndex(max(0, filter_index))
        self.contractor_filter.blockSignals(False)

        current_text = self.contractor_input.currentText()
        self.contractor_input.blockSignals(True)
        self.contractor_input.clear()
        self.contractor_input.addItems(contractors)
        self.contractor_input.setCurrentText(current_text)
        self.contractor_input.blockSignals(False)

    def _selected_activity(self):
        row = self.table.currentRow()
        if row < 0:
            QMessageBox.information(self, "Selecione uma atividade", "Selecione um registro no histórico.")
            return None
        activity_id = self.table.item(row, 0).data(Qt.UserRole)
        return self.db.get_activity(activity_id)

    def start_activity(self):
        if not self.description_input.text().strip():
            QMessageBox.information(self, "Informe a atividade", "Preencha a descrição antes de iniciar.")
            self.description_input.setFocus()
            return
        contractor_name = self.contractor_input.currentText().strip()
        if not contractor_name:
            QMessageBox.information(
                self, "Informe o contratante", "Selecione ou digite o nome do contratante."
            )
            self.contractor_input.setFocus()
            return
        try:
            activity = self.db.start_activity(
                self.description_input.text(),
                self.observations_input.text(),
                contractor_name,
            )
        except errors.UniqueViolation:
            self._show_error(
                "Já existe uma atividade em andamento para este contratante. "
                "Finalize-a antes de iniciar outra."
            )
            return
        except Exception as exc:
            self._show_error(f"Não foi possível iniciar a atividade:\n{exc}")
            return
        self.description_input.clear()
        self.observations_input.clear()
        if activity:
            contractor_name = activity["contractor_name"]
            self.contractor_input.setCurrentText(contractor_name)
        contractor_index = self.contractor_filter.findData(contractor_name)
        if contractor_index < 0:
            self.contractor_filter.addItem(contractor_name, contractor_name)
            contractor_index = self.contractor_filter.count() - 1
        self.contractor_filter.setCurrentIndex(contractor_index)
        self.refresh()

    def finish_activity(self):
        contractor_name = self.contractor_input.currentText().strip()
        if not contractor_name:
            QMessageBox.information(
                self, "Selecione um contratante", "Escolha o contratante do cronômetro que deseja finalizar."
            )
            return
        try:
            activity = self.db.finish_activity(contractor_name)
        except Exception as exc:
            self._show_error(f"Não foi possível finalizar a atividade:\n{exc}")
            return
        if activity is None:
            QMessageBox.information(self, "Sem atividade ativa", "Não há atividade em andamento.")
        self.refresh()

    def edit_activity(self):
        activity = self._selected_activity()
        if activity is None:
            return
        try:
            contractors = self.db.list_contractors()
        except Exception as exc:
            self._show_error(f"Não foi possível carregar a lista de contratantes:\n{exc}")
            return
        dialog = ActivityDialog(activity, contractors, self)
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            self.db.update_activity(activity["id"], *dialog.values())
        except (ValueError, errors.UniqueViolation) as exc:
            self._show_error(str(exc))
            return
        except Exception as exc:
            self._show_error(f"Não foi possível corrigir o registro:\n{exc}")
            return
        self.refresh()

    def show_audit(self):
        activity = self._selected_activity()
        if activity is None:
            return
        AuditDialog(self.db.get_activity_audit(activity["id"]), self).exec()

    def configure_rate(self):
        contractor_name = self.contractor_input.currentText().strip()
        if not contractor_name:
            QMessageBox.information(
                self, "Selecione um contratante", "Escolha o contratante antes de configurar a tarifa."
            )
            return
        try:
            current_rate = self.db.get_contractor_rate(contractor_name)
        except Exception as exc:
            self._show_error(f"Não foi possível carregar a tarifa do contratante:\n{exc}")
            return
        value, accepted = QInputDialog.getDouble(
            self,
            "Tarifa por contratante",
            f"Valor por hora para {contractor_name} (R$):",
            float(current_rate),
            0.0,
            1_000_000.0,
            2,
        )
        if not accepted:
            return
        try:
            self.db.set_contractor_rate(contractor_name, Decimal(str(value)))
            self.refresh()
        except Exception as exc:
            self._show_error(f"Não foi possível salvar a tarifa:\n{exc}")

    def configure_report_profile(self):
        try:
            profile = self.db.get_report_profile()
        except Exception as exc:
            self._show_error(f"Não foi possível carregar os dados do relatório:\n{exc}")
            return
        dialog = ReportProfileDialog(profile, self)
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            self.db.set_report_profile(dialog.values())
        except Exception as exc:
            self._show_error(f"Não foi possível salvar os dados do relatório:\n{exc}")

    def export_report(self, format_name):
        year = self.year_picker.value()
        month = self.month_picker.currentData()
        contractor_name = self.contractor_filter.currentData()
        if contractor_name is None:
            QMessageBox.information(
                self,
                "Selecione um contratante",
                "Escolha um contratante para exportar somente as atividades dele.",
            )
            return
        suffix = ".xlsx" if format_name == "excel" else ".pdf"
        if format_name == "excel":
            suggested = f"memoria_calculo_horas_{year}_{month:02d}{suffix}"
            dialog_title = "Salvar memória de cálculo"
            file_filter = "Excel | Memória de cálculo (*.xlsx)"
        else:
            suggested = f"relatorio_horas_trabalhadas_{year}_{month:02d}{suffix}"
            dialog_title = "Salvar relatório de horas"
            file_filter = "PDF | Relatório de horas trabalhadas (*.pdf)"
        path, _ = QFileDialog.getSaveFileName(
            self, dialog_title, str(Path.home() / suggested), file_filter,
        )
        if not path:
            return
        if Path(path).suffix.lower() != suffix:
            path = str(Path(path).with_suffix(suffix))
        try:
            activities = self.db.monthly_activities(year, month, contractor_name)
            profile = self.db.get_report_profile()
            hourly_rate = self.db.get_contractor_rate(contractor_name)
            configured_company = profile.get("company_name", "").strip()
            profile["company_name"] = contractor_name
            if configured_company.casefold() != contractor_name.casefold():
                profile["company_document"] = ""
            exported_at = datetime.now().astimezone()
            if format_name == "excel":
                export_excel(
                    path, year, month, activities, hourly_rate, profile, exported_at
                )
            else:
                export_pdf(
                    path, year, month, activities, hourly_rate, profile, exported_at
                )
        except Exception as exc:
            self._show_error(f"Não foi possível exportar o relatório:\n{exc}")
            return
        success_title = (
            "Memória de cálculo exportada"
            if format_name == "excel"
            else "Relatório de horas exportado"
        )
        QMessageBox.information(self, success_title, f"Arquivo salvo em:\n{path}")

    def _update_active_duration(self):
        self.refresh()

    def _show_error(self, message):
        QMessageBox.critical(self, "Olieplan | Registro de horas", message)


def main():
    app_directory = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
    load_dotenv(app_directory / ".env")
    application = QApplication(sys.argv)
    application.setFont(QFont("Segoe UI", 10))
    try:
        db = Database()
        db.initialize()
    except Exception as exc:
        QMessageBox.critical(
            None,
            "Não foi possível conectar ao PostgreSQL",
            f"{exc}\n\nConfira o arquivo .env e se o PostgreSQL está acessível.",
        )
        return 1
    window = MainWindow(db)
    window.show()
    return application.exec()


if __name__ == "__main__":
    sys.exit(main())
