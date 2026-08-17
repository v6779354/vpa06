# Генератор PDF-чеков

Скрипт подставляет значения из таблицы (**CSV или JSON**) в HTML-шаблон с плейсхолдерами `{{поле}}` и сохраняет **отдельный PDF на каждую запись**.

Готовые файлы всегда пишутся в папку `output/`. После генерации программа открывает эту папку в Проводнике (Windows) или Finder (macOS). **Последний PDF сам по себе не открывается.**

По умолчанию запускается графическое окно. Консольный режим доступен через `--cli`.

## Структура проекта

```text
vpa06/
├── generate_receipts.py   # основной скрипт
├── requirements.txt
├── fonts/                 # Roboto (встраивается в PDF)
├── templates/             # HTML-шаблоны, можно с подпапками
│   ├── product_card.html
│   └── receipts/sales_receipt.html
├── data/                  # CSV и JSON, можно с подпапками
│   ├── products.csv
│   ├── products.json
│   └── sales/receipts.csv
└── output/                # готовые PDF
```

Пути к папкам `templates`, `data`, `fonts` и `output` заданы константами в начале `generate_receipts.py`.

## Виртуальное окружение

### Windows (PowerShell)

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

Активировать окружение не обязательно: можно вызывать Python из `venv` напрямую. Если нужна активация:

```powershell
.\venv\Scripts\Activate.ps1
```

Если PowerShell запрещает запуск скриптов:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

### macOS / Linux

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Деактивация: `deactivate`.

## Зависимости WeasyPrint

Помимо пакета из `requirements.txt` нужны системные библиотеки Pango/GTK.

**Windows**

```powershell
winget install tschoonj.GTKForWindows
```

Либо установите [MSYS2](https://www.msys2.org/) и пакет `mingw-w64-x86_64-pango`, затем задайте:

```powershell
$env:WEASYPRINT_DLL_DIRECTORIES = "C:\msys64\mingw64\bin"
```

Скрипт сам ищет GTK в типичных папках (`GTK3-Runtime`, `msys64`, локальная `gtk/bin`). Если библиотеки не найдены, в окне/консоли появится подсказка.

**macOS**

```bash
brew install pango
```

## Запуск

### Графический интерфейс (по умолчанию)

Открывается окно «Генератор PDF-чеков»:

- поля путей к HTML-шаблону и к таблице CSV/JSON;
- кнопки **«Обзор…»** для выбора файлов;
- путь к папке `output/` и кнопка **«Открыть папку»**;
- кнопка **«Сгенерировать PDF»**;
- журнал сообщений внизу окна.

Если в `templates/` и `data/` уже есть файлы, первое найденное сочетание подставляется в поля само.

Windows:

```powershell
.\venv\Scripts\python.exe generate_receipts.py
```

macOS / Linux:

```bash
./venv/bin/python generate_receipts.py
```

После успешной генерации показывается сообщение со счётчиком файлов, затем открывается **только папка `output/`** — не последний PDF.

Если `tkinter` недоступен, скрипт сам переключается в консольный режим.

### Консольный режим (`--cli`)

```powershell
.\venv\Scripts\python.exe generate_receipts.py --cli
```

macOS / Linux:

```bash
./venv/bin/python generate_receipts.py --cli
```

В консоли можно выбрать файл из `templates/` и `data/` по номеру или загрузить свой (окно выбора либо путь вручную). Результат тоже сохраняется в `output/`, после чего открывается эта папка.

### Какие файлы сочетать

| Шаблон | Данные |
|---|---|
| `templates/product_card.html` | `data/products.csv` или `data/products.json` |
| `templates/receipts/sales_receipt.html` | `data/sales/receipts.csv` |

Если поля таблицы и плейсхолдеры шаблона не совпадут, скрипт не упадёт: недостающие значения останутся пустыми, в журнал/консоль выведется предупреждение.

## Как устроен шаблон

В HTML используются плейсхолдеры вида `{{имя_поля}}`. Имена должны совпадать с заголовками CSV или ключами JSON.

```html
<h2>{{product}}</h2>
<div>{{price}} ₽</div>
```

```csv
product,price,qty
Клавиатура механическая,4990,15
```

```json
[
  {"product": "Клавиатура механическая", "price": "4990", "qty": "15"}
]
```

JSON также может быть объектом со списком записей в ключе `records`, `rows`, `items`, `data` или `table`.

Каждая запись → один PDF с именем вида `{шаблон}_{ключ}_{номер}.pdf` (ключ берётся из полей вроде `receipt_number`, `id`, `product`).
