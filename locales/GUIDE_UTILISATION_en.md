# 📖 Complete User Guide & Reference Manual — GestionDéclarations v0.9 (Qt Edition)

> **Target Audience:** Accountants, financial managers, accounting firms, and business owners in Tunisia.  
> **Scope:** Monthly DGI tax declarations (VAT, Withholding Tax, TFP, FOPROLOS, TCL, Excise Duty, Other Turnover Taxes, Stamp Duty), Purchase/Sales Invoicing, Payments, Lease Contracts, TEJ Platform (XML / Import / Reconciliation), Third-Party Directory, Annual Dashboard, and Accounting Exports.

---

## 📑 Table of Contents

1. [Installation, Startup & Data Architecture](#1-installation-startup--data-architecture)
2. [Interface, Navigation, Themes & Multilingual (FR / AR / EN)](#2-interface-navigation-themes--multilingual-fr--ar--en)
3. [User Management, Permissions & Security](#3-user-management-permissions--security)
4. [Company Management, Notes & Backup/Restore (`.gdbackup`)](#4-company-management-notes--backuprestore-gdbackup)
5. [Declaration Lifecycle & Preparing Next Month](#5-declaration-lifecycle--preparing-next-month)
6. [Invoice Management (Purchases, Sales, Credit Notes, N-1 & Payments with WHT)](#6-invoice-management-purchases-sales-credit-notes-n-1--payments-with-wht)
7. [Third-Party Directory: Full Profile, Sorting, Export, TEJ Update, Duplicates & Reindexing](#7-third-party-directory-full-profile-sorting-export-tej-update-duplicates--reindexing)
8. [Lease Contracts & Rent Increase History](#8-lease-contracts--rent-increase-history)
9. [TEJ Module (DGI XML Export, Import, Dashboard & Reconciliation)](#9-tej-module-dgi-xml-export-import-dashboard--reconciliation)
10. [Tax Sections & Detailed Calculation Formulas](#10-tax-sections--detailed-calculation-formulas)
11. [Summary, Gross / Net Margin & N vs N-1 Comparison](#11-summary-gross--net-margin--n-vs-n-1-comparison)
12. [Management Tools: Annual Dashboard, Tax Deadlines & Global Search](#12-management-tools-annual-dashboard-tax-deadlines--global-search)
13. [Accounting Exports (Sage 100, CSV, Excel) & Official PDF Printouts](#13-accounting-exports-sage-100-csv-excel--official-pdf-printouts)
14. [Standard Monthly Workflow (Accounting Checklist)](#14-standard-monthly-workflow-accounting-checklist)
15. [Keyboard Shortcuts & Settings](#15-keyboard-shortcuts--settings)
16. [FAQ & Advanced Troubleshooting](#16-faq--advanced-troubleshooting)

---

## 1. Installation, Startup & Data Architecture

### 1.1 Database Operating Modes
The application transparently supports two database engines:
* **Embedded PostgreSQL (`pgserver`)** *(recommended for production / multi-workstation)*: starts automatically with the application; data is stored in `%APPDATA%\GestionDeclarations\pgdata`.
* **Local SQLite** *(lightweight single-user / testing mode)*: standalone `.db` file without a server.

### 1.2 Automatic Migrations
At each startup, `DatabaseManager.create_tables()` automatically checks the database schema and applies any missing DDL migrations (adding new columns such as `is_facture_n1`, `notes`, `montant_paye`, `date_echeance`, etc.) **without any data loss**.

### 1.3 System File Locations
| Item | Windows Location |
|---|---|
| PostgreSQL Data | `%APPDATA%\GestionDeclarations\pgdata` |
| Preferences (theme, language, options) | `%APPDATA%\GestionDeclarations\app_state.json` |
| Error Logs | Menu *Tools → Open logs folder* |
| Official DGI PDF Templates | `<app_dir>\templates\` (`declaration_mensuelle_arabe.pdf`, `DEC_EMPL_2022.pdf`) |
| Language Dictionaries & Guides | `<app_dir>\locales\` (`ar.json`, `en.json`, `GUIDE_UTILISATION_ar.md`, `GUIDE_UTILISATION_en.md`) |

---

## 2. Interface, Navigation, Themes & Multilingual (FR / AR / EN)

### 2.1 Main Window Layout
1. **Top Menu Bar**: *File*, *Declaration*, *Beneficiaries*, *📁 Contacts / Third Parties*, *Settings*, *Users*, *Tools*, *Help*.
2. **Collapsible Left Sidebar**: direct access to the 10 modules (*Companies*, *Lease Contracts*, *Withholding Tax*, *TFP / FOPROLOS*, *Excise Duty*, *VAT*, *Other Turnover Taxes*, *Invoices*, *Municipal Taxes*, *Summary*). Only taxes enabled on the current declaration are displayed.
3. **Header Banner**: displays the active company name, period (`MM/YYYY`), **◀ / ▶** buttons (previous / next month), and the **🌙 / ☀️** button (dark / light theme toggle).
4. **Bottom Status Bar**: displays the declaration **status**, live recalculated **Total Net Payable (D)**, and active database engine.

### 2.2 Switching Language (Français / العربية / English)
1. Open **Settings → 🌐 Language / Langue / اللغة**.
2. Choose:
   * **🇫🇷 Français** *(Left-to-Right — LTR)*
   * **🇹🇳 العربية** *(Right-to-Left — **automatic RTL** on menus, forms, and tables)*
   * **🇬🇧 English** *(Left-to-Right — LTR)*
3. Menus and sidebar update immediately; restart the application to refresh already-open tabs. The chosen language is saved in `app_state.json`.

---

## 3. User Management, Permissions & Security

### 3.1 First Login
On first launch with an empty database, an `admin` account is created with a random password (mandatory change on first login).

### 3.2 Roles and Protections
| Role | View | Create / Edit | Validate / Pay | User Management |
|---|:---:|:---:|:---:|:---:|
| **Administrator** | ✅ | ✅ | ✅ | ✅ |
| **User** | ✅ | ✅ | ✅ | ❌ |
| **Guest (Read-only)** | ✅ | ❌ | ❌ | ❌ |

* **Anti brute-force lockout**: after several failed login attempts, the account is temporarily locked.
* **Guest Mode**: a permanent orange banner indicates read-only mode; all write buttons are disabled.

---

## 4. Company Management, Notes & Backup/Restore (`.gdbackup`)

### 4.1 Creating and Configuring a Company
1. Open the **🏢 Companies** tab and click **➕ New Company**.
2. Fill in the key fields:
   * **Company Name**, **Tax ID (Matricule Fiscal)** (`1234567A/A/M/000`), **VAT Code**, **Category Code**, **Trade Register**.
   * **Activity Type**: *Industry* (TFP `1%` + FODEC `1%` on sales) or *Commerce / Services* (TFP `2%`, no FODEC).
   * **Contact Details**: address, city, phone, email.

### 4.2 Free Notes on Each Declaration
* In the **Declarations** table of the Companies tab, a **📝** column flags declarations with a note (hover to read the tooltip).
* Select a declaration and click **📝 Notes** to enter or edit internal remarks (e.g., *"VAT credit verified, exemption certificate #124"*).

### 4.3 Full Backup & Multi-Workstation Transfer (`.gdbackup`)
* **Export a company**: *Settings → Backup company*. The `.gdbackup` archive includes the company, all declarations, taxes, purchase & sales invoices, withholding details, lease contracts, rent increase history, and linked contacts.
* **Restore a company**: *Settings → Restore company*.
  * If the company does not exist yet: direct full restore.
  * If the Tax ID already exists: 3 safe options — **Replace** (clean cascade purge + re-import), **Create a copy** (new Tax ID and `(Copy)` suffix), or **Cancel**.

---

## 5. Declaration Lifecycle & Preparing Next Month

### 5.1 The 4 Declaration Statuses
```
[DRAFT] ──(Validate)──► [VALIDATED] ──(Record payment)──► [PAID]
                             │
                   (Create corrective)
                             ▼
                       [CORRECTIVE]
```
* **DRAFT (`BROUILLON`)**: free data entry and import.
* **VALIDATED (`VALIDEE`)**: locks the declaration against accidental edits.
* **PAID (`PAYEE`)**: records payment date, amount paid, payment method, bank, and receipt reference.
* **CORRECTIVE (`RECTIFICATIVE`)**: *Declaration → Create corrective filing* creates a corrective filing linked to the original declaration while preserving history.

### 5.2 Prepare Next Month in 1 Click
* Menu **Declaration → ⏭️ Prepare Next Month…**:
  1. Automatically computes the next month (e.g., `12/2025` → `01/2026`).
  2. Checks if it already exists (if so, simply opens the existing declaration).
  3. Creates the new declaration copying `tax_selection`, `code_acte`, and `numero_etablissement_secondaire`.
  4. **Automatically carries forward the VAT credit** from the current month into *Previous month carry-forward*.
  5. **Synchronizes rent withholdings** from active lease contracts for the new month.
  6. Opens the new declaration directly.

---

## 6. Invoice Management (Purchases, Sales, Credit Notes, N-1 & Payments with WHT)

### 6.1 Navigation & Advanced Filters
In the **🧾 Invoices** tab (*Purchases*, *Sales*, *Stamp Duty*, *FODEC* sub-tabs):
* **Double-click** a row: opens the invoice dialog (with **◀ Previous / Next ▶** buttons to browse the entire list without closing the window).
* **Combinable filters**: text search (case/accent-insensitive), **Date** range, **TTC Amount** range.
* **Multi-column sorting**:
  * *Click a header*: single ascending/descending sort.
  * *Shift + Click*: adds a 2nd/3rd cumulative sort criterion (`▲¹`, `▼²`).
  * *Ctrl + Click*: resets to original order.

### 6.2 Purchase Invoices
Each *Purchase Invoice* window has **3 tabs**:
1. **General**:
   * Supplier (autocomplete, *Search*, *Edit*, *Create* buttons + blue banner reminding whether the supplier is subject to WHT and its default rate/DGI code).
   * Invoice #, Date, Purchase type (*Local purchases*, *Local equipment*, *Imports*…), Invoice type (*Normal invoice* / *Credit note*), Stamp duty.
   * **Fiscal Year — 📅 Attach to N-1 margin (previous fiscal year)**: check for an invoice dated in year N-1 but declared in year N. It is excluded from year N's gross margin.
2. **Rates**:
   * Excl. VAT bases by rate (`0%` Exempt / Suspension / Non-taxable, `7%`, `13%`, `19%`), **Non-deductible VAT** checkboxes per rate, and built-in calculator on each field.
3. **💳 Payment (with WHT deduction)**:
   * Automatically displays:
     * **Withholding Tax (RS)**: exact amount from the linked `RetenueDetail` certificate in DB (priority 1), or estimate from the supplier's WHT rate (priority 2: applies when TTC ≥ 1,000 DT for rates < 5%, or from the 1st dinar for fees/rents ≥ 5%).
     * Optional checkbox **"Deduct WHT even if TTC amount is under 1,000 DT"** when applicable.
     * **Net Payable (TTC − WHT)** in bold green.
   * Numerical example:
     > Purchase invoice TTC = `1,191.000 D` | WHT (1%) = `11.910 D`  
     > **Net payable to supplier = `1,179.090 D`**
   * Checking **"Invoice fully paid"** automatically pre-fills `Amount paid = 1,179.090 D` (net after WHT) and sets payment date to today.
   * Additional fields: *Payment method* (`Bank transfer`, `Check`, `Cash`, `Draft`, `Card`), *Due date*, *Payment date*.

### 6.3 Sales Invoices
Also includes **3 tabs** (*General*, *VAT Rates*, *💳 Payment*):
* Available VAT rates: `7%`, `13%`, `19%`, plus increased rates `7.5%`, `15%`, `22.5%`.
* **Industrial companies (FODEC 1%)**:
  `FODEC = Excl. VAT Base × 1%` ; `VAT = (Excl. VAT Base + FODEC) × VAT Rate`
* **Special sales** (*Export*, *Dockside sale*, *Tax suspension*): base and theoretical VAT are isolated for supplementary schedules without being added to output VAT.
* **Credit notes**: automatically subtracted from revenue, output VAT, and margin.

---

## 7. Third-Party Directory: Full Profile, Sorting, Export, TEJ Update, Duplicates & Reindexing

Accessible via **📁 Contacts / Third Parties → All contacts (`Ctrl+T`)** (or filtered by *Suppliers*, *Customers*, *Employees*).

### 7.1 Search, Filters & Sorting
* Live search by **Name**, **CIN**, or **Tax ID (MF)**.
* Filters by **Contact Type** and **Company** (with *Include global contacts* option).
* **Clickable sorting on all columns** (numeric `ID`, `Name`, `Type`, `Company(ies)`, `Account`, `CIN`, `Tax ID`, `Phone`, numeric `WHT Rate`).

### 7.2 Creating / Editing a Contact
* **Individual (PP)**:
  * **8-digit CIN**: accepts digits only and **automatically left-pads with `0`** on focus-out or save (e.g., `28675` → `00028675`, `1234567` → `01234567`).
  * **Date of Birth**: aligned on the same row as CIN (required for CIN-based TEJ certificates).
* **Legal Entity (PM)**:
  * Structured Tax ID: `7 digits` + **Check key (automatic Modulo 23)** + `VAT Code` (`A, B, D, N, P`) + `Category` (`M, P, C…`) + `Establishment` (`000`).
* **Default Tax Parameters**:
  * Default VAT rate and regime.
  * **WHT subject** (`rs_applicable`), **default WHT rate**, and **DGI Code** (automatically recalled on purchase invoices and TEJ export).
* **Contact Invoices Tab**:
  * Lists all purchase and sales invoices for the contact (multi-company).
  * **WHT column** (`✅ 1.0% → 11.910 D` / `⬜ Not applied`).
  * Bottom summary bar: **Total Excl. VAT | Total VAT | Total TTC | WHT | Paid | Balance (`TTC − WHT − Paid`)**.

### 7.3 Exporting the Contact List (`📊 Export`)
* Exports currently displayed contacts (respecting active filters and sorting) to:
  * **Excel (`.xlsx`)**: navy headers, auto-filter, frozen top row, auto-fitted column widths.
  * **CSV (`.csv`)**: UTF-8 with BOM, `;` separator (opens directly in Excel).

### 7.4 Updating / Importing from a TEJ Beneficiaries File (`📥 TEJ Update`)
Synchronizes your contact database from the `.csv` or `.xlsx` file exported from the **TEJ** platform.
* **Automatically recognized TEJ columns**: `Identifiant`, `Type identifiant`, `Activité`, `Nom / Raison Social`, `Pays`, `Numéro de téléphone`, `Resident`, `Email`, `Adresse`, `Date de naissance`, `Date création`.
* **Smart rules applied**:
  * Ignores TEJ placeholder values: phone `0`, email `neant@neant.tn` / `neant@neant.com`, date `--`.
  * Automatically distinguishes **PP** (National ID Card + 8-digit CIN + DOB) vs **PM** (Tax ID).
  * Never shortens a full Tax ID already in the database (`1709529Y/A/M/000` stays complete even if TEJ gives `1709529Y`).
* **Options before running**:
  * ☐ *Also overwrite already-filled fields* *(unchecked by default = fills empty fields only)*.
  * ☐ *Also create new contacts missing from the database*.
  * ☐ *Update company/contact name* *(only when overwrite is enabled)*.

### 7.5 Duplicate Detection & Merging (`⚡ Auto-merge duplicates` / `🔀 Merge`)
The duplicate detector groups matching profiles using 4 prioritized criteria:
1. **Same root Tax ID** (first 8 characters).
2. **Same CIN** (normalized 8 digits, including when a CIN was accidentally entered in the Tax ID field).
3. **Same normalized core name**: insensitive to accents, case, punctuation, and legal forms (`STE`, `SOCIETE`, `SARL`, `SUARL`, `SA`, `SNC`, `ETS`, `ENTREPRISE`), including between a **Global** contact and a company contact.
4. **High similarity (`≥ 90%`)** to catch plurals and minor typos.
* **Anti-false-positive safeguard**: two contacts with different Tax IDs or different CINs are **never** merged automatically.
* On merge, all purchase invoices, sales invoices, withholdings, and lease contracts are reassigned to the kept (most complete) contact.

### 7.6 Reindexing Contact IDs (`🔢 Reindex IDs`)
* Closes all ID gaps (`1..N`) after deletions/merges.
* Runs inside an **atomic transaction** updating all **5 linked tables** (`tiers_societes`, `retenue_details`, `contrats_location`, `factures_achat`, `factures_vente`) and resets the auto-increment sequence (PostgreSQL `setval` / SQLite `sqlite_sequence`).

---

## 8. Lease Contracts & Rent Increase History

### 8.1 Creating a Contract
1. Open **📄 Lease Contracts** → **➕ New Contract**.
2. Click **Choose from contacts**: a dialog with **instant search** (by name, CIN, Tax ID, type) and **sorting** lets you select the landlord and auto-fill their details and WHT settings.
3. Enter the premises description, start/end dates, **Initial Excl. VAT Rent**, **Current Monthly Rent**, **WHT Rate** (`15%`, `10%`, or custom), and **DGI Code**.

### 8.2 Rent Increase Clause & History
* **Frequency**: Annual, Semi-annual (6 months), Biennial (2 years), Triennial (3 years), Quinquennial (5 years), or No increase.
* **🔄 Recalculate due date**: recomputes `Next increase date = Increase start date + Frequency`.
* **Retroactive legacy contract**: checking auto-generation creates all past increase entries between the start date and today.
* **Monthly calculation rule**: for any month `(M, Y)`, the software always applies the rent matching the **effective date** in force during that period.

### 8.3 Synchronizing with Withholding Tax
* One click on **Sync rents** (or automatically via *Prepare Next Month*) generates/updates the rent withholding lines in the monthly declaration.

---

## 9. TEJ Module (DGI XML Export, Import, Dashboard & Reconciliation)

### 9.1 DGI-Compliant XML Export (`File → 📤 Export TEJ XML`)
1. Choose the source (*Purchase invoices* or *Saved withholdings*) and filing act (`0` Initial / `1` Corrective).
2. Check invoices to include (option to include **previous months' invoices** not yet withheld).
3. Verify/adjust the WHT rate or payment date if needed, then click **Generate XML**.
4. Filename follows the TEJ standard (`<TaxID8>-<Year>-<Month>-<Act>.xml`, e.g., `1917557M-2026-10-0.xml`).
5. The filing is archived in the **TEJ Dashboard** with the exact **Total WHT (DT)**, and you can record the **🔑 TEJ Confirmation #** once submitted on https://tej.finances.gov.tn.

### 9.2 TEJ Import (XML / Excel)
* Imports TEJ certificates into the declaration's withholdings.
* Automatically handles **Cancelled** certificates (deletion) and **Corrected** certificates (replaces old certificate).
* Updates existing contacts without creating duplicates (real-time anti-duplicate cache within the same batch).

### 9.3 Reconciliation: Purchases ≥ 1,000 DT ↔ TEJ Certificates
* Accessible from Invoices tab → **🔍 TEJ Reconciliation**.
* **Strict automatic matching rule**: a purchase invoice and a TEJ certificate are automatically matched **only when `Invoice #` matches `Declarant # (num_cert)`** (exact match first, then partial ≥ 4 characters).
* Invoices with a 1.000 D difference (stamp duty) are marked **`✅ Compliant (Excl. 1 DT stamp)`**.
* Special cases can be linked via **Link manually** or unlinked via **Unlink**, then saved to DB (`is_rapproche_tej = True`).

---

## 10. Tax Sections & Detailed Calculation Formulas

### 10.1 VAT (Value Added Tax)
* `Total Deductible Base = Monthly Deductible VAT + Previous Month Carry-forward`
* If `Output VAT > Total Deductible Base`:
  `VAT Payable = Output VAT − Total Deductible Base` ; `New Carry-forward = 0`
* Otherwise (**Credit position**):
  `VAT Payable = 0` ; `Credit to Carry Forward = Total Deductible Base − Output VAT`
  ➜ **Automatic alert**: an amber banner appears at the top of the VAT tab and the sub-tab shows `🧮 Calculation & Carry-forward (Credit: X.XXX D)`.

### 10.2 Withholding Tax (RS)
* Built-in catalog of **49 DGI codes**.
* Common rates: `1%` / `1.5%` (contracts & purchases ≥ 1,000 DT TTC), `3%` / `5%` / `10%` (professional fees), `10%` / `15%` (rents).

### 10.3 TFP, FOPROLOS, TCL, Excise Duty, Stamp Duty
| Tax | Base | Standard Rates |
|---|---|---|
| **TFP** | Gross payroll | `1%` (Industry) / `2%` (Commerce & Services), minus *Training advance* |
| **FOPROLOS** | Gross payroll | `1%` |
| **TCL** | Local excl. VAT turnover or Gross margin | `0.2%` local turnover / `0.1%` Export / `25%` minimum IR/IS |
| **Stamp Duty** | Number of taxable sales invoices | `1.000 D` per invoice |

---

## 11. Summary, Gross / Net Margin & N vs N-1 Comparison

In the **📈 Summary** tab:
* **Formulas**:
  * `Gross Margin = Sales Excl. VAT − Purchases Excl. VAT (excluding N-1 invoices)`
  * `Net Margin = Gross Margin − Monthly Gross Rents`
  *(Accounting note: gross rent is the company's expense; rent WHT is a withholding on behalf of the landlord and is shown for information.)*
* **Margin Detail Window** (click on the *Gross Margin* or *Net Margin* card):
  1. **📅 Monthly Summary**: 12-month table + annual total.
  2. **🏢 Rents & Deductions**: monthly gross rent, rent WHT, and annual total per contract.
  3. **📋 Invoice Details**: filterable list (Month / YTD, Sales / Purchases) with badge on **N-1** invoices.
  4. **📊 N vs N-1 Comparison**: monthly and annual comparison of **Revenue N vs N-1**, **Revenue Variance (%)**, **Gross Margin N vs N-1**, **Margin Variance (D)**, and **Margin Variance (%)** in green/red.

---

## 12. Management Tools: Annual Dashboard, Tax Deadlines & Global Search

Accessible from the **Declaration** menu:

1. **📊 Annual Dashboard**:
   * 5 KPI cards: Sales Excl. VAT (with % change vs N-1), Purchases Excl. VAT, Gross Margin (+ % of revenue), Net VAT paid, Total WHT.
   * Monthly **January → December** bar chart (Revenue, Purchases, Gross Margin).
   * **Automatic alerts**: undeclared months, invoices without contact, overdue payment invoices (accounting for WHT).
   * **📊 Export Excel** button.
2. **📅 Tax Deadlines Calendar**:
   * Automatically preselected from the company profile: **Legal Entity — E-filing (20th of following month)**, **Legal Entity — Other/Paper (28th of following month)**, or **Individual (15th of following month)**.
   * KPI cards (`✅ Up to date`, `🔴 Overdue`, `⏳ Upcoming`, `💰 Total declared`) + color-coded 12-month table (`D+N` overdue, `D-N` upcoming).
   * Double-click any row to open that month's declaration + **📊 Export Excel**.
3. **💼 Monthly Payroll Entry (WHT · TFP · FOPROLOS)**:
   * Per-employee payroll entry automatically synced with **Contacts → Employees**: Gross Salary, Employee CNSS (`9.18%`), Employer CNSS (`16.57% + AT`), auto/manual Payroll WHT & CSS (`0.5%`), Net Pay, copy from previous month, and 1-click **🔗 Sync to WHT (Code 1), TFP & FOPROLOS**.
4. **📈 Accounting Income Statement (SCE) & Tax Result**:
   * Automatically aggregates Sales, Purchases (excluding fixed assets + including non-deductible VAT), Inventory Variation, Rents, Payroll + Employer CNSS, Taxes (TFP/FOPROLOS/TCL), **Depreciation (681)** from **🏗️ Fixed Assets**, and **🧾 General Expenses / Financial Charges**, with 1-click **🏛️ Transfer → IRPP / IS** and Excel export.
5. **🏛️ IRPP / Corporate Tax (IS) & 3 Installments**:
   * Tunisian **IS** (`10%–35%` + minimum tax + CSS) and progressive **IRPP** (LF 2025/2026) calculator, **3 provisional installments (`3 × 30%` of N-1 tax)**, WHT credits, final balance/credit, and Excel export.
6. **🔍 Global Invoice Search (`Ctrl+F`)**:
   * Instant search across all purchases and sales of the company (all months / all years) by invoice #, contact name, amount, or date; double-click to open the corresponding declaration.

---

## 13. Accounting Exports (Sage 100, CSV, Excel) & Official PDF Printouts

* **Official Monthly Declaration PDF (`Ctrl+P`)**: direct printout onto the official Arabic/French DGI form.
* **PDF Coordinates Editor** (*Tools → 🎯 PDF Coordinates Editor*): millimeter-precise visual adjustment of every print field.
* **Employer Declaration PDF** (*Beneficiaries → 📋 Employer Declaration*) and individual / annual withholding reports.
* **Sage 100 Export (Sales)**: Windows-1252 formatted text file with per-company account memory.
* **Accounting CSV Export (`Ctrl+E`)** and **Consolidated Annual Excel Report**.

---

## 14. Standard Monthly Workflow (Accounting Checklist)

1. **Preparation**: open previous month's declaration → *Declaration → ⏭️ Prepare Next Month…* (creates the month, carries forward VAT credit, syncs rents).
2. **Invoices**: enter or import purchase & sales invoices; check *N-1 Invoice* if belonging to the previous year; record payments in the *💳 Payment* tab.
3. **Contact Check**: click *⚠️ Missing Contacts* to link any invoices without a contact record.
4. **Withholdings & TEJ**: generate TEJ XML (*🌐 TEJ Export*), upload to https://tej.finances.gov.tn, record the *🔑 Confirmation #*, then verify in *🔍 TEJ Reconciliation*.
5. **VAT & Other Taxes**: in the *VAT* tab, click *🔄 Recalculate all VAT from invoices*; verify TFP/FOPROLOS, TCL, and Stamp Duty.
6. **Final Review**: inspect *📈 Summary* (Net Payable + Margin + N/N-1 Comparison), print the official PDF (`Ctrl+P`), then **Validate** and **Record Payment** after filing.
7. **Backup**: periodically export a `.gdbackup` via *Settings → Backup company*.

---

## 15. Keyboard Shortcuts & Settings

| Shortcut | Action |
|---|---|
| `Ctrl + S` | Save current declaration |
| `Ctrl + P` | Print official Monthly Declaration PDF |
| `Ctrl + F` | Global search across all invoices (Purchases & Sales) |
| `Ctrl + T` | Open Third-Party Directory |
| `Ctrl + E` | Export accounting entries to CSV |
| `F5` | Recalculate totals and refresh display |
| `F1` | Open built-in user guide |
| `Ctrl + Q` | Quit application |
| `Esc` | Deselect rows in tables |

---

## 16. FAQ & Advanced Troubleshooting

| Question / Issue | Explanation & Solution |
|---|---|
| **Net payable on a purchase invoice is lower than Total TTC** | Normal when **Withholding Tax (RS)** applies: `Net Payable = Total TTC − WHT`. WHT is remitted to the Treasury via the monthly declaration. |
| **A TEJ certificate is not matched automatically** | Automatic matching strictly requires `Invoice #` to match `Declarant # (num_cert)`. Verify the number or use **Link manually**. |
| **A contact's CIN is not shown as 8 digits** | Open the contact card: the CIN field automatically left-pads with `0` to 8 digits (`zfill(8)`). For bulk updates, use **📥 TEJ Update**. |
| **Some fields from a new version seem missing in DB** | Simply restart the application: `_migrate_new_columns()` automatically adds all missing columns on SQLite and PostgreSQL. |
| **How to diagnose a technical error?** | Menu *Tools → View errors* or *Open logs folder* to inspect the full traceback. |
| **How to remove gaps in contact IDs?** | In *📁 Contacts & Beneficiaries → All contacts (`Ctrl+T`)*, click **🔢 Reindex IDs** (atomically updates all foreign keys). |
| **How to handle 1 WHT certificate covering multiple invoices?** | In *🔍 TEJ Reconciliation*, select multiple invoices (`Ctrl+Click`) + the certificate and click **Link manually**. Each invoice's *💳 Payment* tab automatically computes its **proportional WHT share**. |
| **Why are equipment/fixed-asset purchases excluded from direct expenses in the Income Statement?** | Under accounting rules, fixed assets are depreciated over their useful life. Import them in *🏗️ Fixed Assets & Depreciation* so only the **annual depreciation (681)** is expensed. |
