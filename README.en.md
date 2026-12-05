# Ekstre Anlamlandırma – Bank statement import for Zirve

[Türkçe](README.md) · **English**

An open source Windows application for accountants who import Excel or CSV bank statements into Zirve. It suggests account codes for bank transactions and exports reviewed entries as an XLS draft.

When a bank transfer names both your client and their customer, which account should the bookkeeper choose? Ekstre Anlamlandırma is a Windows desktop application for accounting offices working with Turkish bank statements. It reads transactions, checks their direction, and looks up the parties in each client’s chart of accounts. You review the suggested offset account and decide whether to apply it before exporting a draft for Zirve accounting software.

![The demo statement after review, showing account codes for the customer receipt and supplier payment and an empty code for the cash deposit.](docs/images/hareketler.png)

*The demo statement after two suggestions have been accepted. All screenshots show the running application with the fictional data included in this repository. The interface is in Turkish.*

## Try it with three transactions

The [sample statement](examples/ornek-ekstre.csv) and [sample chart of accounts](examples/ornek-hesap-plani.xlsx) are designed to be used together. You can complete the following walkthrough without an EVREN API key.

1. Click **Mükellef ekle** (add client) and enter `Demo İşletme`. Under **Hesap planı → Zirve Excel’i yükle** (chart of accounts → import Zirve spreadsheet), open the sample chart.
2. Click **Ekstre yükle** (import statement) and open the sample CSV. The summary shows three transactions and zero items flagged for review. **Satır** is the row number in the source file.
3. Open **Önerileri incele** (review suggestions). Check the source of each suggested code. Tick **Uygula** for the first two transactions, then click **Seçili önerileri uygula** (apply selected suggestions).

| Sample transaction | What you should see |
| --- | --- |
| **TRY 1,500 received** from Kurmaca Dokuma | The sender matches the customer in the demo chart. The app suggests `120.01 · KURMACA DOKUMA A.Ş.`. |
| **TRY 350 paid** to Misal Kırtasiye | The recipient is the relevant party for this outgoing payment. The suggested supplier account is `320.01`. |
| **TRY 200 deposited** at an ATM | The local account code stays blank. The description identifies a deposit but does not identify whose cash it was. Choose an offset account if you know the source. |

![Two local suggestions in the review dialog with their amounts, codes, matching account names and checkboxes.](docs/images/oneriler.png)

*“Uygula” selects a suggestion for application. The separate “EVREN” column lets you request another opinion on an eligible row. The account codes in this example belong to the demo client.*

## How to import an Excel bank statement into Zirve

**Every row is red after importing my spreadsheet.** If the statement omits the currency, the app can still read the transactions but flags rows whose currency it cannot verify. If **Hata kontrolü** (error review) shows a currency warning, open **Sütunları eşleştir → Varsayılan para birimi** (map columns → default currency), select the actual currency of the bank account (**TRY** for Turkish lira), and confirm. The app checks the rows again. Open **Hata kontrolü** for details on any rows still marked red.

- **Import and reconcile.** Load an XLS, XLSX, or CSV file. If your bank uses unfamiliar column headers, open **Sütunları eşleştir** (map columns) and select the date, description, amount and, if available, balance fields. **Hata kontrolü** lists balance discrepancies and fields that could not be read. Use **Ham satırlar** to inspect the original rows.
- **Save a rule for recurring transactions.** For example, assign the appropriate code to a recurring bank charge, then use **Kural oluştur** (create rule) to select a distinctive part of its description. Preview the matching rows. Each rule applies to a specific client, currency, and transaction direction.
- **Reuse past bookkeeping decisions.** **Geçmiş fişten öğren** (learn from previous vouchers) derives rule candidates from a Zirve journal spreadsheet or a text based voucher PDF. You review them before saving. Bank statement imports accept XLS, XLSX, and CSV.
- **Export a Zirve draft.** Once every transaction on the selected sheet is denominated in TRY and has an offset account code, click **Zirve XLS taslağı**. The Excel 97–2003 draft includes the date, voucher number, description, debit, credit, transaction amount, and offset account code. Check the column mapping and voucher during import into Zirve.

## Where EVREN fits

Statement parsing, amounts, balance checks, rule matching, and XLS export run on your computer. **EVREN** is an optional model service for a second opinion on eligible transactions. For the demo ATM deposit, open **Önerileri incele → EVREN ile öner** to inspect the preview before sending anything.

![EVREN preview with an empty API key field, the cash transaction signal, and the ATM row awaiting a response.](docs/images/evren-onizleme.png)

*The original ATM description is visible to the person reviewing the row. In this workflow, the request uses a temporary row ID, the incoming direction, the `nakit` (cash) signal, and allowed transaction categories. The screenshot shows the preview before sending.*

When an account choice is available for a second opinion, the app assigns temporary labels such as `A1` and `A2` to local candidates. Depending on the workflow, it sends general account types or sender/recipient roles over HTTPS. The returned label is resolved to an account code on your computer. You review the result and choose the code to use.

**Where data is stored.** Original files, raw descriptions, dates, amounts, balances, business names, and actual account codes are excluded from the EVREN request body. Statements and mappings are stored locally in `%LOCALAPPDATA%\EkstreAnlamlandirma\ekstre.sqlite3`. To make a backup, close the app and copy that file. To use EVREN, enter your key in the review dialog or set the `EVREN_API_KEY` environment variable. The key is kept out of the database.

## Run from source on Windows

Use Windows x64 with Python 3.12. On GitHub, select **Code → Download ZIP**, then extract the source. Open PowerShell in the directory containing `app.py` and run:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

To build a Windows executable from the same environment, install PyInstaller with `.\.venv\Scripts\python.exe -m pip install pyinstaller==6.16.0` and run `.\.venv\Scripts\python.exe -m PyInstaller EkstreAnlamlandirma.spec`. The resulting `dist\EkstreAnlamlandirma` folder contains the executable and its runtime files. Keep them together when copying it to another PC.

Feedback is welcome. A fictional transaction description, the result you expected, and the result you saw are enough to start a discussion. [Report an issue](https://github.com/nodrecc/ekstre-anlamlandirma/issues) · [Detailed guide in Turkish](docs/kullanim.md) · [MIT license](LICENSE)
