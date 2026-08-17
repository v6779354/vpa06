#!/usr/bin/env python3
"""Генерация одиночных PDF-чеков из CSV/JSON-данных и HTML-шаблонов."""

from __future__ import annotations

import csv
import io
import json
import os
import platform
import re
import subprocess
import sys
from html import escape
from pathlib import Path


# Папки можно поменять при необходимости.
BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "output"
FONTS_DIR = BASE_DIR / "fonts"

PLACEHOLDER_RE = re.compile(r"\{\{\s*(.*?)\s*\}\}")
UNSAFE_FILENAME_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
KEY_FIELDS = (
    "receipt_number",
    "номер",
    "id",
    "product",
    "name",
    "title",
)
JSON_LIST_KEYS = ("records", "rows", "items", "data", "table")


def configure_console() -> None:
    """Включить UTF-8 в консоли Windows, чтобы кириллица отображалась корректно."""
    if platform.system() != "Windows":
        return
    for stream in (sys.stdout, sys.stderr, sys.stdin):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8")
        except Exception:
            pass


def scan_files(directory: Path, *extensions: str) -> list[Path]:
    """Рекурсивно найти файлы с заданными расширениями."""
    if not directory.is_dir():
        return []
    allowed = {ext.lower() for ext in extensions}
    found = [
        path
        for path in directory.rglob("*")
        if path.is_file() and path.suffix.lower() in allowed
    ]
    return sorted(found, key=lambda path: path.as_posix().lower())


def print_intro() -> None:
    print("=" * 60)
    print("  Генератор PDF-чеков")
    print("=" * 60)
    print()
    print("Загрузите свои данные:")
    print("  1) HTML-шаблон с плейсхолдерами {{имя_поля}}")
    print("  2) таблицу с данными: CSV или JSON")
    print()
    print("Готовые PDF будут сохранены в папку:")
    print(f"  {OUTPUT_DIR}")
    print()


def ask_input(prompt: str) -> str | None:
    try:
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return None


def pick_file_dialog(title: str, filetypes: list[tuple[str, str]]) -> Path | None:
    """Открыть системное окно выбора файла. Если tkinter недоступен — None."""
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError:
        return None

    root = tk.Tk()
    root.withdraw()
    try:
        root.wm_attributes("-topmost", True)
    except tk.TclError:
        pass
    chosen = filedialog.askopenfilename(title=title, filetypes=filetypes)
    root.destroy()
    if not chosen:
        return None
    return Path(chosen).expanduser().resolve()


def ask_file_path(expected_suffixes: tuple[str, ...]) -> Path | None:
    suffixes = ", ".join(expected_suffixes)
    while True:
        raw = ask_input(f"Введите путь к файлу ({suffixes}), пустая строка — отмена: ")
        if raw is None:
            return None
        raw = raw.strip().strip('"').strip("'")
        if not raw:
            return None
        path = Path(raw).expanduser()
        if not path.is_file():
            print("Файл не найден. Проверьте путь и попробуйте снова.")
            continue
        if path.suffix.lower() not in expected_suffixes:
            print(f"Нужен файл с расширением: {suffixes}")
            continue
        return path.resolve()


def load_own_file(
    title: str,
    filetypes: list[tuple[str, str]],
    expected_suffixes: tuple[str, ...],
) -> Path | None:
    print()
    print(title)
    print("  1. Открыть окно выбора файла")
    print("  2. Ввести путь к файлу вручную")
    while True:
        raw = ask_input("Введите номер: ")
        if raw is None:
            return None
        if raw == "1":
            chosen = pick_file_dialog(title, filetypes)
            if chosen is None:
                print("Окно выбора недоступно или файл не выбран. Можно ввести путь вручную.")
                continue
            if chosen.suffix.lower() not in expected_suffixes:
                print(f"Нужен файл с расширением: {', '.join(expected_suffixes)}")
                continue
            return chosen
        if raw == "2":
            return ask_file_path(expected_suffixes)
        print("Введите 1 или 2.")


def format_file_label(path: Path, relative_to: Path) -> str:
    try:
        relative = path.relative_to(relative_to).as_posix()
        return f"{path.name}  ({relative})"
    except ValueError:
        return f"{path.name}  ({path})"


def choose_file(
    title: str,
    files: list[Path],
    relative_to: Path,
    own_file_title: str,
    filetypes: list[tuple[str, str]],
    expected_suffixes: tuple[str, ...],
) -> Path | None:
    """Выбрать файл из найденных или загрузить свой."""
    print()
    print(title)
    if files:
        for index, path in enumerate(files, start=1):
            print(f"  {index}. {format_file_label(path, relative_to)}")
        print(f"  0. Загрузить свой файл")
    else:
        print("  В папке ничего не найдено — загрузите свой файл.")
        return load_own_file(own_file_title, filetypes, expected_suffixes)

    while True:
        raw = ask_input("Введите номер: ")
        if raw is None:
            return None
        if raw == "0":
            return load_own_file(own_file_title, filetypes, expected_suffixes)
        try:
            number = int(raw)
        except ValueError:
            print("Некорректный номер. Введите целое число из списка или 0.")
            continue
        if 1 <= number <= len(files):
            return files[number - 1]
        print(f"Номер должен быть от 0 до {len(files)}.")


def read_text_file(path: Path) -> str:
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError as exc:
            last_error = exc
    raise ValueError(f"Не удалось прочитать файл {path.name}: {last_error}")


def read_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    text = read_text_file(path)
    if not text.strip():
        raise ValueError(f"CSV-файл пуст: {path.name}")

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError(f"В CSV нет заголовков: {path.name}")

    headers = [(name or "").strip() for name in reader.fieldnames]
    if not any(headers):
        raise ValueError(f"В CSV нет заголовков: {path.name}")

    rows: list[dict[str, str]] = []
    original_headers = list(reader.fieldnames)
    for line_no, raw_row in enumerate(reader, start=2):
        row: dict[str, str] = {}
        for original, header in zip(original_headers, headers):
            if not header:
                continue
            value = raw_row.get(original)
            row[header] = "" if value is None else str(value).strip()
        if any(row.values()):
            rows.append(row)
        else:
            print(f"Предупреждение: пустая строка CSV пропущена (строка {line_no}).")

    if not rows:
        raise ValueError(f"В CSV нет записей с данными: {path.name}")
    return headers, rows


def _stringify_cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value).strip()


def _normalize_json_row(item: object) -> dict[str, str] | None:
    if not isinstance(item, dict):
        return None
    row: dict[str, str] = {}
    for key, value in item.items():
        name = str(key).strip()
        if name:
            row[name] = _stringify_cell(value)
    return row if any(row.values()) else None


def _extract_json_records(payload: object) -> list[object]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in JSON_LIST_KEYS:
            nested = payload.get(key)
            if isinstance(nested, list):
                return nested
        if payload and all(not isinstance(value, (list, dict)) for value in payload.values()):
            return [payload]
    raise ValueError(
        "JSON должен быть списком объектов или объектом с ключом "
        "records / rows / items / data."
    )


def read_json_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    text = read_text_file(path)
    if not text.strip():
        raise ValueError(f"JSON-файл пуст: {path.name}")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Некорректный JSON ({path.name}): {exc}") from exc

    records = _extract_json_records(payload)
    rows: list[dict[str, str]] = []
    headers: list[str] = []
    seen: set[str] = set()
    for index, item in enumerate(records, start=1):
        row = _normalize_json_row(item)
        if row is None:
            print(f"Предупреждение: запись JSON #{index} пропущена (ожидался объект).")
            continue
        rows.append(row)
        for key in row:
            if key not in seen:
                seen.add(key)
                headers.append(key)

    if not rows:
        raise ValueError(f"В JSON нет записей с данными: {path.name}")
    return headers, rows


def read_data_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return read_csv_rows(path)
    if suffix == ".json":
        return read_json_rows(path)
    raise ValueError(f"Поддерживаются только CSV и JSON, получен файл: {path.name}")


def collect_placeholders(html: str) -> set[str]:
    return {name.strip() for name in PLACEHOLDER_RE.findall(html) if name.strip()}


def warn_field_mismatch(template_fields: set[str], data_fields: set[str]) -> None:
    extra_in_data = sorted(data_fields - template_fields)
    missing_in_data = sorted(template_fields - data_fields)
    if extra_in_data:
        print(
            "Предупреждение: в данных есть поля, которых нет в шаблоне: "
            + ", ".join(extra_in_data)
        )
    if missing_in_data:
        print(
            "Предупреждение: в шаблоне есть плейсхолдеры без данных "
            "(будут оставлены пустыми): " + ", ".join(missing_in_data)
        )


def fill_template(html: str, row: dict[str, str]) -> str:
    """Подставить значения в плейсхолдеры {{поле}}."""
    filled = html
    for field, value in row.items():
        safe_value = escape(value, quote=True)
        filled = filled.replace("{{" + field + "}}", safe_value)
        filled = filled.replace("{{ " + field + " }}", safe_value)
    return PLACEHOLDER_RE.sub("", filled)


def safe_filename_part(text: str) -> str:
    cleaned = UNSAFE_FILENAME_RE.sub("_", text).strip(" .")
    cleaned = re.sub(r"\s+", "_", cleaned)
    return cleaned[:60] or "row"


def build_output_name(template_path: Path, row: dict[str, str], row_number: int) -> str:
    template_name = safe_filename_part(template_path.stem)
    key_value = ""
    for field in KEY_FIELDS:
        if row.get(field):
            key_value = safe_filename_part(row[field])
            break
    if key_value:
        return f"{template_name}_{key_value}_{row_number:03d}.pdf"
    return f"{template_name}_{row_number:03d}.pdf"


def build_pdf_css() -> str:
    """CSS со встроенными шрифтами, переносами строк и рамками таблицы."""
    regular = FONTS_DIR / "Roboto-Regular.ttf"
    bold = FONTS_DIR / "Roboto-Bold.ttf"
    rules: list[str] = []

    if regular.is_file():
        rules.append(
            f"""
            @font-face {{
                font-family: "Roboto";
                src: url("{regular.as_uri()}") format("truetype");
                font-weight: 400;
                font-style: normal;
            }}
            """
        )
    if bold.is_file():
        rules.append(
            f"""
            @font-face {{
                font-family: "Roboto";
                src: url("{bold.as_uri()}") format("truetype");
                font-weight: 700;
                font-style: normal;
            }}
            """
        )
    if not regular.is_file() and not bold.is_file():
        print(
            f"Предупреждение: шрифты Roboto не найдены в {FONTS_DIR}. "
            "Кириллица может отобразиться некорректно."
        )

    rules.append(
        """
        html, body {
            font-family: "Roboto", "Liberation Sans", sans-serif;
        }
        table {
            border-collapse: collapse;
            width: 100%;
            table-layout: fixed;
        }
        th, td {
            border: 1px solid #444;
            padding: 8px 10px;
            text-align: center;
            vertical-align: middle;
            word-wrap: break-word;
            overflow-wrap: anywhere;
            white-space: normal;
        }
        """
    )
    return "\n".join(rules)


NATIVE_LIB_HINT = """
WeasyPrint не нашёл системные библиотеки Pango/GTK (libgobject).
Windows: winget install tschoonj.GTKForWindows
  либо MSYS2 + pacman -S mingw-w64-x86_64-pango
  и переменная WEASYPRINT_DLL_DIRECTORIES=C:\\msys64\\mingw64\\bin
macOS: brew install pango
Подробнее: https://doc.courtbouillon.org/weasyprint/stable/first_steps.html
""".strip()


def configure_native_libraries() -> None:
    """Подсказать WeasyPrint, где искать GTK/Pango на Windows."""
    if platform.system() != "Windows":
        return

    candidates = [
        BASE_DIR / "gtk" / "bin",
        Path(r"C:\msys64\mingw64\bin"),
        Path(r"C:\Program Files\GTK3-Runtime Win64\bin"),
        Path(r"C:\Users\Public\GTK3-Runtime\bin"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "GTK3-Runtime Win64" / "bin",
    ]
    found: list[str] = []
    for folder in candidates:
        if folder.is_dir():
            found.append(str(folder))
            os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")
            add_dll_directory = getattr(os, "add_dll_directory", None)
            if add_dll_directory is not None:
                try:
                    add_dll_directory(str(folder))
                except OSError:
                    pass

    if found:
        current = os.environ.get("WEASYPRINT_DLL_DIRECTORIES", "")
        merged = os.pathsep.join([*found, *[part for part in current.split(os.pathsep) if part]])
        os.environ["WEASYPRINT_DLL_DIRECTORIES"] = merged


def is_missing_native_library(exc: BaseException) -> bool:
    text = str(exc).lower()
    markers = ("libgobject", "libpango", "cannot load library", "pango")
    return any(marker in text for marker in markers)


def generate_pdf(html: str, output_path: Path) -> None:
    configure_native_libraries()
    try:
        from weasyprint import CSS, HTML
        from weasyprint.text.fonts import FontConfiguration
    except ImportError:
        raise RuntimeError(
            "Не установлен пакет weasyprint. Установите его командой:\n"
            "  pip install weasyprint"
        ) from None

    output_path.parent.mkdir(parents=True, exist_ok=True)
    font_config = FontConfiguration()
    stylesheet = CSS(string=build_pdf_css(), font_config=font_config)
    HTML(string=html, base_url=str(BASE_DIR)).write_pdf(
        target=str(output_path),
        stylesheets=[stylesheet],
        font_config=font_config,
    )


def open_file(path: Path) -> None:
    """Открыть файл в системной программе просмотра."""
    system = platform.system()
    try:
        if system == "Windows":
            os.startfile(path)  # type: ignore[attr-defined]
        elif system == "Darwin":
            subprocess.run(["open", str(path)], check=False)
        else:
            subprocess.run(["xdg-open", str(path)], check=False)
    except OSError as exc:
        print(f"Не удалось открыть файл {path}: {exc}")


def generate_receipts(template_path: Path, data_path: Path) -> list[Path]:
    try:
        template_html = read_text_file(template_path)
    except (OSError, ValueError) as exc:
        print(f"Ошибка чтения шаблона: {exc}")
        return []

    try:
        headers, rows = read_data_rows(data_path)
    except csv.Error as exc:
        print(f"Ошибка разбора CSV: {exc}")
        return []
    except (OSError, ValueError) as exc:
        print(f"Ошибка чтения данных: {exc}")
        return []

    warn_field_mismatch(collect_placeholders(template_html), set(headers))
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Сохраняю PDF в: {OUTPUT_DIR}")
    print()

    created: list[Path] = []
    for index, row in enumerate(rows, start=1):
        filled_html = fill_template(template_html, row)
        output_path = OUTPUT_DIR / build_output_name(template_path, row, index)
        try:
            generate_pdf(filled_html, output_path)
        except RuntimeError as exc:
            print(exc)
            return created
        except Exception as exc:
            if is_missing_native_library(exc):
                print(f"Не удалось создать PDF: {exc}")
                print(NATIVE_LIB_HINT)
                return created
            print(f"Не удалось создать PDF для строки {index}: {exc}")
            continue
        created.append(output_path)
        print(f"Создан файл: {output_path.name}")

    return created


class _GuiLog:
    """Пишет сообщения и в консоль, и в текстовое поле окна."""

    def __init__(self, widget: object, original) -> None:
        self.widget = widget
        self.original = original

    def write(self, text: str) -> None:
        if self.original is not None:
            self.original.write(text)
        if not text:
            return
        widget = self.widget
        widget.configure(state="normal")
        widget.insert("end", text)
        widget.see("end")
        widget.configure(state="disabled")
        widget.update_idletasks()

    def flush(self) -> None:
        if self.original is not None:
            self.original.flush()


def run_gui() -> int:
    """Окно для выбора HTML-шаблона и таблицы CSV/JSON."""
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except ImportError:
        print("Графический интерфейс недоступен (нет tkinter). Запуск в режиме консоли.")
        return run_cli()

    configure_native_libraries()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    root = tk.Tk()
    root.title("Генератор PDF-чеков")
    root.geometry("760x520")
    root.minsize(640, 440)

    template_var = tk.StringVar()
    data_var = tk.StringVar()
    templates = scan_files(TEMPLATES_DIR, ".html", ".htm")
    datasets = scan_files(DATA_DIR, ".csv", ".json")
    if templates:
        template_var.set(str(templates[0]))
    if datasets:
        data_var.set(str(datasets[0]))

    def browse_template() -> None:
        chosen = filedialog.askopenfilename(
            parent=root,
            title="Выберите HTML-шаблон",
            initialdir=str(TEMPLATES_DIR if TEMPLATES_DIR.is_dir() else BASE_DIR),
            filetypes=[
                ("HTML-шаблон", "*.html"),
                ("HTML", "*.htm"),
                ("Все файлы", "*.*"),
            ],
        )
        if chosen:
            template_var.set(chosen)

    def browse_data() -> None:
        chosen = filedialog.askopenfilename(
            parent=root,
            title="Выберите таблицу CSV или JSON",
            initialdir=str(DATA_DIR if DATA_DIR.is_dir() else BASE_DIR),
            filetypes=[
                ("CSV", "*.csv"),
                ("JSON", "*.json"),
                ("Все файлы", "*.*"),
            ],
        )
        if chosen:
            data_var.set(chosen)

    def append_log(text: str) -> None:
        log_box.configure(state="normal")
        log_box.insert("end", text)
        log_box.see("end")
        log_box.configure(state="disabled")
        root.update_idletasks()

    def generate() -> None:
        template_path = Path(template_var.get().strip().strip('"'))
        data_path = Path(data_var.get().strip().strip('"'))
        if not template_path.is_file():
            messagebox.showerror("Ошибка", "Укажите существующий HTML-шаблон.", parent=root)
            return
        if template_path.suffix.lower() not in {".html", ".htm"}:
            messagebox.showerror("Ошибка", "Шаблон должен быть файлом .html", parent=root)
            return
        if not data_path.is_file():
            messagebox.showerror("Ошибка", "Укажите существующий файл CSV или JSON.", parent=root)
            return
        if data_path.suffix.lower() not in {".csv", ".json"}:
            messagebox.showerror("Ошибка", "Таблица должна быть файлом .csv или .json", parent=root)
            return

        generate_btn.configure(state="disabled")
        browse_html_btn.configure(state="disabled")
        browse_data_btn.configure(state="disabled")
        root.config(cursor="watch")
        append_log(f"Шаблон: {template_path}\n")
        append_log(f"Данные: {data_path}\n")
        append_log(f"Результат: {OUTPUT_DIR}\n\n")
        root.update()

        original_stdout = sys.stdout
        sys.stdout = _GuiLog(log_box, original_stdout)
        try:
            created = generate_receipts(template_path, data_path)
        finally:
            sys.stdout = original_stdout
            generate_btn.configure(state="normal")
            browse_html_btn.configure(state="normal")
            browse_data_btn.configure(state="normal")
            root.config(cursor="")

        if not created:
            messagebox.showerror(
                "Ошибка",
                "PDF-файлы не созданы. Смотрите журнал ниже.",
                parent=root,
            )
            return

        messagebox.showinfo(
            "Готово",
            f"Создано файлов: {len(created)}\n\nРезультат сохранён в папку:\n{OUTPUT_DIR}",
            parent=root,
        )
        open_file(OUTPUT_DIR)

    padding = {"padx": 12, "pady": 6}
    main = ttk.Frame(root, padding=16)
    main.pack(fill="both", expand=True)
    main.columnconfigure(1, weight=1)

    ttk.Label(main, text="Генератор PDF-чеков", font=("Segoe UI", 14, "bold")).grid(
        row=0, column=0, columnspan=3, sticky="w", **padding
    )
    ttk.Label(
        main,
        text="Укажите путь к HTML-шаблону и к таблице с данными (CSV или JSON).",
    ).grid(row=1, column=0, columnspan=3, sticky="w", padx=12)

    ttk.Label(main, text="Готовые PDF будут сохранены сюда:").grid(
        row=2, column=0, columnspan=2, sticky="w", padx=12, pady=(12, 0)
    )
    ttk.Label(main, text=str(OUTPUT_DIR), foreground="#1a5f2a").grid(
        row=3, column=0, columnspan=2, sticky="w", padx=12
    )
    ttk.Button(main, text="Открыть папку", command=lambda: open_file(OUTPUT_DIR)).grid(
        row=3, column=2, sticky="e", padx=12
    )

    ttk.Label(main, text="HTML-шаблон:").grid(row=4, column=0, sticky="w", padx=12, pady=(14, 0))
    ttk.Entry(main, textvariable=template_var).grid(
        row=5, column=0, columnspan=2, sticky="ew", padx=12
    )
    browse_html_btn = ttk.Button(main, text="Обзор…", command=browse_template)
    browse_html_btn.grid(row=5, column=2, sticky="ew", padx=12)

    ttk.Label(main, text="Таблица (CSV или JSON):").grid(
        row=6, column=0, sticky="w", padx=12, pady=(10, 0)
    )
    ttk.Entry(main, textvariable=data_var).grid(
        row=7, column=0, columnspan=2, sticky="ew", padx=12
    )
    browse_data_btn = ttk.Button(main, text="Обзор…", command=browse_data)
    browse_data_btn.grid(row=7, column=2, sticky="ew", padx=12)

    generate_btn = ttk.Button(main, text="Сгенерировать PDF", command=generate)
    generate_btn.grid(row=8, column=0, columnspan=3, sticky="ew", padx=12, pady=16)

    ttk.Label(main, text="Журнал:").grid(row=9, column=0, sticky="w", padx=12)
    log_box = tk.Text(main, height=10, wrap="word", state="disabled")
    log_box.grid(row=10, column=0, columnspan=3, sticky="nsew", padx=12, pady=(0, 8))
    main.rowconfigure(10, weight=1)

    append_log(
        "Выберите файлы кнопкой «Обзор…» и нажмите «Сгенерировать PDF».\n"
        f"Результат: {OUTPUT_DIR}\n"
    )

    root.mainloop()
    return 0


def run_cli() -> int:
    configure_console()
    configure_native_libraries()
    print_intro()

    templates = scan_files(TEMPLATES_DIR, ".html")
    template_path = choose_file(
        title="Выберите HTML-шаблон чека:",
        files=templates,
        relative_to=TEMPLATES_DIR,
        own_file_title="Загрузите свой HTML-шаблон",
        filetypes=[("HTML-шаблон", "*.html"), ("HTML", "*.htm"), ("Все файлы", "*.*")],
        expected_suffixes=(".html", ".htm"),
    )
    if template_path is None:
        print("Выбор шаблона отменён.")
        return 1

    datasets = scan_files(DATA_DIR, ".csv", ".json")
    data_path = choose_file(
        title="Выберите таблицу с данными (CSV или JSON):",
        files=datasets,
        relative_to=DATA_DIR,
        own_file_title="Загрузите свою таблицу (CSV или JSON)",
        filetypes=[
            ("CSV", "*.csv"),
            ("JSON", "*.json"),
            ("Все файлы", "*.*"),
        ],
        expected_suffixes=(".csv", ".json"),
    )
    if data_path is None:
        print("Выбор файла с данными отменён.")
        return 1

    print()
    print(f"Шаблон: {template_path}")
    print(f"Данные: {data_path}")
    print(f"Результат: {OUTPUT_DIR}")
    print()

    created = generate_receipts(template_path, data_path)
    if not created:
        print("PDF-файлы не созданы.")
        return 1

    print()
    print(f"Готово. Создано файлов: {len(created)}")
    print(f"Результат сохранён в папку:")
    print(f"  {OUTPUT_DIR}")
    print("Открываю папку с файлами в проводнике.")
    open_file(OUTPUT_DIR)
    return 0


def main() -> int:
    configure_console()
    if "--cli" in sys.argv:
        return run_cli()
    return run_gui()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nПрервано пользователем.")
        sys.exit(1)
