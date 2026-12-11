"""Student Management view with CRUD, search, Excel/CSV import, and ID mapping."""

from __future__ import annotations

from tkinter import filedialog, messagebox
from typing import Any, Callable

import customtkinter as ctk

from config.settings import get_default_export_dir
from services.student_service import StudentService
from ui.components import BaseModal, DataTable


class StudentFormModal(BaseModal):
    """Modal dialog for adding or editing a student record."""

    def __init__(
        self,
        master: Any,
        student_service: StudentService,
        palette: dict[str, str],
        on_saved: Callable[[], None],
        student: dict[str, Any] | None = None,
        prefill_student_id: str = "",
    ) -> None:
        title = "Edit Student" if student else "Add Student"
        super().__init__(master, title=title, width=460, height=440, palette=palette)
        self.student_service = student_service
        self.on_saved = on_saved
        self.student = student
        p = self.palette

        card = ctk.CTkFrame(self, fg_color=p["bg_card"], corner_radius=12)
        card.pack(fill="both", expand=True, padx=16, pady=16)
        card.grid_columnconfigure(1, weight=1)

        specs = [
            ("Student ID*", student["student_id"] if student else prefill_student_id),
            ("Student Name*", student["student_name"] if student else ""),
            ("College", student.get("college", "") if student else ""),
            ("Department", student["department"] if student else ""),
            ("Year", student["year"] if student else ""),
            ("Section", student["section"] if student else ""),
        ]
        self.entries: dict[str, ctk.CTkEntry] = {}
        for idx, (label, val) in enumerate(specs):
            ctk.CTkLabel(
                card,
                text=label,
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
                text_color=p["text_secondary"],
            ).grid(row=idx, column=0, sticky="w", padx=16, pady=8)
            ent = ctk.CTkEntry(
                card,
                fg_color=p["bg_input"],
                border_color=p["border"],
                text_color=p["text_primary"],
            )
            ent.insert(0, val)
            ent.grid(row=idx, column=1, sticky="ew", padx=(4, 16), pady=8)
            self.entries[label] = ent

        self.err_label = ctk.CTkLabel(
            card, text="", text_color=p["status_error"], font=ctk.CTkFont(size=11)
        )
        self.err_label.grid(row=6, column=0, columnspan=2, sticky="w", padx=16, pady=4)

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=7, column=0, columnspan=2, sticky="e", padx=16, pady=(10, 14))
        ctk.CTkButton(
            btn_row,
            text="Cancel",
            width=90,
            fg_color=p["bg_input"],
            hover_color=p["bg_hover"],
            text_color=p["text_primary"],
            command=self.destroy,
        ).pack(side="left", padx=6)
        ctk.CTkButton(
            btn_row,
            text="Save Student",
            width=120,
            fg_color=p["accent_primary"],
            hover_color=p["accent_primary_hover"],
            text_color=p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._save,
        ).pack(side="left")

    def _save(self) -> None:
        try:
            sid = self.entries["Student ID*"].get()
            sname = self.entries["Student Name*"].get()
            college = self.entries["College"].get()
            dept = self.entries["Department"].get()
            year = self.entries["Year"].get()
            sec = self.entries["Section"].get()
            if self.student:
                self.student_service.update_student(
                    int(self.student["id"]), sid, sname, dept, year, sec, college=college
                )
            else:
                self.student_service.add_student(
                    sid, sname, dept, year, sec, college=college
                )
            self.on_saved()
            self.destroy()
        except Exception as exc:
            self.err_label.configure(text=str(exc))


class StudentsView(ctk.CTkFrame):
    """Student directory view for mapping biometric IDs to student profiles."""

    def __init__(
        self,
        master: Any,
        palette: dict[str, str],
        student_service: StudentService,
        on_status_change: Callable[[str, bool], None] | None = None,
    ) -> None:
        super().__init__(master, fg_color=palette["bg_primary"])
        self.p = palette
        self.student_service = student_service
        self.on_status_change = on_status_change

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._build_toolbar()
        self._build_table()
        self._build_unmapped_bar()

    def _build_toolbar(self) -> None:
        bar = ctk.CTkFrame(
            self,
            fg_color=self.p["bg_card"],
            corner_radius=12,
            border_width=1,
            border_color=self.p["border"],
        )
        bar.grid(row=0, column=0, sticky="ew", padx=20, pady=(16, 10))
        bar.grid_columnconfigure(0, weight=1)

        left = ctk.CTkFrame(bar, fg_color="transparent")
        left.grid(row=0, column=0, sticky="ew", padx=12, pady=10)
        left.grid_columnconfigure(0, weight=1)

        self.search_entry = ctk.CTkEntry(
            left,
            placeholder_text="Search by Student ID, Name, College, Department, or Section...",
            fg_color=self.p["bg_input"],
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
        )
        self.search_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.search_entry.bind("<Return>", lambda _e: self.refresh())

        ctk.CTkButton(
            left,
            text="Search",
            width=80,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
            command=self.refresh,
        ).grid(row=0, column=1, padx=4)

        right = ctk.CTkFrame(bar, fg_color="transparent")
        right.grid(row=0, column=1, padx=12, pady=10)

        ctk.CTkButton(
            right,
            text="+ Add Student",
            width=110,
            fg_color=self.p["accent_primary"],
            hover_color=self.p["accent_primary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._add_student,
        ).pack(side="left", padx=3)

        ctk.CTkButton(
            right,
            text="Edit",
            width=70,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
            command=self._edit_selected,
        ).pack(side="left", padx=3)

        ctk.CTkButton(
            right,
            text="Delete",
            width=70,
            fg_color=self.p["bg_input"],
            hover_color="#FEE2E2",
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["status_error"],
            command=self._delete_selected,
        ).pack(side="left", padx=3)

        ctk.CTkButton(
            right,
            text="Import Excel",
            width=100,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["accent_secondary"],
            command=self._import_excel,
        ).pack(side="left", padx=3)

        ctk.CTkButton(
            right,
            text="Import CSV",
            width=95,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["accent_secondary"],
            command=self._import_csv,
        ).pack(side="left", padx=3)

        ctk.CTkButton(
            right,
            text="Export List",
            width=95,
            fg_color=self.p["bg_input"],
            hover_color=self.p["bg_hover"],
            border_width=1,
            border_color=self.p["border"],
            text_color=self.p["text_primary"],
            command=self._export_csv,
        ).pack(side="left", padx=(3, 0))

    def _build_table(self) -> None:
        self.table = DataTable(
            self,
            columns=[
                ("student_id", "Student ID", 110),
                ("student_name", "Student Name", 205),
                ("college", "College", 165),
                ("department", "Department", 140),
                ("year", "Year", 75),
                ("section", "Section", 75),
                ("updated_at", "Last Updated", 145),
            ],
            palette=self.p,
            on_double_click=lambda _r: self._edit_selected(),
        )
        self.table.grid(row=1, column=0, sticky="nsew", padx=20, pady=(0, 10))

    def _build_unmapped_bar(self) -> None:
        bar = ctk.CTkFrame(
            self,
            fg_color=self.p["bg_card"],
            corner_radius=10,
            border_width=1,
            border_color=self.p["border"],
        )
        bar.grid(row=2, column=0, sticky="ew", padx=20, pady=(0, 16))
        bar.grid_columnconfigure(0, weight=1)

        self.unmapped_label = ctk.CTkLabel(
            bar,
            text="All synced biometric IDs are mapped.",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=self.p["text_secondary"],
            anchor="w",
        )
        self.unmapped_label.grid(row=0, column=0, sticky="ew", padx=14, pady=10)

        self.btn_map_next = ctk.CTkButton(
            bar,
            text="Map Next Unknown ID",
            width=165,
            fg_color=self.p["accent_secondary"],
            hover_color=self.p["accent_secondary_hover"],
            text_color=self.p["text_on_accent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._map_next_unknown,
        )
        self.btn_map_next.grid(row=0, column=1, padx=14, pady=8)

    def _notify(self, msg: str, is_error: bool = False) -> None:
        if self.on_status_change:
            self.on_status_change(msg, is_error)

    def _add_student(self) -> None:
        StudentFormModal(
            self,
            self.student_service,
            self.p,
            on_saved=lambda: (
                self._notify("Student added successfully.", False),
                self.refresh(),
            ),
        )

    def _edit_selected(self) -> None:
        row = self.table.get_selected_payload()
        if not row:
            self._notify("Select a student row to edit.", True)
            return
        StudentFormModal(
            self,
            self.student_service,
            self.p,
            on_saved=lambda: (
                self._notify(f"Updated student '{row['student_id']}'.", False),
                self.refresh(),
            ),
            student=row,
        )

    def _delete_selected(self) -> None:
        row = self.table.get_selected_payload()
        if not row:
            self._notify("Select a student row to delete.", True)
            return
        if not messagebox.askyesno(
            "Delete Student",
            f"Remove student '{row['student_name']}' (ID: {row['student_id']})?\n\n"
            "Attendance punches will remain in the database as 'Unknown Student'.",
            parent=self,
        ):
            return
        self.student_service.delete_student(int(row["id"]))
        self._notify(f"Deleted student '{row['student_id']}'.", False)
        self.refresh()

    def _import_excel(self) -> None:
        path = filedialog.askopenfilename(
            parent=self,
            title="Import Students from Excel",
            filetypes=[("Excel files", "*.xlsx *.xls"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            summary = self.student_service.import_excel(path)
            msg = (
                f"Excel Import: {summary['imported']} added, {summary['updated']} updated, "
                f"{summary['skipped']} skipped."
            )
            self._notify(msg, False)
            self.refresh()
        except Exception as exc:
            self._notify(f"Excel import failed: {exc}", True)

    def _import_csv(self) -> None:
        path = filedialog.askopenfilename(
            parent=self,
            title="Import Students from CSV",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            summary = self.student_service.import_csv(path)
            msg = (
                f"Imported {summary['imported']}, Updated {summary['updated']}, "
                f"Skipped {summary['skipped']}."
            )
            self._notify(msg, False)
            if summary["errors"]:
                messagebox.showwarning(
                    "CSV Import Notes",
                    msg + "\n\nFirst few skipped rows:\n" + "\n".join(summary["errors"][:8]),
                    parent=self,
                )
            self.refresh()
        except Exception as exc:
            self._notify(f"CSV import failed: {exc}", True)

    def _export_csv(self) -> None:
        default_dir = get_default_export_dir()
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Export Student List",
            initialdir=str(default_dir),
            initialfile="WhoPrint_Students.csv",
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")],
        )
        if not path:
            return
        try:
            dest = self.student_service.export_csv(path, self.search_entry.get().strip())
            self._notify(f"Exported student list to {dest}", False)
        except Exception as exc:
            self._notify(f"Export failed: {exc}", True)

    def _map_next_unknown(self) -> None:
        unmapped = self.student_service.get_unmapped_student_ids()
        if not unmapped:
            self._notify("No unmapped biometric IDs remaining.", False)
            return
        StudentFormModal(
            self,
            self.student_service,
            self.p,
            on_saved=lambda: (
                self._notify(f"Mapped biometric ID '{unmapped[0]}'.", False),
                self.refresh(),
            ),
            prefill_student_id=unmapped[0],
        )

    def refresh(self) -> None:
        students = self.student_service.list_students(self.search_entry.get().strip())
        self.table.set_rows(
            students,
            lambda s: (
                [
                    s["student_id"],
                    s["student_name"],
                    s.get("college", ""),
                    s["department"],
                    s["year"],
                    s["section"],
                    s["updated_at"],
                ],
                (),
            ),
        )
        unmapped = self.student_service.get_unmapped_student_ids()
        if unmapped:
            preview = ", ".join(unmapped[:6]) + ("..." if len(unmapped) > 6 else "")
            self.unmapped_label.configure(
                text=f"{len(unmapped)} unmapped ID(s) in attendance logs ({preview})",
                text_color=self.p["status_warning"],
            )
            self.btn_map_next.configure(state="normal")
        else:
            self.unmapped_label.configure(
                text=f"Total registered students: {len(students)}  |  No unmapped attendance IDs.",
                text_color=self.p["text_secondary"],
            )
            self.btn_map_next.configure(state="disabled")
