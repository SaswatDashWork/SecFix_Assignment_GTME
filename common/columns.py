"""Column names used by more than one pipeline step, written once here.

Every step imports these constants instead of typing "domain" by hand, so a
rename is one edit and a typo is an ImportError instead of a silent bug.
Each later step adds the columns it creates.
"""

# --- Raw columns in data/companies.csv (checked with `head -1`) ------------
RAW_NAME = "Company Name"
RAW_WEBSITE = "Website"
RAW_COUNTRY = "Country"
RAW_CITY = "City"
RAW_EMPLOYEES = "Employees"
RAW_INDUSTRY = "Industry"
RAW_SOURCE = "Source"
RAW_NOTES = "Notes"

# --- Columns added by gtm/clean.py ------------------------------------------
SOURCE_ROW = "source_row"          # line number in the CSV (header = line 1)
COMPANY_NAME = "company_name"
NAME_KEY = "name_key"              # name without legal form, for matching
DOMAIN = "domain"
LINKEDIN_SLUG = "linkedin_slug"    # used later to guess a domain
COUNTRY_CODE = "country_code"
CITY = "city"
EMPLOYEES_MIN = "employees_min"
EMPLOYEES_MAX = "employees_max"
INDUSTRY_RAW = "industry_raw"
INDUSTRY_GROUP = "industry_group"  # tech / tech_near / not_fit / unknown
SOURCE = "source"
NOTES = "notes"
WEBSITE_RAW = "website_raw"
COUNTRY_RAW = "country_raw"
EMPLOYEES_RAW = "employees_raw"

# --- Columns added by gtm/dedupe.py ------------------------------------------
COMPANY_ID = "company_id"          # stable ID: same company -> same ID every week
DEDUPE_KEY = "dedupe_key"          # what rows were grouped on (domain or name+city)
DOMAIN_SOURCE = "domain_source"    # where the domain came from: csv / twin
SOURCE_ROWS = "source_rows"        # CSV line numbers merged into this company
ROW_COUNT = "row_count"            # how many CSV rows were merged
ALL_NAME_KEYS = "all_name_keys"    # every name_key of the merged rows, "|"-joined (for exclusion)

# --- Columns added by gtm/exclude.py -----------------------------------------
EXCLUDE_REASON = "exclude_reason"  # plain-words reason; blank = still in the pipeline
EXCLUDE_STAGE = "exclude_stage"    # "csv" (before the API) or "vendor" (after lookup)
