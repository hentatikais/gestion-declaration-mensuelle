# 📖 Complete User Guide & Reference Manual — GestionDéclarations v1.0.0-rc.1 (Qt Edition)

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
17. [What's New in Version 0.9.6](#17-whats-new-in-version-096)
18. [What's New in Version 1.0.0-beta.1](#18-whats-new-in-version-100-beta1)
19. [What's New in Version 1.0.0-beta.2](#19-whats-new-in-version-100-beta2)
20. [What's New in Version 1.0.0-rc.1](#20-whats-new-in-version-100-rc1)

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
1. **Top Menu Bar**: *File*, *Declaration* *(grouped by nature: **📄 Monthly Declaration**, **🏛️ IRPP / Corporate Tax & Installments**, **💼 Payroll & Employer Declaration**, **🏠 Lease Contracts & Rents**, **📊 Dashboard & Tracking**, **💳 Cheques · Bills · Transfers**)*, *📁 Contacts & Beneficiaries*, *Settings*, *Users*, *Tools*, *Help*.
2. **Collapsible Left Sidebar**: direct access to the 9 modules (*Companies*, *Withholding Tax*, *TFP / FOPROLOS*, *Excise Duty*, *VAT*, *Other Turnover Taxes*, *Invoices*, *Municipal Taxes*, *Summary*). Only taxes enabled on the current declaration are displayed. *Lease Contracts are no longer in the sidebar: they remain available from the **🏢 Companies** tab (**🏢 Lease contracts** button), see §8.*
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
   * **Work Accident rate (AT %)**: specific to each company file (depends on the business sector). It is automatically added to the global employer CNSS rate defined in *Settings → 💼 Payroll & CNSS*.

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

## 17. What's New in Version 0.9.6

### 17.1 Cheque, Promissory Note (IORT Traite) & Bank Transfer Printing
* **Per-company integrated module**: accessible from *Tools → 💳 Print Cheques, Traites & Bank Transfers* or directly from any invoice payment (Purchase / Sales / Grouped Payment / Contact Card) with **automatic prefill** (company, bank account, beneficiary, RIB, amount, document #, purpose, dates).
* **Banks & Accounts**: in *Companies → 🏦 Banks & Accounts*, bank accounts are isolated per company while the bank directory is shared across all companies.
* **Automatic allocation to open invoices**: on Cheques, Traites, and Bank Transfers (line by line), the right panel lists unpaid purchase invoices, allocates amounts FIFO (editable), and records the payment on print. When printing from an already-allocated payment, the allocation panel is hidden to prevent duplicates.
* **Official Tunisian Traite (IORT — NT 112.23)**: millimeter-calibrated template (`175 × 105 mm`) printed horizontally centered on **A4 Portrait**, with automatic 4-block splitting of the 20-digit RIB.
* **Full legacy `cheque_printer.db` import**: imports banks, accounts (matched to companies without duplicates), templates, schedules, and full document history.

### 17.2 Payroll Module (Closing, Labor Code PDFs, 48h/40h Regimes, CSS & PolyPaye Import)
* **Attendance & automatic calculation**: worked days, holidays, leave, and overtime with detailed synchronization to the monthly declaration (**WHT Code 1 IRPP** and **Code 3 CSS** per employee, TFP, FOPROLOS).
* **Sequential closing & reopening**: closing a month locks the grid; a closed month can only be reopened if no later month is closed, and any edit cascades cumulative IRPP/CSS recalculation to subsequent open months.
* **Tunisian Labor Code compliant PDF printouts** with **interactive print preview** (Print or Save as PDF):
  * **Payroll Journal (Art. 144)** in A4 Landscape with *Signature* column, totals, employer charges summary, and `Page X / Y` numbering.
  * **Payslips (Art. 143 & 145)** in **A4 Landscape — 2 copies side by side** on the same page (*Employee Copy* on the left, vertical dashed cut line in the center, *Employer Discharge Copy* on the right).
* **48h & 40h work regimes (Art. 90)**, **13th/14th month**, **annual cumulative IRPP**, and **PolyPaye Excel import** with smart employee matching.

### 17.3 TEJ Export (DGI Compliance, Session Persistence & Usability)
* **Strict DGI TEJ schema compliance**: certificate reference normalized to **15 characters max** (`Ref_certif_chez_declarant`), exact integer millime arithmetic with zero floating-point drift (`MontantTVA = (MontantHT × TauxTVA) // 100`, `MontantTTC = MontantHT + MontantTVA`).
* **Automatic payment date prefill**: if a purchase invoice (or linked withholding record) already has a recorded payment date, it is automatically prefilled in the *📅 Payment Date* column.
* **Deposit state & cross-session persistence**: saving an XML file locally without uploading it to TEJ keeps the filing status as **`0 - Initial`**; all entered values (selections, payment dates, custom WHT rates, declarant refs, groups) are saved automatically and restored on reopen. Even when *“Extend to invoices < 1,000 DT TTC”* is unchecked, `< 1,000 DT` invoices selected in a previous session remain visible.
* **Double-click supplier profile**: double-clicking the supplier name (or any read-only column) directly opens the supplier card (`TiersCreateDialogQt`) to update tax ID / CIN / contact details and refreshes the table immediately.

### 17.4 Margins (Payroll Deduction), Multi-Municipality TCL & Overhead Expenses
* **Enhanced Net Margin**: in the *Summary* tab and *Margin Details* dialog, **Net Margin** (monthly & YTD) now deducts **payroll cost** (*Gross salaries + Employer CNSS*) in addition to rent and overhead (`Net Margin = Gross Margin − Rent − Overhead − Payroll`).
* **Multi-municipality TCL split & Page 11 PDF**: default percentage split per municipality with editable breakdown and official **Page 11 (Section 2)** DGI PDF printout.
* **Overhead expenses on purchase invoices**: default purchase type on supplier cards, deductible VAT breakdown, excluded from gross margin and included in net margin & Income Statement.

### 17.5 User Feedback & Automatic Updates (Velopack)
* **Help → 💡 Send feedback / suggestion…**: built-in dialog to submit suggestions or bug reports directly by email.
* **Unified Inno Setup + Velopack installer**: automatic delta updates from GitHub Releases (`Help → 🔄 Check for updates…`).

---

## 18. What's New in Version 1.0.0-beta.1

### 18.1 Lease Contracts (Expenses & Income) + Payment Schedule
* **Dual direction `EXPENSE` (613) / `INCOME` (732)** with filters, visual badges, dual KPI bar (Expenses, Income, Net Balance), and dedicated menu *Declaration → 🏠 Lease Contracts & Rents*.
* **End date tied to Inactive status**: terminated contracts retain rent calculations up to their end-date month inclusive, then stop at `0.000 DT`.
* **1-Click Sales Invoicing for Income Rents**: generates monthly sales invoices (Excl. VAT + VAT + 1 DT stamp) without duplicates.
* **Payment Schedule (`EcheancierLoyersDialogQt`)**: monthly tracking (*Paid / Collected / Unpaid*), direct cheque/transfer printing via `ChequePrinterDialog`, and automatic alert banner (overdue increases, expiring contracts ≤ 30 days).

### 18.2 Property & Financial Income for Corporate Tax (IS)
* New **🏛️ Property & Financial Income (IS)** section in *Declaration → IRPP / IS & Installments*:
  * **Property / rental income** (100% taxable under IS, 10% estimated WHT).
  * **Financial income / interest** (100% taxable under IS, 20% estimated WHT).
  * **Dividends from Tunisian companies** (100% tax-exempt — Art. 48-III).
  * *"Already included in taxable profit"* checkbox (auto-checked when importing from the Income Statement to prevent double counting) and **➕ Apply estimated WHT** button.

### 18.3 Quarterly CNSS Declaration (DS), UI Studio & Calculation Hardening
* **Quarterly CNSS Declaration (DS)** (*Declaration → Payroll & Employer Declaration*): quarterly calculation and official Manual & CD file generation.
* **UI Studio (`Ctrl+Shift+E`)**: visual layout customization, profiles, resizing, and PDF coordinate editor.
* **Payroll & FODEC Hardening**: PolyPaye Excel import safeguard for uncached formulas and hourly workers (automatic gross reconstruction from CNSS); FODEC base (Code 1) fixed to **Excl. VAT & Excl. FODEC**.
* **Maximized Foreground Startup**: main window automatically opens maximized and in the foreground right after login.

### 18.4 Salary Grids (Matrix), Steps by Seniority & Dated Allowances Scale
* **Matrix Salary Grids (`Categories × Steps`)** (*Declarations → 💼 Payroll & CNSS → 📊 Salary Grids…*):
  * **Cross-company** shared grids selectable as default in each Company profile.
  * Automatic matrix generation from any number of categories and steps.
  * **Multiple dated revaluations** (`+ %`, `+ DT`, or full manual entry) and automatic step advancement based on **seniority in the previous step**.
* **Common Dated Allowances Scale**:
  * Shared across categories, indexed by effective date, with per-allowance **CNSS-subject** and **IRPP-taxable** checkboxes automatically applied in payroll calculations.
* **Automatic Effective-Date Resolution**: payroll months automatically apply the salary grid version and allowances scale effective for that period without altering prior months.

### 18.5 Paid Leave, Special Paid Absences & Per-Company Payroll Settings
* **Leave & Paid Absences Module** (*Declarations → 💼 Payroll & CNSS → 🌴 Paid Leave & Special Absences…*):
  * **Automatic leave balance calculation** (*Carry-over + Monthly accrual with Art. 115 seniority bonus − Taken = Remaining*).
  * Separate entry for annual leave and **special paid absences** (*Marriage, Birth, Circumcision, Bereavement…*, paid without deducting annual leave balance) and unpaid absences.
  * **Automatic worked-days calculation** and dedicated lines (*Paid Leave Allowance*, *Special Paid Absences*, and *Leave Balance* summary) on the PDF payslip.
* **Per-Company Payroll & CNSS Settings** (Company dialog): configure **Work Regime (48h / 40h)**, **Base Days / Calendar**, **Cumulative Annual IRPP**, and default **Salary Grid** per company.

### 18.6 350 Tunisian Municipalities (TCL), TEJ Reconciliation, Audit Log & Arabic PDF
* **Official 350 Tunisian municipalities** grouped by 24 governorates (with municipality code & governorate), **Main / Secondary establishment** flag, and official **Page 11** TCL split (**Section 1: Area m²** & **Section 2: Local 0.2% + Export 0.1%**).
* **Enhanced TEJ Reconciliation**: single-row validation on double-click, same-supplier & date checks, support for invoices < 1,000 DT, and WHT beneficiary detail PDF.
* **User Transaction Audit Log** (personal transactions by default, or global view with permission), **UI Studio submenus**, and full **Arabic script support** in PDF exports.

---

## 19. What's New in Version 1.0.0-beta.2

### 19.1 Mixed Rectificative TEJ Export (`Add` + `Modify` + `Delete`)
* **`🔀 Mixte` mode in TEJ Export** (`ActeDepot = 1`): combine `<AjouterCertificats>`, `<ModifierCertificats>`, and `<SupprimerCertificats>` in a **single rectificative XML file** in strict TEJ XSD order.
* **Per-row `⚡ Action Rectif.` column**: automatically displayed in Mixte mode with smart defaults (`Modify` for already-declared certificates, `Add` for new ones), per-row validation warnings, state persistence, and automatic restoration when reopening multi-block XMLs.

### 19.2 TEJ Integration from Saved State & XML Code Priority
* **Integrate without XML file on disk**: from the TEJ Dashboard (*Integrate into WHT*), certificates can be reconstructed and integrated directly from the saved dialog state (`tej_export_state.json`).
* **Dual-role Landlord / Supplier & XML priority**: purchase invoices from a supplier who is also a landlord keep their purchase WHT rate/code (e.g., `1%` Code 29) instead of switching to rent (`10%` Code 5); XML merge imports prioritize the XML code and rate.
* **Manual TEJ portal certificates**: once imported, manually filed certificates are recognized as already declared to prevent duplicates on rectificative filings.

### 19.3 Cross-Company Anti-Duplicate Third Parties
* **Unified cross-company lookup (`find_existing_tiers`)**: during TEJ imports, third-party creation/merge, lease contracts, and payroll, existing records are matched across companies by normalized root Tax ID (including leading zeros), CIN, or normalized name, and automatically linked to the active company without creating duplicates.

### 19.4 Collective-Agreement Allowances & Configurable Tunisian Formulas
* **Allowances scales linked to collective agreements**: managed independently from annual salary grid increases.
* **Per-allowance calculation configuration** (*Settings → Payroll & Calendar → Allowances*): configure each allowance's calculation formula (*Prorated paid days*, *Worked days only*, *Daily worked* e.g. Milk/Meal excluding leave & public holidays, or *Fixed monthly*) as well as **CNSS-subject** and **IRPP-taxable** flags.

---

## 20. What's New in Version 1.0.0-rc.1

### 20.1 Business-Oriented Menu Bar, Simple Invoice Excel Import (FODEC & Discrepancy Control) & Payroll RC1 Hardening
* **Reorganized 8-Menu Bar**: `File`, `Taxation`, `Payroll & HR`, `Treasury`, `Third Parties`, `Dashboard`, `Administration`, and `Help` — 1-click access to daily workflows.
* **Simple Invoice Excel Import (Purchases & Sales) + Sample `.xlsx` Download**: complements PolySoft (`Classeur1.xlsx`) with a clean 1-row = 1-invoice format, downloadable sample workbook, full **1% FODEC** support (added to 19%/13%/7% VAT base), duplicate prevention, auto Third-Party creation, and **VAT/TTC discrepancy control** (≤ 0.010 DT rounding tolerance + option to keep Excel amounts or auto-recalculate).
* **Payroll & Collective Agreements RC1 Hardening**: in-journal echelon advancement alert with multi-step catch-up using exact dated grid versions, multi-grid revalorisation (convention or all conventions), accurate hourly/daily `salaire_brut_mensuel`, and real 8 h/day hours persistence.

---

### 20.2 Previous — Version 1.0.0-beta.7

### 20.1 Hourly & Daily Payroll, Collective Agreements (1–3 Grids) & Per-Employee Allowances
* **Hourly (`DT/h`) & Daily (`DT/day`) Payroll on Real Monthly Hours/Days**: full support for *Monthly*, *Daily*, and *Hourly* employees in the employee card, payroll journal (**8 h/real workday**: 192 h to 216 h depending on the month, plus manual worked-hours override), and PDF payslip.
* **Collective Agreements with 1–3 Salary Grids & Shared Allowances**: centralized *Collective Agreements, Grids & Raises* workspace grouping up to 3 grids (*Monthly*, *Daily*, *Hourly*) and dated allowances per collective agreement, with automatic routing by pay mode and unit-conversion fallback.
* **Company → Collective Agreement Link**: direct collective agreement selection in the company card (showing configured pay-mode grids).
* **Per-Employee Allowances in the Employee Card**: dedicated `🎁 Primes & Indemnités…` button inside the employee's *Payroll & IRPP* tab (bi-directional sync with the 5 allowance fields and `primes_salarie`), keeping *Settings → Payroll & CNSS* focused on the global allowance catalog.

---

### 20.2 Previous — Version 1.0.0-beta.6

### 20.1 Unified Payment Methods, DB-Backed TEJ Drafts & Multi-Month Grouped Payments
* **Unified Payment Methods (Dropdown + Cash)**: single dropdown selector for **Cheque**, **Cash**, **Bill of Exchange**, and **Wire Transfer**, credit notes displayed and deducted in *Open Invoices*, and automatic invoice payment reversal when deleting a payment from History.
* **DB-Backed TEJ Draft State**: TEJ export drafts are now stored in `declarations_mensuelles.tej_draft_state_json` and shared across all networked / Tailscale workstations.
* **Multi-Month Grouped Payments**: new *Include unpaid invoices from previous months* toggle to settle older invoices together with current-month credit notes.
* **Imported TEJ Deposits**: accurate reconstruction of confirmed certificates on double-click in TEJ Dashboard and strict protection of non-deposited rent WHT lines from backfill.

---

### 20.2 Previous — Version 1.0.0-beta.5

### 20.1 Credit Notes, Grouped Payments, Payment History & Tailscale IPv6
* **Credit Notes in TEJ Export**: automatic detection of supplier credit notes with persistent deduction dialog (session state + XML restore), automatic Rectificative switching (`Modifier` / `Supprimer` / `Mixte`), and clear draft vs. confirmed TEJ XML status labels.
* **Enhanced Grouped Payments**: full display and deduction of credit notes (net due, net WHT, Cheque/Bill/Wire printing) plus manual WHT entry on invoices `< 1,000.000 DT`.
* **Payment History & Third-Party Statement**: all invoice-recorded payments (Cash, Wire, Cheque, Bill, Card) now appear in Payment History, and grouped/single payments can be edited or deleted by double-clicking directly in the Debit/Credit Statement.
* **Networking & Excel Import**: added **Tailscale IPv6 (`fd7a:115c:a1e0::/48`)** to default `pg_hba.conf` CIDRs and fixed TFP/FOPROLOS ORM fields in `import_excel.py`.

---

### 20.2 Previous — Version 1.0.0-beta.4

### 20.1 Full Logic & Security Audit (Passes 2 & 3 — 337 tests passing)
* **Security & Locking**: fail-closed read-only permissions, `require_write` enforcement on workflow actions, miscellaneous expenses, and allowance settings, strict `VALIDEE`/`PAYEE` locking across invoices, VAT, stamp duty, and FODEC, masked `reset_code` in audit logs, and automatic beta update detection in Velopack.
* **Payments, Sage 100 & DB Integrity**: fixed Drawee/Payee block on Bills of Exchange (*Traites*), balanced Tunisian SCE accounting exports, fixed `DetachedInstanceError` in Sage 100 exports, full 10-table FK handling in Third-Party merge/reindex, and FK-safe company backup restore.
* **WHT Beneficiaries, Payroll & PDF Reports**: fixed WHT Beneficiary search, eliminated rectificative double-counting in annual WHT PDF reports and beneficiary sheets, added Stamp Duty to summary PDF, hardened subsequent-month & 13th-month payroll recalculation, and fixed saving `0%` default VAT.

---

### 20.2 Previous — Version 1.0.0-beta.3 (TEJ & Hardening)

### 20.1 TEJ Validation Workflow & Strict Salary Exclusion (Codes 1, 2, 3)
* **Automatic TEJ PDF Receipt Propagation**: importing a TEJ PDF Deposit Receipt (or confirming with a confirmation number) immediately marks eligible WHT lines as **`✅ Déposé sur TEJ`** (status badge + **`Statut TEJ`** column in the *Withholding Tax* tab), with **automatic startup backfill** for all previously confirmed deposits.
* **Salary WHT strictly excluded from TEJ**: Codes **1** (IRPP), **2** (foreign salaries), and **3** (CSS) are excluded from TEJ XML exports and TEJ status marking, and display **`📋 Décl. Employeur`** (Monthly Declaration & Employer Declaration Annex 1 only).

### 20.2 Full Software Logic Audit & Hardening (337 tests passing)
* **Monthly Taxes & Workflow**: hardened manual VAT saving, declaration validation/payment (`VALIDEE`/`PAYEE`) locking, TFP training advance (`0.000` balance), export-only TCL, Excise Duty, and DGI PDF consistency (Pages 5, 8, 9).
* **WHT, TEJ, Invoices, Leases & Third Parties**: unified decimal/% WHT rate handling, fixed TEJ Rent export codes (`RS1`), honored "Entered WHT" export source, subtracted credit notes in third-party balances, excluded cancelled certificates, and cleaned up terminated lease syncs.
* **Payroll, CNSS DS, Leave, IRPP/IS & Employer Declaration**: eliminated rectificative double-counting across annual totals, preserved non-taxable allowances in Net pay, fixed December cumulative IRPP for mid-year hires, excluded CNSS-exempt allowances from quarterly DS base, fixed Art. 115 leave accrual, enforced combined 4-child student cap (Art. 40), fixed Accounting Profit import to IRPP/IS, and fixed Employer RECAP salary base.
