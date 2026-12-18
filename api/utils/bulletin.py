import requests
from bs4 import BeautifulSoup
from datetime import datetime

BASE_URL = "https://travel.state.gov"

# travel.state.gov blocks automated clients (Cloudflare 403), so bulletin data
# comes from the public-domain dataset at github.com/armanckeser/visa-bulletin-data.
DATASET_BASE = "https://raw.githubusercontent.com/armanckeser/visa-bulletin-data/main/data"
LATEST_URL = f"{DATASET_BASE}/latest.json"
ALL_BULLETINS_URL = f"{DATASET_BASE}/visa_bulletin.json"

MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]

# Dataset codes -> labels as they appear in the official bulletin tables
DATASET_COUNTRIES = [
    ("ROW", "All Other"),
    ("CN", "China"),
    ("IN", "India"),
    ("MX", "Mexico"),
    ("PH", "Philippines"),
]
DATASET_CATEGORIES = [
    ("EB1", "1st"),
    ("EB2", "2nd"),
    ("EB3", "3rd"),
    ("EW", "Other Workers"),
    ("EB4", "4th"),
    ("EB4_RW", "Certain Religious Workers"),
    ("EB5_UNRESERVED", "5th Unreserved"),
    ("EB5_RURAL", "5th Rural"),
    ("EB5_HIGH_UNEMPLOYMENT", "5th High Unemployment"),
    ("EB5_INFRASTRUCTURE", "5th Infrastructure"),
]
# The dataset sometimes labels the unreserved EB-5 row with its visa classes
CATEGORY_ALIASES = {"EB5_UNRESERVED_I5_R5": "EB5_UNRESERVED"}

def fetch_json(url):
    try:
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        raise RuntimeError(f"Failed to fetch bulletin data: {e}")

def official_bulletin_url(bulletin):
    """'2026-12' -> the travel.state.gov page. Bulletins are filed by fiscal
    year, which starts in October, so Oct-Dec go under the next year's folder."""
    year, month = (int(x) for x in bulletin.split("-"))
    fiscal_year = year + 1 if month >= 10 else year
    slug = f"visa-bulletin-for-{MONTH_NAMES[month - 1].lower()}-{year}"
    return f"{BASE_URL}/content/travel/en/legal/visa-law0/visa-bulletin/{fiscal_year}/{slug}.html"

def _format_cell(row):
    """Dataset row -> bulletin notation: '01APR25', 'C' or 'U'."""
    if row is None:
        return "-"
    if row["status"] == "current":
        return "C"
    if row["status"] == "unavailable":
        return "U"
    return datetime.strptime(row["date"], "%Y-%m-%d").strftime("%d%b%y").upper()

def build_bulletin_soup(rows):
    """Rebuild the two employment tables in the same shape as the official page,
    so the existing table formatting and extraction code works unchanged."""
    cells = {
        (r["chart"], CATEGORY_ALIASES.get(r["category"], r["category"]), r["country"]): r
        for r in rows if r["kind"] == "employment"
    }
    html = ""
    for chart in ("final_action", "dates_for_filing"):
        html += "<table><tr><td><b>Employment-based</b></td>"
        html += "".join(f"<td><b>{label}</b></td>" for _, label in DATASET_COUNTRIES)
        html += "</tr>"
        for code, label in DATASET_CATEGORIES:
            if not any((chart, code, c) in cells for c, _ in DATASET_COUNTRIES):
                continue
            html += f"<tr><td>{label}</td>"
            html += "".join(
                f"<td>{_format_cell(cells.get((chart, code, c)))}</td>"
                for c, _ in DATASET_COUNTRIES
            )
            html += "</tr>"
        html += "</table>"
    return BeautifulSoup(html, "html.parser")

def fetch_records_for_months(months):
    """Employment records for the given 'YYYY-MM' bulletins, from the full dataset.
    Returns {bulletin: records}; months the dataset lacks are left out."""
    wanted = set(months)
    by_bulletin = {}
    for row in fetch_json(ALL_BULLETINS_URL):
        if row["kind"] == "employment" and row["bulletin"] in wanted:
            by_bulletin.setdefault(row["bulletin"], []).append(row)
    result = {}
    for bulletin, rows in by_bulletin.items():
        records = extract_employment_data(build_bulletin_soup(rows))
        if records:
            result[bulletin] = records
    return result

def extract_target_tables(soup):
    tables = []
    for bold in soup.find_all("b"):
        text = bold.get_text()
        if "Employment-" in text:
            table = bold.find_parent("table")
            if table and table not in tables:
                tables.append(table)
    if not tables:
        raise ValueError("Could not find the target tables in the bulletin page.")
    return tables

CATEGORIES = ['1st', '2nd', '3rd']
COUNTRY_COLUMNS = {
    'all_other': 1,
    'china': 2,
    'india': 3,
    'mexico': 4,
    'philippines': 5,
}

def extract_employment_data(soup):
    """Extract employment data for all categories and countries.
    Returns list of {category, country, fad, filing} or None."""
    try:
        tables = extract_target_tables(soup)
    except ValueError:
        return None

    def _get_all_category_values(table):
        results = {}
        for row in table.select("tr"):
            cells = row.find_all(["th", "td"])
            if not cells:
                continue
            first_cell = cells[0].get_text(strip=True).replace('\xa0', ' ')
            cat = None
            for c in CATEGORIES:
                if c in first_cell:
                    cat = c
                    break
            if not cat:
                continue
            results[cat] = {}
            for country, idx in COUNTRY_COLUMNS.items():
                if idx < len(cells):
                    results[cat][country] = cells[idx].get_text(strip=True).replace('\xa0', ' ')
        return results

    fad_data = _get_all_category_values(tables[0]) if tables else {}
    filing_data = _get_all_category_values(tables[1]) if len(tables) > 1 else {}

    records = []
    for cat in CATEGORIES:
        for country in COUNTRY_COLUMNS:
            fad = fad_data.get(cat, {}).get(country)
            filing = filing_data.get(cat, {}).get(country)
            if fad is not None:
                records.append({'category': cat, 'country': country, 'fad': fad, 'filing': filing})
    return records if records else None

def extract_eb2_all_other(soup):
    """Backward-compatible wrapper for EB-2 All Other."""
    records = extract_employment_data(soup)
    if not records:
        return None, None
    for r in records:
        if r['category'] == '2nd' and r['country'] == 'all_other':
            return r['fad'], r['filing']
    return None, None

# Formatting Functions
def format_table_html(table):
    header_style = (
        'style="background-color:#06284c; color:#ffffff; padding:10px 14px;'
        ' font-size:14px; font-weight:600; text-align:left;'
        ' border-bottom:2px solid #0e3d6b; font-variant-numeric:tabular-nums;"'
    )
    highlight_row_style = 'style="background-color:#fff3cd;"'
    odd_row_style = 'style="background-color:#f0f4fa;"'
    even_row_style = 'style="background-color:#ffffff;"'
    cell_style = (
        'style="padding:10px 14px; border-bottom:1px solid #e2e8f0;'
        ' font-size:13px; text-align:left; font-variant-numeric:tabular-nums;"'
    )

    table_html = (
        '<table width="100%" cellspacing="0" cellpadding="0"'
        ' style="border-collapse:collapse; border:1px solid #d1d9e6;'
        ' border-radius:8px; overflow:hidden; font-family:Arial, sans-serif;">'
    )
    for row_index, row in enumerate(table.select("tr"), start=1):
        if row_index == 1:
            row_attr = ""
        elif row_index == 3:
            row_attr = f' class="eb2-row" {highlight_row_style}'
        elif row_index % 2 == 0:
            row_attr = f" {even_row_style}"
        else:
            row_attr = f" {odd_row_style}"
        table_html += f"<tr{row_attr}>"
        for col in row.find_all(["th", "td"]):
            text = col.get_text(separator=' ', strip=True).replace('\xa0', ' ')
            text = _shorten_label(text)
            if row_index == 1:
                table_html += f"<th {header_style}>{text}</th>"
            else:
                table_html += f"<td {cell_style}>{text}</td>"
        table_html += "</tr>"
    table_html += "</table>"
    return table_html

def _shorten_label(text):
    replacements = {
        "All Chargeability Areas Except Those Listed": "All Other",
        "CHINA- mainland born": "China",
        "CHINA-mainland born": "China",
        "Certain Religious Workers": "Religious Workers",
        "Employment- based": "Category",
        "Employment-based": "Category",
    }
    for long, short in replacements.items():
        if text == long:
            return short
    # Shorten 5th preference variants — keywords may be inside or outside parens
    if text.startswith("5th"):
        if "High Unemployment" in text:
            return "5th High Unemp."
        if "Infrastructure" in text:
            return "5th Infrastructure"
        if "Rural" in text:
            return "5th Rural"
        if "Unreserved" in text:
            return "5th Unreserved"
    return text

def format_message(matched_link, bulletin_month, bulletin_year, final_action_html, filing_dates_html):
    link_style = 'style="color:#2563eb; text-decoration:none;"'
    section_title_style = (
        'style="font-size:15px; font-weight:600; color:#334155;'
        ' margin:24px 0 12px 0; padding:0;"'
    )

    header = (
        f'<h2 style="font-size:22px; color:#06284c; margin:0 0 8px 0;">'
        f'📢 Visa Bulletin for {bulletin_month} {bulletin_year}</h2>'
        f'<p style="margin:0 0 20px 0;">'
        f'🔗 <a href="{matched_link}" target="_blank" {link_style}>'
        f'View Official Bulletin</a></p>'
    )

    msg = header
    msg += f'<h3 {section_title_style}>📄 Final Action Dates</h3>'
    msg += final_action_html
    if filing_dates_html:
        msg += f'<h3 {section_title_style}>📄 Dates for Filing</h3>'
        msg += filing_dates_html
    return msg

def append_last_updated_time(msg):
    from zoneinfo import ZoneInfo
    utc_iso = datetime.now(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")

    msg += f"""
    <div id="last-updated-wrap" data-utc="{utc_iso}" style="margin-top:24px; display:flex; flex-direction:column; align-items:center;">
        <canvas id="update-clock" width="64" height="64"></canvas>
        <div id="update-minutes" style="font-size:12px; color:#64748b; margin-top:4px; font-variant-numeric:tabular-nums;"></div>
    </div>
    """
    return msg

# Main Function
def run_check(return_month=False, return_eb2=False):
    try:
        # Step 1: Fetch the latest bulletin from the dataset
        latest = fetch_json(LATEST_URL)
        bulletin = latest["bulletin"]  # "YYYY-MM"
        year, month = bulletin.split("-")
        bulletin_month, bulletin_year = MONTH_NAMES[int(month) - 1], year
        matched_link = official_bulletin_url(bulletin)

        # Step 2: Rebuild the employment tables
        bulletin_soup = build_bulletin_soup(latest["rows"])
        tables = extract_target_tables(bulletin_soup)

        # Step 3: Format the tables and message
        final_action_html = format_table_html(tables[0])
        filing_dates_html = format_table_html(tables[1]) if len(tables) > 1 else ""
        msg = format_message(matched_link, bulletin_month, bulletin_year, final_action_html, filing_dates_html)
        msg = append_last_updated_time(msg)

        if return_month and return_eb2:
            records = extract_employment_data(bulletin_soup)
            return msg, f"{bulletin_year}-{bulletin_month}", records, matched_link
        if return_month:
            return msg, f"{bulletin_year}-{bulletin_month}"
        return msg
    except Exception as e:
        error_msg = f"<p>❌ An error occurred: {str(e)}</p>"
        if return_month and return_eb2:
            return error_msg, "", None, None
        if return_month:
            return error_msg, ""
        return error_msg
