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

# --- Columns added by gtm/enrich.py (vendor /lookup) -------------------------
# Vendor values get their own columns; merge decides later which value wins.
LOOKUP_STATUS = "lookup_status"    # ok / not_found / invalid_domain / moved_again / failed / no_domain_found
MOVED_TO = "moved_to"              # new domain when the vendor answered "moved"
VENDOR_ID = "vendor_id"            # e.g. cmp_00259; needed for the people endpoint
VENDOR_NAME = "vendor_name"
VENDOR_DOMAIN = "vendor_domain"
VENDOR_COUNTRY = "vendor_country"
VENDOR_CITY = "vendor_city"
VENDOR_EMPLOYEES = "vendor_employees"
VENDOR_INDUSTRY = "vendor_industry"
VENDOR_FOUNDED = "vendor_founded"
VENDOR_CERTIFICATIONS = "vendor_certifications"   # "; "-joined, e.g. "ISO 27001; TISAX"
VENDOR_FUNDING_MONTHS = "vendor_funding_months_ago"
VENDOR_FUNDING_EUR = "vendor_funding_eur"
VENDOR_LOGO_URL = "vendor_logo_url"
VENDOR_OPEN_ROLES = "vendor_open_roles"           # "; "-joined job titles

# --- Columns added by gtm/merge.py ---------------------------------------------
# merge overwrites company_name, domain, country_code, city, employees_min/max and
# industry_group with the best value; the CSV value is kept in "<field>_csv" first.
INDUSTRY = "industry"                  # final industry label (vendor or CSV)
NAME_SOURCE = "name_source"            # vendor / csv
COUNTRY_SOURCE = "country_source"      # vendor / csv / tld / unknown
CITY_SOURCE = "city_source"            # vendor / csv / unknown
EMPLOYEES_SOURCE = "employees_source"  # vendor / csv / unknown
INDUSTRY_SOURCE = "industry_source"    # vendor / csv / unknown
MERGED_FIELDS = [COMPANY_NAME, DOMAIN, COUNTRY_CODE, CITY, EMPLOYEES_MIN, EMPLOYEES_MAX, INDUSTRY_GROUP]

# --- Columns added by gtm/score.py ---------------------------------------------
SCORE = "score"                    # total points
SCORE_DETAIL = "score_detail"      # every component, e.g. "tech +25; funding +20"
SIGNALS = "signals"                # e.g. "funding; security hiring; no TISAX"
SIGNAL_COUNT = "signal_count"
REASON = "reason"                  # plain-words reason for the BDR
FLAGS = "flags"                    # things the BDR should know or check
LIKELY_NEED = "likely_need"        # e.g. "TISAX (likely AL2)" or "ISO 27001"
PRIORITY = "priority"              # A / B / C from score bands
RANK = "rank"                      # 1 = contact first; blank for excluded companies

# --- Columns added by gtm/contacts.py ------------------------------------------
ACCOUNT_STATUS = "account_status"  # assigned (this week) / no_contact / backlog
CONTACT_COUNT = "contact_count"
CONTACTS_CHECKED = "contacts_checked"  # True = the vendor's people were read this run (export
                                       # marks contacts that are no longer picked as inactive)
# Contact table (one row per person; joins to accounts on company_id)
PERSON_ID = "person_id"            # vendor person id, e.g. cmp_09001_p03 (stable key for the upsert)
FIRST_NAME = "first_name"
LAST_NAME = "last_name"
TITLE = "title"
PERSONA = "persona"                # exec / tech / it / security / quality
EMAIL = "email"
EMAIL_STATUS = "email_status"      # verified / catch_all / unknown
LINKEDIN_URL = "linkedin_url"
PHONE = "phone"                    # always blank: the vendor has no phone field (README gap)
LAST_VERIFIED_DAYS = "last_verified_days_ago"
CONTACT_RANK = "contact_rank"      # 1 = contact first at this company

# --- Columns added by the optional AI layer (gtm/ai_*.py, only with --ai) --------
# RULE (CLAUDE.md): every AI value lives in its own column with a source and a
# confidence (0-1); plain-code and vendor values always win.
DOMAIN_CONFIDENCE = "domain_confidence"        # Claude's confidence in a domain the vendor then confirmed
AI_INDUSTRY_GROUP = "ai_industry_group"        # tech / tech_near / not_fit / unknown, from name + label only
INDUSTRY_CONFIDENCE = "industry_confidence"    # used by merge.py only if >= ai.min_confidence
TALKING_POINTS = "talking_points"              # 2-3 BDR bullets, " | "-joined, each checked by code
WEB_FINDINGS = "web_findings"                  # sourced web facts: "signal: value (url, conf)"; "; "-joined
WEB_CHECKED_AT = "web_checked_at"              # date of the web check
