# 📖 Complete User Guide & Reference Manual — GestionDéclarations v1.0.0-rc.6 (Qt Edition)

> **Target Audience:** Accountants, financial managers, accounting firms, and business owners in Tunisia.  
> **Scope:** Monthly DGI tax declarations (VAT, Withholding Tax, TFP, FOPROLOS, TCL, Excise Duty, Other Turnover Taxes, Stamp Duty), Purchase/Sales Invoicing, Payments, Lease Contracts, TEJ Platform (XML / Import / Reconciliation), Multi-role Third-Party Directory, Payroll (CNSS · IRPP · CSS), IRPP / Corporate Tax & Provisional Installments, Annual Dashboard, and Accounting Exports.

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
17. [Release Notes (v1.0.0-rc.6 & History)](#17-release-notes-v100-rc6--history)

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

### 1.4 Network Mode, PostgreSQL Service & Remote Access (Tailscale)
* **Server / Client Network Mode** (*Administration → 🗄️ Database Connection & PG Service…*): share a single PostgreSQL database over LAN or remotely.
* **PostgreSQL Windows Service**: starts the database automatically at Windows boot without keeping the app open on the server PC.
* **Secure Remote Access via Tailscale (IPv4 + IPv6)**: automatically authorizes Tailscale ranges (`100.64.0.0/10` and `fd7a:115c:a1e0::/48`) in `pg_hba.conf` using `scram-sha-256` authentication and a Fernet-encrypted network password.

---

## 2. Interface, Navigation, Themes & Multilingual (FR / AR / EN)

### 2.1 Main Window Layout
1. **Top Menu Bar (8 Business Menus)**: *File* *(Save, PDF, Exports, Excel Import, Company Backup/Restore)*, *Taxation* *(Monthly Return, TEJ, IRPP/IS, Employer Declaration, Income Statement, Fixed Assets, Misc Expenses)*, *Payroll & HR* *(Payroll Entry, Collective Agreements & Grids, Leave & Absences, Quarterly CNSS, Employee Forms)*, *Treasury* *(Payment Methods: Cheques/Cash/Bills/Transfers, Lease Contracts & Rent Schedule)*, *Third Parties*, *Dashboard* *(Annual Dashboard, Tax Deadlines, Global Search)*, *Administration* *(Tax Settings, Payroll & CNSS, DB Connection, Language, Users, UI Studio)*, and *Help*.
2. **Collapsible Left Sidebar**: direct access to the 9 modules (*Companies*, *Withholding Tax*, *TFP / FOPROLOS*, *Excise Duty*, *VAT*, *Other Turnover Taxes*, *Invoices*, *Municipal Taxes*, *Summary*). Only taxes enabled on the current declaration are displayed. *Lease Contracts are accessible from **Treasury → 🏠 Lease Contracts** or the **🏢 Companies** tab, see §8.*
3. **Header Banner**: displays the active company name, period (`MM/YYYY`), **◀ / ▶** buttons (previous / next month), and the **🌙 / ☀️** button (**Default Light Mode** / Dark Mode toggle).
4. **Bottom Status Bar**: displays the declaration **status**, live recalculated **Total Net Payable (D)**, and active database engine.

### 2.2 Switching Language (Français / العربية / English)
1. Open **Administration → 🌐 Language / Langue / اللغة**.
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

### 3.3 Granular Permissions & User Transaction Audit Log
* **Fine-grained access per company, tab, and module** (*Administration → 👤 Users & Security*): pick a preset profile (*Full*, *Accountant*, *Invoicing only*, *Payroll & HR only*, *Read-only*) or set each tab/module to **Read/Write**, **Read-only**, or **No access**. In read-only mode, dialogs remain consultable while write actions are locked.
* **User Transaction Audit Log** (*Administration → 📜 User Transaction Audit Log…*): tracks creations, modifications (**Before / After** diffs), deletions, logins, exports, and backups with user/module/company/date filters and **CSV, Excel (`.xlsx`), and PDF export**.

---

## 4. Company Management, Notes & Backup/Restore (`.gdbackup`)

### 4.1 Creating and Configuring a Company
1. Open the **🏢 Companies** tab and click **➕ New Company**.
2. Fill in the key fields:
   * **Company Name**, **Tax ID (Matricule Fiscal)** (`1234567A/A/M/000`), **VAT Code**, **Category Code**, **Trade Register**.
   * **Activity Type**: *Industry* (TFP `1%` + FODEC `1%` on sales) or *Commerce / Services* (TFP `2%`, no FODEC).
   * **Contact Details**: address, city, phone, email.
   * **Work Accident rate (AT %)**: specific to each company file (depends on the business sector). It is automatically added to the global employer CNSS rate defined in *Administration → 💼 Payroll & CNSS*.

### 4.2 Free Notes on Each Declaration
* In the **Declarations** table of the Companies tab, a **📝** column flags declarations with a note (hover to read the tooltip).
* Select a declaration and click **📝 Notes** to enter or edit internal remarks (e.g., *"VAT credit verified, exemption certificate #124"*).

### 4.3 Full Backup & Multi-Workstation Transfer (`.gdbackup` v2.1)
* **Export a company**: *File → Backup company*. The **v2.1** `.gdbackup` archive includes the entire company file: declarations, taxes, purchase & sales invoices, withholding details, linked contacts, lease contracts/increases/installments, IRPP/IS, income statement, fixed assets, misc expenses, salary grids/allowances/raises, leave & absences, and payment accounts/banks/installments/documents.
* **Restore a company**: *File → Restore company*.
  * If the company does not exist yet: direct full restore.
  * If the Tax ID already exists: 3 safe options — **Replace** (clean cascade purge + re-import), **Create a copy** (new Tax ID and `(Copy)` suffix), or **Cancel**.

### 4.4 Scheduled Auto-Backup (`.gdbackup` v2.1)
* Open **File → ⏱️ Auto-Backup…** to automatically back up all companies on application close into a local, OneDrive, or network folder.
* Configure how many archives to keep per company (e.g., `10 archives`): **automatic rotation** deletes older archives to control disk usage. Click **▶ Back up now** to run immediately.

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
* Menu **Declaration → 📄 Monthly Declaration → ⏭️ Prepare Next Month…**:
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

### 6.4 Simple Excel Import, Grouped Payments & 1-Click Fixed Assets
* **Simple Excel Import** (*File → 📥 Import from Excel…* or from the *Invoices* tab): complements PolySoft (`Classeur1.xlsx`) with a **1-row = 1-invoice** format (Purchases or Sales), downloadable **sample `.xlsx`**, full **1% FODEC** support, duplicate prevention, automatic Third-Party creation, and **VAT/TTC discrepancy checks**.
* **Multi-Invoice Grouped Payments & Partial WHT**: select multiple supplier invoices (and credit notes) with automatic FIFO allocation. On **partial payments**, global WHT is automatically **prorated** to the net amount paid, and cumulative tracking computes the exact **residual WHT** on final settlement.
* **1-Click Fixed Asset Creation**: when saving a purchase invoice typed as *Fixed Asset / Equipment*, the app prompts to create the corresponding record in **Taxation → 🏗️ Fixed Assets & Depreciation** (`HT + non-deductible VAT`, linked to the invoice) so account 681 depreciation is automatically reflected in Net Margin and Income Statement.

---

## 7. Third-Party Directory: Full Profile, Sorting, Export, TEJ Update, Duplicates & Reindexing

Accessible via **📁 Contacts / Third Parties → All contacts (`Ctrl+T`)** (or filtered by *Suppliers*, *Customers*, *Employees*).

### 7.1 Search, Filters & Sorting
* Live search by **Name**, **CIN**, or **Tax ID (MF)**.
* Filters by **Contact Type** and **Company** (with *Include global contacts* option).
* **Clickable sorting on all columns** (numeric `ID`, `Name`, `Type`, `Company(ies)`, `Account`, `CIN`, `Tax ID`, `Phone`, numeric `WHT Rate`).

### 7.2 Creating / Editing a Contact
* **Combined roles (multi-role on a single profile)**: in the *👤 Identity* tab, the **Combined roles** row lets you tick **☑ Supplier**, **☑ Customer** and/or **☑ Employee** on the same profile (e.g. *Customer + Supplier*, *Employee + Customer*) — **without creating a duplicate** CIN / Tax ID. The *Main type* remains selectable in the drop-down list.
  * The contact automatically appears in **Purchases** searches (Supplier role), **Sales** (Customer role) and **Payroll** (Employee role). The *Type* column of the directory shows combined roles (e.g. `Supplier / Customer`).
  * **Tab visibility by role**:
    | Combination | 💼 Payroll & IRPP | ⚙️ Tax settings | 📄 Invoices | Tax ID |
    |---|:---:|:---:|:---:|:---:|
    | **Employee only** | ✅ | ❌ hidden | ❌ hidden | ❌ hidden |
    | **Employee + Customer / Supplier** | ✅ | ✅ | ✅ | ✅ optional |
    | **Customer and/or Supplier** | ❌ hidden | ✅ | ✅ | ✅ |
  * Any contact with the **Employee** role must be an **Individual (PP)** with an **8-digit CIN + date of birth**.
* **💼 Payroll & IRPP tab** *(shown as soon as the Employee role is ticked)*:
  * **Contract & CNSS**: *CNSS number*, *Position*, *Base salary*, *Hire date*.
  * **Status**: **Active employee** checkbox (checked by default). Unchecking it reveals the **Leaving date** field: the employee is no longer preloaded in payroll months after leaving (still present in the leaving month for the final payslip).
  * **Family situation & IRPP allowances**: *Head of household* (`300 D/yr`), *Dependent children* (`100 D/yr`, max 4), *Non-scholarship student children* (`1,000 D/yr`), *Disabled children* (`2,000 D/yr`), *Dependent parents* (`5 %` capped at `450 D/yr` per parent, max 2), *Other IRPP deductions* (life insurance, housing loan interest, CEA…) + live summary of annual allowances. These data drive the **automatic IRPP and CSS calculation** in payroll (§12.3).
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

## 8. Lease Contracts (Expense & Income), Schedule & Rent Increases

### 8.1 Creating a Contract (Expense or Income)
1. Open **Declaration → 🏠 Lease Contracts & Rents → 🏠 Lease Contracts (Expenses & Income)…** (or from *Companies* / *Withholding Tax*) → **➕ New Contract**.
2. Choose the **Contract Type**:
   * **📤 Rent Paid — Expense (Tenant, Acct 613)**: generates outgoing Withholding Tax (Code 4/5) and TEJ XML certificates; deducted as an expense in Margin and Income Statement.
   * **📥 Rent Received — Income (Landlord, Acct 732)**: excluded from outgoing WHT and TEJ; added as rental income in Income Statement, Margin, and auto-filled into **Corporate Tax (`is_produits_fonciers`)** or **IRPP (`rev_fonciers_brut`)**.
3. Click **Choose from contacts** to select the landlord or tenant, then enter premises details, dates, **Monthly Rent Excl. VAT**, **Rent VAT** (0% or 19%), **WHT Rate**, and **DGI Code**.
4. **Switching to Inactive / Terminated**: unchecking *Active contract* automatically requires an **End Date**. Rent continues to be computed up to and including the end-date month, then drops to `0.000 DT` for subsequent months (preserving full annual history).

### 8.2 Rent Increase Clause, History & Alerts
* **Frequency**: Annual, Semi-annual (6 months), Biennial (2 years), Triennial (3 years), Quinquennial (5 years), or No increase.
* **🔄 Recalculate due date** and retroactive auto-generation of past increase tiers.
* **Alert banner**: automatically flags overdue rent increases and contracts expiring within 30 days.

### 8.3 WHT Sync, Auto-Invoicing Income Rents & Payment Schedule
* **⚡ Sync Rent WHT**: synchronizes withholding taxes for **EXPENSE** contracts into the active monthly declaration (TEJ-ready).
* **🧾 Invoice Income Rents**: 1-click generation of monthly **sales invoices** (Excl. VAT + VAT + 1 DT Stamp Duty, idempotent with zero duplicates) for all active **INCOME** contracts.
* **📅 Schedule & Payments** (*or menu Declaration → Lease Contracts & Rents → Schedule*): monthly tracking of payments (`Paid`) and collections (`Collected` / `Unpaid`) with date, payment mode, reference, and **🖨️ Print Cheque / Transfer** button linked directly to `ChequePrinterDialog`.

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
   * **Excel-like grid**: type directly in cells, `Enter` / `Tab` to move, **`Ctrl+V`** to paste several rows from Excel or a payroll journal.
   * Per-employee entry automatically synced with **Contacts → Employees** (any new employee entered in payroll creates their contact). When opening an empty month, **only active employees** (or those leaving during the month) are preloaded.
   * **Global CNSS rates** (*Settings → 💼 Payroll & CNSS*): **Employee CNSS `9.68 %`** (`9.18 %` + `0.50 %` job-loss fund) and **Employer CNSS `17.07 %`** (`16.57 %` + `0.50 %`) **+ the company's AT rate**.
   * **Automatic calculation rules** (every cell remains **manually editable**):
     | Entry | Automatic recalculation |
     |---|---|
     | **Gross Salary** | Employee CNSS, Employer CNSS, Taxable, **IRPP**, **CSS**, Net |
     | **Employee CNSS** edited (non-subject portion) | Taxable, IRPP, CSS, Net |
     | **Taxable** edited | IRPP, CSS, Net |
     | **IRPP** or **CSS** edited manually | value kept → only **Net** is recalculated |
   * **IRPP & CSS** are computed from the **employee profile** (head of household, children, students, disabled, parents, other deductions) and the **IRPP scale** from settings: `Taxable × 12` − `10 %` professional expenses (cap `2,000 D`) − allowances → annual scale ÷ 12; CSS `0.5 %` if annual taxable income > `5,000 D`.
   * **Net Pay = Taxable − IRPP − CSS** *(employer CNSS is an employer cost and is never deducted from net pay)*.
   * Example for a `2,000.000 D` gross salary (single):
     * **Employee CNSS (9.68 %)** = `193.600 D` → **Taxable** = `1,806.400 D`
     * **Employer CNSS (17.07 % + AT)** = `341.400 D` (excl. AT) → **Employer cost** = `2,341.400 D`
     * **IRPP** = `264.100 D` · **CSS** = `8.199 D` → **Net Pay** = `1,534.101 D`
   * **📋 Copy previous month** and 1-click **🔗 Sync to WHT (Code 1), TFP & FOPROLOS**.
4. **📈 Accounting Income Statement (SCE) & Tax Result**:
   * Automatically aggregates Sales, Purchases (excluding fixed assets + including non-deductible VAT), Inventory Variation, Rents, Payroll + Employer CNSS, Taxes (TFP/FOPROLOS/TCL), **Depreciation (681)** from **🏗️ Fixed Assets**, and **🧾 General Expenses / Financial Charges**, with 1-click **🏛️ Transfer → IRPP / IS** and Excel export.
5. **🏛️ IRPP / Corporate Tax (IS) & 3 Installments**:
   * **📊 Import Accounting Result** (IS & IRPP): pulls the pre-tax result of the year's Income Statement in 1 click.
   * **IS (Legal Entity)**: rates `10%`–`35%`, **minimum tax** (`0.2%` local TTC turnover min `500 D` / `0.1%` export min `300 D`), automatic turnover import from sales invoices and **CSS** (`3%` / `4%`). Separate display of **Gross IS**, **Minimum**, **Retained IS** (`max(Gross, Minimum)`) and **CSS**.
   * **IRPP (Individual)**: progressive Tunisian scale (LF 2025/2026) taken from *Settings → 💼 Payroll & CNSS*, with a **bracket-by-bracket** breakdown. Allowances: professional expenses (`10%` capped at `2,000 D`), head of household (`300 D`), children (`100 D`, max 4), students (`1,000 D`), disabled children (`2,000 D`), dependent parents (`5%` capped `450 D`, max 2), other deductions + CSS (`0.5%` above `5,000 D`).
   * **💼 Non-business income (IRPP only)**: added to business income to form the **Global net income** subject to the scale:
     | Category | Legal allowance |
     |---|---|
     | Wages & Salaries | `10 %` capped at `2,000 D/yr` *(no double deduction with the Professional expenses checkbox)* |
     | Property income (rents received) | `20 %` flat |
     | Pensions & Annuities | `25 %` |
     | Investment income (interest, bonds) | none (20 % WHT creditable in WHT suffered) |
     | Other net income (foreign source, board fees…) | none |
     *Dividends subject to the 10 % final WHT are not entered.* Net income per category is shown live.
   * **3 Provisional Installments (Art. 51 — `3 × 30%` of N-1 tax excl. CSS)**:
     * N-1 base **automatically prefilled** from the previous year (`max(Gross IS, Minimum)` or gross IRPP, excl. CSS); **⚡ Compute 3 × 30%** button.
     * Dynamic due dates: **Legal Entity** `28/06`, `28/09`, `28/12` (IS settlement by `25/03/N+1`) — **Individual** `25/06`, `25/09`, `25/12`.
     * **Cascade offsetting**: each installment first absorbs the **N-1 carried-forward credit**, then the **WHT suffered during the period**; any surplus moves to the next installment, then to final settlement → columns *Gross*, *Period WHT*, *Offset*, *Net payable*.
     * Tracking: *Payment date*, **Receipt #**, *Paid* checkbox and **colored status** (`✅ Paid`, `🟢 Covered (Credit/WHT)`, `🟡 Due D-N`, `🔴 Overdue (D+N)`, `⏳ Upcoming`).
     * **First-year exemption** checkbox sets the 3 installments to zero.
     * **🔄 Sum installment WHT** button copies the total period WHT into annual WHT.
   * **Settlement**: `Total tax − (Installments paid + WHT suffered + N-1 credit)` → **Balance due** or **Credit carried forward** to N+1.
   * **Exports**: formatted **📊 Excel** (summary + 3-installment schedule) and printable **📄 PDF**.
6. **🔍 Global Invoice Search (`Ctrl+F`)**:
   * Instant search across all purchases and sales of the company (all months / all years) by invoice #, contact name, amount, or date; double-click to open the corresponding declaration.

### 12.6 Collective Agreements, Paid Leave & Annual Closing Checklist
* **Collective Agreements, Salary Grids & Raises** (*Payroll & HR → 📜 Collective Agreements…*): manage up to **3 grids** per agreement (*Monthly*, *Daily*, *Hourly*) + a dated allowance scale, apply collective or individual raises (**48h / 40h** regimes), and track **echelon advancements** directly inside the Payroll Journal.
* **Paid Leave & Special Absences (Art. 115)** (*Payroll & HR → 🌴 Paid Leave…*): automatic seniority-based accrual (automatically stops at `date_sortie`), coupled *Paid / Deduct leave balance* logic, and direct integration with monthly attendance.
* **Annual Closing Checklist** (*Dashboard → ✅ Annual Closing Checklist…*): single-screen overview of fiscal-year readiness (**12 monthly returns**, **TEJ filings**, **Payroll & 4 CNSS quarters**, **Fixed Assets / 681 depreciation + unregistered asset invoices**, **Income Statement**, and **IRPP/IS**) with **Open →** quick-jump buttons.

---

## 13. Accounting Exports (Sage 100, CSV, Excel) & Official PDF Printouts

* **Official Monthly Declaration PDF (`Ctrl+P`)**: direct printout onto the official Arabic/French DGI form.
* **PDF Coordinates Editor** (*Tools → 🎯 PDF Coordinates Editor*): millimeter-precise visual adjustment of every print field.
* **Employer Declaration PDF** (*Declaration → 💼 Payroll & Employer Declaration → 📋 Employer Declaration*) and individual / annual withholding reports (*📁 Contacts & Beneficiaries*).
* **Sage 100 Export (Sales)**: Windows-1252 formatted text file with per-company account memory.
* **Accounting CSV Export (`Ctrl+E`)** and **Consolidated Annual Excel Report**.

---

## 14. Standard Monthly Workflow (Accounting Checklist)

1. **Preparation**: open previous month's declaration → *Declaration → 📄 Monthly Declaration → ⏭️ Prepare Next Month…* (creates the month, carries forward VAT credit, syncs rents).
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

**Application Settings → 💼 Payroll & CNSS tab** *(shared by all companies)*:
* **Employee CNSS** rate (default `9.68 %`) and **Employer CNSS excl. AT** (default `17.07 %`).
* **IRPP scale** (brackets and rates) used by payroll and by the IRPP / IS module.
* The **AT rate** stays specific to each company (company profile, §4.1).

### 15.3 UI Studio & PDF Coordinates
* Available under **Administration → 🎨 UI Studio & PDF Coordinates**: customize form fields, visually calibrate **PDF print coordinates** on official templates, and reorder sidebar tabs.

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
| **A contact is both customer and supplier (or employee and customer): do I need 2 profiles?** | No. Open the profile and tick the roles in **Combined roles** (§7.2). The same profile then appears in Purchases, Sales and/or Payroll. |
| **I can't see the Tax settings and Invoices tabs on an employee profile** | Normal for an **employee only**. Tick the *Customer* or *Supplier* role if this employee also has invoices. |
| **A former employee still appears in payroll** | In the profile (*💼 Payroll & IRPP*), untick **Active employee** and enter the **Leaving date**: they will no longer be preloaded from the following month. |
| **The payroll IRPP doesn't match my payroll journal** | Check the family situation and allowances in the employee profile, and the scale in *Settings*. You can always **enter IRPP / CSS manually** in the grid: the value is kept. |
| **Where are the Lease Contracts?** | Removed from the sidebar: accessible directly from **🏢 Companies → 🏢 Lease contracts** or **👤 Withholding Tax → 🏢 Lease Contracts**. Rent synchronization to withholdings remains automatic. |
| **How do I declare property income or a salary received by an individual business owner?** | In *IRPP / IS*, **IRPP** regime, **💼 Non-business income** section: enter gross amounts, legal allowances are applied automatically. |

---

## 17. Release Notes (v1.0.0-rc.6 & History)

### 17.0 Version 1.0.0-rc.6 (Complete Debt Collection & Litigation Module, Global Ctrl+K Palette & UX)
* **Debt Collection & Litigation Module (Treasury → ⚖️ Debt Collection & Litigation…)**:
  * **Tunisian Legal Compliance (Law No. 2024-41 / BCT / Commercial Code)**: dedicated **Bounced Cheques** tracking (7-digit normalized number, automatic `CNP / ANR` Art. 410 ter vs `Rejection Slip` Art. 410 bis classification, 5,000 DT penal threshold & 30,000 DT post-02/02/2025 cap, 7-business-day BCT notice tracking, 6m / 3y / 15y statutes of limitation) and **Unpaid Bills of Exchange** (Notice, Bailiff Protest, Payment Injunction, 1y / 3y statutes).
  * **6-Step Clickable Guided Workflow**, automatic **8%/year BCT legal interest** per title with complete breakdown, **multi-payments & discounts** with title-by-title cancellation and automatic sync to linked Sales Invoices & `CpDocument`, **structured payment schedules** with automatic **agreement default detection**, **WhatsApp / SMS / Email reminders (FR / AR / Bilingual)**, and **15 official A4 PDF templates** (including Payment Receipts and multi-company **FR / AR / Bilingual Payment Certificates** with native A4 Print Preview).
  * **Analytics, Physical Inventory & Data Quality**: clickable KPI Dashboard (Internal vs SRC vs Judicial + 6-month collections bar chart), **7-digit box physical inventory** with 1-click location fix and **A4 Inventory PV**, certificate signature checkout tracking (≥ 3-day overdue alert), **cash deposit slips** with agent validation & PDF reprint, **4-sheet Aged Balance Excel export**, per-company configurable parameters, strict duplicate check `(Title # + Bank + Debtor)`, and **1-click consistency audit** with dedicated audit log.
* **Global Productivity & UX**: **Global `Ctrl+K` Command Palette** across Invoices, Third Parties, Employees, Leases, and Debt Collection, proactive Collection alert badge in the main status bar, automatic `0.000` clear on numeric amount input (`MoneySpinBox`), `pypdf 7.0.0` compatibility, and **380+ passing automated tests**.

### 17.1 Version 1.0.0-rc.5 (Release Candidate 5 — Full Business Logic Audit: 47 Fixes)
* **Monthly Tax & Invoicing**: preserved negative purchase credit-note bases on reload, `ventes_suspens`/`ventes_export` separation + automatic stamp duty & Classeur1 sync, Export TCL at `0.1%` in `calculate_total()`, TFP training advance ceiling based on **N-1** (Decree 2009-292), multi-rate FODEC proration and non-negative guard, and valid negative VAT when credit notes exceed invoices.
* **TEJ, Withholding Tax & Payments**: fixed **0.5% (Code 30)** rate threshold (`>= 0.5`), full **Code 33 (25% WHT on VAT)** + `RSTVA25` XML import consistency, aligned `DGI_TO_TEJ_OPERATION` ↔ `op_to_dgi`, partial payment Cas B proration & zero phantom residual balance, global 1,000 DT threshold on grouped payments, excluded cancelled certificates in PDF reports, and `cheque_printer` partial-payment deduplication.
* **Payroll, CNSS, Leave & Annual Accounting**: cumulative IRPP Formula 2 on preload and line dialog, overtime preservation & invariant Art. 90 daily hourly rate, individual sursalaire & allowance preservation, 40h/mid-year 13th/14th month fixes, leave balance continuity + working-day counting, Art. 40-IV parents deduction after professional expenses, invoiced income-lease deduplication, atomic Tiers merge, Financial Income (Class 75) category, and **374 passing tests (0 skipped)**.

### 17.2 Version 1.0.0-rc.4 (Release Candidate 4 — Full Audit, Annual Closing & Auto-Backup)
* **Full Audit & Counter-Audit (34 fixes)**: accurate credit-note deduction and no VAT double-counting on simple import, chained rectificative numbering (`MAX + 1`), FODEC VAT & Export/Suspension preservation on VAT recalculation, per-supplier TEJ certificate matching, supplier WHT rate preservation & cumulative partial WHT tracking, FK unlinking before invoice deletion, and `ANXEMP_1` / `RECAP_DEC_EMP` + CNSS P 02 alignment.
* **New Business Features**: **Annual Closing Checklist** (*Dashboard → ✅ Annual Closing Checklist…*), 1-click auto-creation of a **Fixed Asset** record from a purchase invoice, `1.000 DT` stamp duty alignment on income lease schedules + ±15-day duplicate guard on automatic rent increases, **Scheduled Auto-Backup `.gdbackup` v2.1** with rotation (*File → ⏱️ Auto-Backup…*), and **Excel (`.xlsx`) export** of the Audit Journal.
* **Security, Read-Only & CI**: Fernet encryption of the PostgreSQL network password, fixed SMTP password reset, read-only `require_write` across all dialogs, hardened Windows installer (`{autopf}`, targeted `postgres.exe` stop), GitHub Actions CI, and **369 passing tests**.

### 17.2 Version 1.0.0-rc.3 (Release Candidate 3 — Light Theme, Full Backup v2.1 & Deep Hardening)
* **Default Light Mode & Unified Light/Dark Theme**: switched default theme to Light mode across the entire application, fixed palettes and contrast across 40+ views and dialogs, added `refresh_theme()` on fiscal tabs, and introduced reusable theme helpers (`btn_style`, `badge_style`, `make_kpi_card`).
* **Complete Company Backup/Restore v2.1**: full export and restore covering all 14 additional business tables (Lease Contracts/Increases/Installments, IRPP/IS, Income Statement, Fixed Assets, Misc Expenses, Salary Grids/Versions/Allowances/Raises, Leave & Absences, Payment Accounts/Banks/Installments/Documents) with full foreign-key remapping.
* **Tax, Payroll & Payment Accuracy**: automatic prorata WHT calculation on partial grouped payments, propagation of cheque/bill/wire edits to linked purchase invoices, generic full cloning of rectificative declarations, strict exclusion of `ANNULEE` returns and cancelled TEJ certificates, unified Monthly/Daily/Hourly salary conversion (`salaire_base_mensuel_equivalent`), and coupled *Paid* / *Deduct leave balance* checkboxes.
* **Security, PostgreSQL & Architecture**: restored durable PostgreSQL settings (`fsync=on`, `synchronous_commit=on`, `full_page_writes=on`, `autovacuum=on`), OTP brute-force lockout, last-admin deletion guard, per-module `require_feature(...)` permissions, AST-based safe calculator evaluator replacing `eval()`, and modular extraction (`paie_engine.py`, `tej_dashboard_dialog_qt.py`, `tej_loyers_dialog_qt.py`). **366 passing automated tests**.

### 17.3 Version 1.0.0-rc.2 (Release Candidate 2 — Logic Hardening)
* **Quarterly CNSS (DS, PDF, TXT, Excel)**: fixed `total_brut` in the quick wizard, proper exclusion of CNSS-exempt allowances (`taux_cnss`), CD mode PDF header, and LF 2025/2026 rate harmonization (`9.68%` / `17.07%`).
* **Automatic Tax Sync (Invoices & Simple Excel Import)**: automatic recalculation of `TVA`, `TimbreFiscal`, `AutresTaxesCA` (FODEC), and `DeclarationMensuelle.montant_total` on simple Excel import and invoice deletion; non-deductible VAT & special sales preserved; stamp duty kept positive on credit notes.
* **TEJ Export**: exact **Code DGI 33** calculation (25% WHT on **VAT** with `<TaxeAdditionnelle Code="RSTVA25">`), `PP`/`PM` categories aligned with `Societe.nature_dossier` and `Tiers.type_personne`, rent VAT from `ContratLocation.soumis_tva`/`taux_tva`, cancelled certificates excluded, and real invoice year in `<AnneeFacturation>`.
* **Returns, Rectificatives & Payments**: complete rectificative cloning (stamp duty + all VAT bases), partial payment pre-filling with `reste_a_payer`, and over-allocation guard on cheque/bill/wire/cash payments.
* **Payroll, PDF Payslips, Leave, Grids & Third-Party Cards**: exact monthly/daily allowance weighting on PDF payslips, `13E_MOIS`/hourly hours preserved on recalculation, rectified-return filtering in cumulative IRPP, accurate initial leave balance, and clean state reset on Third-Party Previous/Next navigation.

### 17.4 Version 1.0.0-rc.1 (Release Candidate 1)
* **Reorganized 8-Menu Bar**: File, Taxation, Payroll & HR, Treasury, Third Parties, Dashboard, Administration, and Help — 1-click access to daily workflows.
* **Simple Invoice Excel Import (Purchases & Sales) + Sample .xlsx**: complements PolySoft (Classeur1.xlsx) with a 1-row = 1-invoice format, downloadable sample workbook, full **1% FODEC** support (19%/13%/7% VAT base), duplicate prevention, auto Third-Party creation, and **VAT/TTC discrepancy control** (<= 0.010 DT rounding tolerance + option to keep Excel amounts or auto-recalculate).
* **Quarterly CNSS Declaration Wizard** (*Payroll & HR → Quarterly CNSS Declaration*): select year and quarter, view real-time 3-month payroll summary, run CNSS checks, and pick which files to generate in one batch (DS magnetic file, CD Bordereau PDF, Manual I16 PDF, TXT recap, Excel) + *Open detailed table* button.
* **Strict Rectificative Workflow**: creating a rectificative return is strictly locked until the declaration is **Validated and Paid**.
* **Tailscale Remote Connection (IPv4 + IPv6)**: automatically appends Tailscale IPv6 (`fd7a:115c:a1e0::/48`) to `pg_hba.conf` whenever `100.64.0.0/10` is enabled.

### 17.5 Versions 1.0.0-beta.5 to 1.0.0-beta.7
* **Hourly (DT/h) & Daily (DT/day) Payroll on Real Hours/Days**: full support across employee cards, payroll journal (**8 h/real workday**: 192 h–216 h), and PDF payslips.
* **Collective Agreements (1–3 Grids) & Echelon Advancements**: up to 3 grids (*Monthly*, *Daily*, *Hourly*) + shared dated allowances per agreement, multi-grid revalorisation, and in-journal echelon advancement alert with multi-step catch-up using exact dated grid versions.
* **Per-Employee Allowances on Employee Card**: dedicated 🎁 Primes & Indemnités… button in the employee *Payroll & IRPP* tab, while *Administration → Payroll & CNSS* manages the global allowance catalog.
* **Unified Payment Methods & Cash** (*Treasury → Payment Methods*): single dropdown (*Cheque*, *Cash*, *Bill of Exchange*, *Wire Transfer*), credit note deduction in *Open Invoices*, unified History, and automatic invoice payment reversal on delete.
* **TEJ & Grouped Payments**: DB-backed TEJ draft state (`tej_draft_state_json`), supplier credit notes in TEJ & multi-month grouped payments, and manual WHT on invoices < 1,000 DT.

### 17.6 Versions 1.0.0-beta.1 to 1.0.0-beta.4
* **Full Security & Logic Audit (356 passing tests)**: fail-closed read-only permissions, strict VALIDEE/PAYEE locking, balanced SCE exports, hardened Sage 100 export, 10-table Third-Party merge, and FK-safe .gdbackup restore.
* **TEJ Workflow & Mixed Rectificative**: automatic TEJ PDF receipt propagation (✅ Déposé sur TEJ), strict exclusion of salary WHT (Codes 1, 2, 3 → 📋 Décl. Employeur), and mixed rectificative XML (Add + Modify + Delete).
* **Leases, Paid Leave, TCL & IRPP/IS**: Charge/Income lease contracts with payment schedule (*Treasury*), Paid Leave & Special Absences (Art. 115), 350 Tunisian municipalities for TCL + Page 11 PDF, and cross-company Third-Party deduplication.

### 17.7 Version 0.9.6
* **Cheques, Bills of Exchange (IORT — NT 112.23) & Wire Transfers** with FIFO open-invoice allocation and per-company Bank Accounts.
* **Tunisian Labor Code Payroll (Art. 143/144/145)**: 48h/40h regimes, sequential closing, Payroll Journal & Payslip PDFs, cumulative IRPP, and PolyPaye Excel import.
* **Velopack Automatic Updates** (*Help → Check for updates…*) and full Arabic PDF support.
