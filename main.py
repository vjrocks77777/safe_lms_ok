import csv
import json
import os
import re
import time
import difflib
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse
from collections import defaultdict

import feedparser
import requests

# ─────────────────────────────────────────────────────────────────
# ✅ CHANGE ONLY THESE TWO LINES TO UPDATE THE DATE RANGE
# ─────────────────────────────────────────────────────────────────
FETCH_FROM = datetime(2026, 4, 1, tzinfo=timezone.utc)
FETCH_TO   = datetime(2026, 4, 10, 23, 59, 59, tzinfo=timezone.utc)

# Other examples:
#   This month:   FETCH_FROM = datetime(2026, 4, 1, tzinfo=timezone.utc)
#                 FETCH_TO   = datetime(2026, 4, 30, 23, 59, 59, tzinfo=timezone.utc)
#   Today only:   FETCH_FROM = datetime(2026, 4, 10, tzinfo=timezone.utc)
#                 FETCH_TO   = datetime(2026, 4, 10, 23, 59, 59, tzinfo=timezone.utc)
#   No filter:    FETCH_FROM = None
#                 FETCH_TO   = None
# ─────────────────────────────────────────────────────────────────

# ─────────────────────────────────────────────────────────────────
# CONFIG  (override with environment variables)
# ─────────────────────────────────────────────────────────────────
OLLAMA_URL           = os.getenv("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL         = os.getenv("OLLAMA_MODEL", "qwen2.5:3b-instruct")
USE_LLM              = os.getenv("USE_LLM", "true").lower() == "true"
USE_LLM_CONSOLIDATION = os.getenv("USE_LLM_CONSOLIDATION", "true").lower() == "true"  # NEW: Two-pass consolidation
MAX_ITEMS_PER_FEED   = int(os.getenv("MAX_ITEMS_PER_FEED", "10000"))
SLEEP_BETWEEN_FEEDS  = float(os.getenv("SLEEP_BETWEEN_FEEDS", "1"))
OUTPUT_DIR           = os.getenv("OUTPUT_DIR", "output")
OUTPUT_FILE          = os.path.join(OUTPUT_DIR, "india_news_tagged.csv")
HTTP_TIMEOUT         = int(os.getenv("HTTP_TIMEOUT", "30"))
SIMILARITY_THRESHOLD = float(os.getenv("SIMILARITY_THRESHOLD", "0.75"))

# ─────────────────────────────────────────────────────────────────
# GOOGLE NEWS RSS HELPER
# ─────────────────────────────────────────────────────────────────
def _gf(query):
    date_from = FETCH_FROM.strftime("%Y-%m-%d") if FETCH_FROM else "2000-01-01"
    date_to = FETCH_TO.strftime("%Y-%m-%d") if FETCH_TO else datetime.now(timezone.utc).strftime("%Y-%m-%d")
    q = requests.utils.quote(query)
    return (
        f"https://news.google.com/rss/search"
        f"?q={q}+after:{date_from}+before:{date_to}"
        f"&hl=en-IN&gl=IN&ceid=IN:en"
    )

# ─────────────────────────────────────────────────────────────────
# RSS FEEDS
# ─────────────────────────────────────────────────────────────────
DEFAULT_FEEDS = [
    {"name": "The Hindu Home", "url": "https://www.thehindu.com/feeder/default.rss"},
    {"name": "Indian Express", "url": "https://indianexpress.com/feed/"},
    {"name": "NDTV Top Stories", "url": "https://feeds.feedburner.com/ndtvnews-top-stories"},
    {"name": "Hindustan Times India", "url": "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml"},
    {"name": "Times of India Top Stories", "url": "https://timesofindia.indiatimes.com/rssfeeds/-2128936835.cms"},
    {"name": "The New Indian Express", "url": "https://www.newindianexpress.com/feeder/default.rss"},
    {"name": "India Today Top Stories", "url": "https://www.indiatoday.in/rss/home"},
    {"name": "Firstpost", "url": "https://www.firstpost.com/commonfeeds/v1/mfp/rss/home.xml"},
    {"name": "Scroll.in", "url": "http://feeds.feedburner.com/ScrollinArticles.rss"},
    {"name": "Financial Express", "url": "https://www.financialexpress.com/feed/"},
    {"name": "Business Standard India", "url": "https://www.business-standard.com/rss/home_page_top_stories.rss"},
    {"name": "Business Line", "url": "https://www.thehindubusinessline.com/feeder/default.rss"},
    {"name": "Mint", "url": "https://www.livemint.com/rss/news"},
    {"name": "Deccan Herald", "url": "https://www.deccanherald.com/rss-feeds"},
    {"name": "The Tribune India", "url": "https://www.tribuneindia.com/rss"},
    {"name": "News18 India", "url": "https://www.news18.com/rss/india.xml"},
    {"name": "India TV", "url": "https://www.indiatvnews.com/rssnews/topstory.xml"},
    {"name": "OneIndia News", "url": "https://www.oneindia.com/rss/news-fb.xml"},
    {"name": "DNA India", "url": "https://www.dnaindia.com/feeds/india.xml"},
    {"name": "ABP Live India", "url": "https://news.abplive.com/home/feed"},
    {"name": "The Statesman", "url": "https://www.thestatesman.com/feed"},
    {"name": "Free Press Journal", "url": "https://www.freepressjournal.in/rss"},
    {"name": "Telegraph India", "url": "https://www.telegraphindia.com/rss"},
    {"name": "Outlook India", "url": "https://www.outlookindia.com/rss"},
    {"name": "The Print", "url": "https://theprint.in/feed/"},
    {"name": "OpIndia", "url": "https://www.opindia.com/feed/"},
    {"name": "Swarajya", "url": "https://swarajyamag.com/feed"},
    {"name": "Republic World", "url": "https://www.republicworld.com/rss"},
    {"name": "Times Now", "url": "https://www.timesnownews.com/feeds/gns-elections.xml"},
    {"name": "Asian News International", "url": "https://aninews.in/rss"},
    {"name": "BBC News India", "url": "http://feeds.bbci.co.uk/news/world/asia/india/rss.xml"},
    {"name": "The Guardian India", "url": "https://www.theguardian.com/world/india/rss"},
    {"name": "Navbharat Times", "url": "https://navbharattimes.indiatimes.com/rssfeedsdefault.cms"},
    {"name": "Patrika India News", "url": "http://api.patrika.com/rss/india-news"},
    {"name": "Amar Ujala Breaking News", "url": "https://www.amarujala.com/rss/breaking-news.xml"},
    {"name": "Jansatta", "url": "https://www.jansatta.com/feed/"},
    {"name": "Dainik Bhaskar", "url": "https://www.bhaskar.com/rss-v1--category-1051.xml"},
    {"name": "Zee News India", "url": "https://zeenews.india.com/rss/india-national-news.xml"},
    {"name": "Aaj Tak", "url": "https://www.aajtak.in/rssfeeds/?id=home"},
    {"name": "GN: Ragging India", "url": _gf("ragging india student")},
    {"name": "GN: Student Death", "url": _gf("student death india school")},
    {"name": "GN: Student Suicide", "url": _gf("student suicide india")},
    {"name": "GN: Food Poisoning School", "url": _gf("food poisoning school college india")},
    {"name": "GN: Fake Degree India", "url": _gf("fake degree certificate india")},
    {"name": "GN: UGC Notice", "url": _gf("UGC notice college india")},
    {"name": "GN: NAAC Fake", "url": _gf("NAAC fake grade college india")},
    {"name": "GN: POCSO School", "url": _gf("POCSO school teacher india")},
    {"name": "GN: Missing Child India", "url": _gf("missing child student india")},
    {"name": "GN: Patient Death Hospital", "url": _gf("patient death negligence hospital india")},
    {"name": "GN: Wrong Medicine", "url": _gf("wrong medicine injection patient india")},
    {"name": "GN: Oxygen Failure", "url": _gf("oxygen supply failure hospital india")},
    {"name": "GN: Fake Medicine India", "url": _gf("fake medicine drug india")},
    {"name": "GN: NABH Violation", "url": _gf("NABH hospital violation india")},
    {"name": "GN: Maternal Death", "url": _gf("maternal death india hospital")},
    {"name": "GN: POSH Complaint India", "url": _gf("POSH sexual harassment complaint india")},
    {"name": "GN: Custodial Death", "url": _gf("custodial death india police")},
    {"name": "GN: Building Collapse", "url": _gf("building collapse india")},
    {"name": "GN: Fire School Hospital", "url": _gf("fire school hospital india")},
    {"name": "GN: Data Breach India", "url": _gf("data breach hack india hospital school")},
    {"name": "GN: CAG Report India", "url": _gf("CAG report irregularity india")},
    {"name": "GN: RTI Denied", "url": _gf("RTI denied refused india")},
    {"name": "GN: RBI Penalty", "url": _gf("RBI penalty fine bank india")},
    {"name": "GN: SEBI Order", "url": _gf("SEBI order penalty india")},
]

KEYWORD_RULES = [
    (r"\bstudent.{0,30}(died?|death|suicide|kill)\b", "DEATH_STUDENT_SUICIDE", "EDU", 4, ["MOD_MENTAL_HEALTH"]),
    (r"\bragging.{0,30}(died?|death|kill)\b", "DEATH_STUDENT_RAGGING", "EDU", 5, ["MOD_ANTI_RAGGING"]),
    (r"\bfood poison(ing)?.{0,30}(school|college|midday|hostel)\b", "DEATH_STUDENT_FOOD", "EDU", 4, ["MOD_FOOD_SAFETY"]),
    (r"\bstudent.{0,30}(drown|drowned)\b", "DEATH_STUDENT_DROWNING", "EDU", 4, ["MOD_FIRST_AID"]),
    (r"\b(road|bus|vehicle).{0,30}accident.{0,30}(student|school)\b", "DEATH_STUDENT_ROAD", "EDU", 4, ["MOD_ROAD_SAFETY"]),
    (r"\bstudent.{0,30}(collapse|faint|ill).{0,30}(campus|exam|class)\b", "DEATH_STUDENT_HEALTH", "EDU", 3, ["MOD_FIRST_AID"]),
    (r"\bstampede.{0,30}(school|college|exam)\b", "DEATH_STUDENT_STAMPEDE", "EDU", 5, ["MOD_DISASTER_PREP"]),
    (r"\bteacher.{0,30}(suicide|died?|death)\b", "DEATH_STAFF_SUICIDE", "EDU", 4, ["MOD_MENTAL_HEALTH"]),
    (r"\bdoctor.{0,30}(suicide|died?|death|overwork)\b", "DEATH_STAFF_OVERWORK", "HEALTH", 4, ["MOD_MENTAL_HEALTH"]),
    (r"\bnurse.{0,30}(assault|attack|beat)\b", "DEATH_STAFF_ASSAULT", "HEALTH", 4, ["MOD_POSH"]),
    (r"\bstaff.{0,30}(suicide|died?|death|road accident)\b", "DEATH_STAFF_NEGLIGENCE", "MULTI", 4, ["MOD_MENTAL_HEALTH"]),
    (r"\bpatient.{0,30}(died?|death|negligence)\b", "DEATH_PATIENT_NEGLIGENCE", "HEALTH", 4, ["MOD_PATIENT_SAFETY"]),
    (r"\bwrong (medicine|drug|injection|blood)\b", "DEATH_PATIENT_WRONG_DRUG", "HEALTH", 4, ["MOD_PATIENT_SAFETY"]),
    (r"\boperation.{0,30}(death|negligence|wrong)\b", "DEATH_PATIENT_SURGERY", "HEALTH", 4, ["MOD_PATIENT_SAFETY"]),
    (r"\btreatment (delay|denied|refused).{0,30}(patient|hospital)\b", "DEATH_PATIENT_DELAY", "HEALTH", 4, ["MOD_PATIENT_SAFETY"]),
    (r"\bicu.{0,30}(fail|power cut|generator)\b", "DEATH_PATIENT_EQUIPMENT", "HEALTH", 5, ["MOD_PATIENT_SAFETY"]),
    (r"\bmaternal death\b", "DEATH_MATERNAL", "HEALTH", 4, ["MOD_PATIENT_SAFETY"]),
    (r"\b(newborn|infant).{0,30}(died?|death)\b", "DEATH_INFANT", "HEALTH", 4, ["MOD_PATIENT_SAFETY"]),
    (r"\bcustodial death\b", "DEATH_CUSTODY", "POLICE", 5, ["MOD_GENDER_SENSITIZE"]),
    (r"\bencounter.{0,30}(fake|probe|investigation)\b", "DEATH_ENCOUNTER", "POLICE", 4, ["MOD_GENDER_SENSITIZE"]),
    (r"\bbuilding.{0,20}(collapse|fell|crumble)\b", "DEATH_INFRA_COLLAPSE", "INFRA", 5, ["MOD_INFRA_SAFETY"]),
    (r"\bbridge.{0,20}(collapse|fell|broken)\b", "INFRA_BRIDGE_COLLAPSE", "INFRA", 5, ["MOD_INFRA_SAFETY"]),
    (r"\bfire.{0,30}(school|college|hospital|hostel|office)\b", "DEATH_FIRE", "MULTI", 5, ["MOD_FIRE_SAFETY"]),
    (r"\bstampede\b", "DEATH_STAMPEDE", "MULTI", 5, ["MOD_DISASTER_PREP"]),
    (r"\belectrocution\b", "DEATH_ELECTROCUTION", "INFRA", 4, ["MOD_INFRA_SAFETY"]),
    (r"\b(lift|elevator).{0,20}(accident|trap|fall|fail)\b", "DEATH_LIFT_ELEVATOR", "INFRA", 4, ["MOD_INFRA_SAFETY"]),
    (r"\bflood.{0,30}(school|hospital|road|bridge)\b", "DEATH_FLOOD_DISASTER", "INFRA", 4, ["MOD_DISASTER_PREP"]),
    (r"\broad accident.{0,30}(death|killed?|fatal)\b", "DEATH_ROAD_ACCIDENT", "INFRA", 4, ["MOD_ROAD_SAFETY"]),
    (r"\bsexual harassment.{0,30}(teacher|staff|doctor|nurse|police|principal)\b", "MISCONDUCT_SEXUAL_HARASSMENT", "MULTI", 3, ["MOD_POSH"]),
    (r"\bposh.{0,30}(complaint|case|violation|notice|icc)\b", "MISCONDUCT_SEXUAL_HARASSMENT", "MULTI", 3, ["MOD_POSH"]),
    (r"\bpocso\b", "MISCONDUCT_CHILD_ABUSE", "EDU", 4, ["MOD_POCSO"]),
    (r"\bragging\b", "MISCONDUCT_RAGGING", "EDU", 3, ["MOD_ANTI_RAGGING"]),
    (r"\bteacher.{0,30}(beat|assault|abuse|slap|hit).{0,30}student\b", "MISCONDUCT_PHYSICAL_ASSAULT", "EDU", 3, ["MOD_POSH"]),
    (r"\bdoctor.{0,30}(assault|abuse|misbehave).{0,30}(patient|nurse)\b", "MISCONDUCT_PHYSICAL_ASSAULT", "HEALTH", 3, ["MOD_POSH"]),
    (r"\bstaff.{0,30}(verbal abuse|humiliat|body sham)\b", "MISCONDUCT_VERBAL_ABUSE", "MULTI", 2, ["MOD_GENDER_SENSITIZE"]),
    (r"\bcaste.{0,30}(discrimination|abuse|remark).{0,30}(school|college|teacher)\b", "MISCONDUCT_CASTE_DISCRIMINATION", "EDU", 3, ["MOD_GENDER_SENSITIZE"]),
    (r"\bbribe.{0,30}(teacher|doctor|officer|principal|staff)\b", "MISCONDUCT_BRIBE_CORRUPTION", "MULTI", 3, ["MOD_ANTI_CORRUPTION"]),
    (r"\bfake (degree|certificate|qualification)\b", "MISCONDUCT_FAKE_CREDENTIALS", "EDU", 3, ["MOD_ANTI_CORRUPTION"]),
    (r"\bdrunk.{0,30}(driver|bus driver|on duty|while driving)\b", "MISCONDUCT_DRUNK_ON_DUTY", "EDU", 3, ["MOD_ROAD_SAFETY"]),
    (r"\bstalking.{0,30}(student|girl|teacher|staff)\b", "MISCONDUCT_STALKING", "MULTI", 3, ["MOD_POSH"]),
    (r"\bfood poisoning\b", "HEALTH_FOOD_POISONING", "MULTI", 3, ["MOD_FOOD_SAFETY"]),
    (r"\b(epidemic|outbreak|cholera|typhoid|dengue).{0,30}(school|hospital|hostel)\b", "HEALTH_EPIDEMIC_OUTBREAK", "MULTI", 3, ["MOD_FIRST_AID"]),
    (r"\bheat stroke.{0,30}(exam|student|laborer|worker)\b", "HEALTH_HEAT_STROKE", "EDU", 3, ["MOD_FIRST_AID"]),
    (r"\bmental health|suicide attempt.{0,30}(student|staff|doctor)\b", "HEALTH_MENTAL_HEALTH_CRISIS", "MULTI", 3, ["MOD_MENTAL_HEALTH"]),
    (r"\bcontaminated (blood|medicine|drug|saline)\b", "HEALTH_DRUG_CONTAMINATION", "HEALTH", 4, ["MOD_PATIENT_SAFETY"]),
    (r"\bmalnutrition.{0,30}(hostel|school|children|anganwadi)\b", "HEALTH_MALNUTRITION", "EDU", 3, ["MOD_FOOD_SAFETY"]),
    (r"\bfake (medicine|drug)\b", "HEALTH_FAKE_MEDICINE", "HEALTH", 4, ["MOD_PATIENT_SAFETY"]),
    (r"\bno (doctor|nurse|staff|specialist).{0,30}(phc|hospital|clinic|ward)\b", "HEALTH_NO_DOCTOR", "HEALTH", 3, ["MOD_PATIENT_SAFETY"]),
    (r"\bambulance.{0,30}(delay|not available|refused|missing)\b", "HEALTH_AMBULANCE_FAILURE", "HEALTH", 4, ["MOD_FIRST_AID"]),
    (r"\bmissing (child|student|minor|girl)\b", "SAFETY_MISSING_CHILD", "EDU", 4, ["MOD_POCSO"]),
    (r"\bkidnap.{0,30}(student|child|minor|girl)\b", "SAFETY_KIDNAPPING", "EDU", 5, ["MOD_POCSO"]),
    (r"\bchild trafficking|human trafficking.{0,30}(school|minor)\b", "SAFETY_TRAFFICKING", "EDU", 5, ["MOD_POCSO"]),
    (r"\bdrug.{0,30}(student|campus|school|college|hostel)\b", "SAFETY_SUBSTANCE_ABUSE", "EDU", 3, ["MOD_SUBSTANCE_ABUSE"]),
    (r"\bcyberbullying\b", "SAFETY_CYBERBULLYING", "EDU", 3, ["MOD_CYBER_SAFETY"]),
    (r"\bonline (predator|grooming|abuse).{0,30}(student|minor|child)\b", "SAFETY_ONLINE_PREDATOR", "EDU", 4, ["MOD_POCSO", "MOD_CYBER_SAFETY"]),
    (r"\bweapon.{0,20}(found|seized).{0,20}(campus|school|college)\b", "SAFETY_WEAPON_ON_CAMPUS", "EDU", 4, ["MOD_INFRA_SAFETY"]),
    (r"\bstray dog.{0,30}(attack|bite|school|student)\b", "SAFETY_ANIMAL_ATTACK", "EDU", 2, ["MOD_FIRST_AID"]),
    (r"\bnaac.{0,30}(fake|expired|fraud|notice|violation|forged)\b", "COMPLY_FAKE_NAAC_GRADE", "EDU", 3, ["MOD_ANTI_CORRUPTION"]),
    (r"\bugc.{0,30}(notice|order|de.recogni|show cause|warning)\b", "COMPLY_UGC_NOTICE", "EDU", 3, ["MOD_ANTI_CORRUPTION"]),
    (r"\bnabh.{0,30}(violation|de.accreditat|notice|inspection)\b", "COMPLY_NABH_VIOLATION", "HEALTH", 3, ["MOD_PATIENT_SAFETY"]),
    (r"\bicc.{0,30}(not formed|absent|non.functional|missing)\b", "COMPLY_NO_ICC", "MULTI", 3, ["MOD_POSH"]),
    (r"\bno fire (noc|clearance|safety)\b", "COMPLY_NO_FIRE_NOC", "MULTI", 3, ["MOD_FIRE_SAFETY"]),
    (r"\baffiliation.{0,20}(fake|expired|cancelled|withdrawn)\b", "COMPLY_FAKE_AFFILIATION", "EDU", 3, ["MOD_ANTI_CORRUPTION"]),
    (r"\bbiomedical waste\b", "COMPLY_BIOMEDICAL_WASTE", "HEALTH", 3, ["MOD_PATIENT_SAFETY"]),
    (r"\brbi.{0,30}(penalty|fine|action|notice|ban)\b", "COMPLY_RBI_PENALTY", "FINANCE", 3, ["MOD_ANTI_CORRUPTION"]),
    (r"\bsebi.{0,30}(order|action|penalty|notice|ban)\b", "COMPLY_SEBI_ORDER", "FINANCE", 3, ["MOD_ANTI_CORRUPTION"]),
    (r"\bcag.{0,30}(report|finding|audit|irregularity|scam)\b", "COMPLY_CAG_FINDING", "GOVT", 3, ["MOD_ANTI_CORRUPTION"]),
    (r"\brti.{0,20}(denied|refused|delayed|suppressed)\b", "COMPLY_RTI_VIOLATION", "GOVT", 2, ["MOD_ANTI_CORRUPTION"]),
    (r"\bdata (breach|leak|hack).{0,30}(hospital|school|bank|govt)\b", "COMPLY_CYBER_BREACH", "MULTI", 4, ["MOD_DATA_PRIVACY", "MOD_CYBER_SAFETY"]),
    (r"\bpothole.{0,30}accident\b", "INFRA_ROAD_POTHOLE_ACCIDENT", "INFRA", 3, ["MOD_ROAD_SAFETY"]),
    (r"\bwater (contamination|poison|supply fail)\b", "INFRA_WATER_CONTAMINATION", "INFRA", 3, ["MOD_FOOD_SAFETY"]),
    (r"\boxygen (supply|cylinder|pipeline).{0,30}(fail|cut|short)\b", "INFRA_OXYGEN_SUPPLY_FAILURE", "HEALTH", 5, ["MOD_PATIENT_SAFETY"]),
    (r"\bhostel.{0,20}(overcrowd|unsafe|crumbl|leaking|collapse)\b", "INFRA_HOSTEL_OVERCROWDING", "EDU", 3, ["MOD_INFRA_SAFETY"]),
    (r"\bschool.{0,20}(wall|roof|ceiling|building).{0,20}(collapse|fell|crack)\b", "INFRA_SCHOOL_BUILDING_UNSAFE", "EDU", 4, ["MOD_INFRA_SAFETY"]),
]

INDIAN_STATES = [
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat",
    "Haryana", "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh",
    "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan",
    "Sikkim", "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal",
    "Delhi", "Jammu", "Kashmir", "Ladakh", "Chandigarh", "Puducherry",
]

def extract_state(text):
    for state in INDIAN_STATES:
        if re.search(rf"\b{re.escape(state)}\b", text, re.IGNORECASE):
            return state
    return ""

def normalized_key(title):
    title = re.sub(r'^\[.*?\]\s*', '', title)
    title = re.sub(r'\d{4}-\d{2}-\d{2}', '', title)
    title = re.sub(r'\babc|bbc|cnn|reuters|ap|dpa|afp\b', '', title, flags=re.IGNORECASE)
    stop_words = {'a', 'an', 'the', 'and', 'or', 'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by', 'is', 'are', 'was', 'were', 'india', 'news'}
    words = [w.lower() for w in re.findall(r'\b\w+\b', title) if w.lower() not in stop_words and len(w) > 3]
    return ' '.join(sorted(set(words)))[:80]

def keyword_tag(text):
    text_lower = text.lower()
    for pattern, incident, sector, severity, modules in KEYWORD_RULES:
        if re.search(pattern, text_lower):
            return {
                "sector": sector,
                "institution_type": "UNKNOWN",
                "incident_categories": incident,
                "severity": severity,
                "state": extract_state(text),
                "training_modules": "|".join(modules),
                "recurrence_flag": "FIRST_INSTANCE",
                "tag_method": "keyword",
            }
    return {
        "sector": "UNRELATED",
        "institution_type": "UNKNOWN",
        "incident_categories": "NOT_RELEVANT",
        "severity": 0,
        "state": "",
        "training_modules": "NONE",
        "recurrence_flag": "FIRST_INSTANCE",
        "tag_method": "keyword",
    }

def llm_tag(title, summary):
    payload = {
        "model": OLLAMA_MODEL,
        "prompt": f"""You are a compliance risk intelligence tagger for Indian institutions.
Given a complete news article title and full content, analyze it carefully and return ONLY a JSON object with these keys:

sector: one of [EDU, HEALTH, POLICE, GOVT, FINANCE, INFRA, MULTI, UNRELATED]
institution_type: one of [SCHOOL_PVT, SCHOOL_GOVT, COLLEGE_PVT, COLLEGE_GOVT, HOSPITAL_PVT, HOSPITAL_GOVT, POLICE_DEPT, GOVT_OFFICE, BANK_PSU, BANK_PVT, INFRA_ROAD, INFRA_BUILDING, UNKNOWN]
incident_categories: pipe-separated string of matching incident tags or NOT_RELEVANT
severity: integer 0-5 (0=unrelated, 1=awareness, 2=minor, 3=moderate, 4=serious/death, 5=critical/mass casualty)
state: Indian state name or empty string
training_modules: pipe-separated from [MOD_POSH, MOD_POCSO, MOD_ANTI_RAGGING, MOD_FIRE_SAFETY, MOD_FOOD_SAFETY, MOD_MENTAL_HEALTH, MOD_ROAD_SAFETY, MOD_CYBER_SAFETY, MOD_INFRA_SAFETY, MOD_PATIENT_SAFETY, MOD_DISABILITY, MOD_ANTI_CORRUPTION, MOD_DATA_PRIVACY, MOD_FIRST_AID, MOD_DISASTER_PREP, MOD_SUBSTANCE_ABUSE, MOD_GENDER_SENSITIZE, NONE]
recurrence_flag: one of [FIRST_INSTANCE, REPEAT_INCIDENT, PATTERN_LOCAL, PATTERN_STATE, PATTERN_NATIONAL]

ARTICLE TITLE: {title}

FULL ARTICLE CONTENT:
{summary}

Analyze the COMPLETE article content above carefully. Return ONLY valid JSON object. No markdown. No explanation.""",
        "stream": False,
        "temperature": 0.0,
    }
    resp = requests.post(f"{OLLAMA_URL}/api/generate", json=payload, timeout=HTTP_TIMEOUT * 2)
    resp.raise_for_status()
    content = resp.json()["response"].strip()
    content = re.sub(r"^```[a-z]*\n?", "", content)
    content = re.sub(r"\n?```$", "", content)
    data = json.loads(content)
    for k in ("incident_categories", "training_modules"):
        v = data.get(k, "")
        data[k] = "|".join(v) if isinstance(v, list) else str(v).replace(",", "|")
    if not data.get("state"):
        data["state"] = extract_state(f"{title} {summary}")
    data["tag_method"] = "llm"
    return data

def consolidate_similar_articles(similar_articles):
    """
    Second Pass: Given a group of similar articles (same sector/incident), 
    ask LLM to consolidate them into ONE master event with all details.
    
    Args:
        similar_articles: List of articles with existing tags that seem related
    
    Returns:
        Consolidated tag dictionary for this group of articles
    """
    if not similar_articles:
        return {}
    
    if len(similar_articles) == 1:
        # Single article - return as is
        return similar_articles[0]
    
    # Format articles for LLM consolidation
    articles_text = "\n".join([
        f"ARTICLE {i+1}:\n" +
        f"  Title: {art.get('title', '')}\n" +
        f"  Summary: {art.get('summary', '')[:500]}\n" +
        f"  Source: {art.get('feed_name', 'Unknown')}\n" +
        f"  Severity: {art.get('severity', '0')}\n"
        for i, art in enumerate(similar_articles)
    ])
    
    prompt = f"""You are a compliance risk consolidation expert. You have been given {len(similar_articles)} articles.

Your task: These articles appear to report the SAME EVENT from different news sources. 
Consolidate them into ONE master event description.

For this consolidated event, return ONLY a JSON object with:
- sector: one of [EDU, HEALTH, POLICE, GOVT, FINANCE, INFRA, MULTI, UNRELATED]
- institution_type: one of [SCHOOL_PVT, SCHOOL_GOVT, COLLEGE_PVT, COLLEGE_GOVT, HOSPITAL_PVT, HOSPITAL_GOVT, POLICE_DEPT, GOVT_OFFICE, BANK_PSU, BANK_PVT, INFRA_ROAD, INFRA_BUILDING, UNKNOWN]
- incident_categories: BEST description combining all articles (pipe-separated if multiple)
- severity: integer 0-5 (0=unrelated, 1=awareness, 2=minor, 3=moderate, 4=serious/death, 5=critical)
- state: Indian state affected
- training_modules: ALL training modules that match this event (pipe-separated)
- recurrence_flag: FIRST_INSTANCE or REPEAT_INCIDENT if mentioned
- consolidated_title: A single fact-based title combining all articles
- consolidated_summary: A 1-2 sentence summary

ARTICLES TO CONSOLIDATE:
{articles_text}

Remember:
- These are the SAME EVENT from different sources
- Pick the most accurate/complete tags
- Increase severity if multiple sources show impact
- Combine all relevant training modules
- Return ONLY valid JSON. No markdown. No explanation."""

    payload = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "temperature": 0.0,
    }
    
    try:
        resp = requests.post(f"{OLLAMA_URL}/api/generate", json=payload, timeout=HTTP_TIMEOUT * 2)
        resp.raise_for_status()
        content = resp.json()["response"].strip()
        content = re.sub(r"^```[a-z]*\n?", "", content)
        content = re.sub(r"\n?```$", "", content)
        
        consolidated = json.loads(content)
        
        # Ensure proper formatting
        for k in ("incident_categories", "training_modules"):
            v = consolidated.get(k, "")
            consolidated[k] = "|".join(v) if isinstance(v, list) else str(v).replace(",", "|")
        
        # Extract state if not found
        if not consolidated.get("state"):
            all_text = " ".join([f"{a.get('title', '')} {a.get('summary', '')}" for a in similar_articles])
            consolidated["state"] = extract_state(all_text)
        
        consolidated["tag_method"] = "llm_consolidated"
        consolidated["source_count"] = len(similar_articles)
        
        # Build all_sources field from the consolidated articles
        sources_list = []
        for art in similar_articles:
            source_str = f"{art.get('feed_name', 'Unknown')} ({art.get('source_domain', 'Unknown')})"
            if source_str not in sources_list:
                sources_list.append(source_str)
        consolidated["all_sources"] = " | ".join(sources_list)
        
        return consolidated
        
    except Exception as e:
        print(f"    Consolidation error: {e}")
        # Return the most detailed article's tags
        return max(similar_articles, key=lambda x: len(x.get("summary", "")))



def tag_article(title, summary):
    if USE_LLM:
        try:
            return llm_tag(title, summary)
        except Exception:
            return keyword_tag(f"{title} {summary}")
    return keyword_tag(f"{title} {summary}")

def safe_get(entry, key, default=""):
    value = entry.get(key, default)
    return value.strip() if isinstance(value, str) else value

def normalize_date(entry):
    for attr in ("published", "updated"):
        val = getattr(entry, attr, None)
        if val:
            try:
                return parsedate_to_datetime(val).isoformat()
            except Exception:
                return val
    return ""

def in_date_range(pub_str):
    if not FETCH_FROM and not FETCH_TO:
        return True
    try:
        pub_dt = datetime.fromisoformat(pub_str)
        if pub_dt.tzinfo is None:
            pub_dt = pub_dt.replace(tzinfo=timezone.utc)
        if FETCH_FROM and pub_dt < FETCH_FROM:
            return False
        if FETCH_TO and pub_dt > FETCH_TO:
            return False
        return True
    except Exception:
        return True

def fetch_feed(feed_name, feed_url, limit=MAX_ITEMS_PER_FEED):
    parsed = feedparser.parse(feed_url)
    if parsed.bozo:
        print(f"    Warning: feed issues -> {feed_name}")
    items = []
    for entry in parsed.entries[:limit]:
        link = safe_get(entry, "link")
        summary = safe_get(entry, "summary") or safe_get(entry, "description")
        pub_str = normalize_date(entry)
        if not in_date_range(pub_str):
            continue
        items.append({
            "feed_name": feed_name,
            "feed_url": feed_url,
            "title": safe_get(entry, "title"),
            "published_at": pub_str,
            "link": link,
            "source_domain": urlparse(link).netloc if link else "",
            "summary": summary,
        })
    return items

def dedupe_rows(rows):
    seen, unique = set(), []
    for row in rows:
        key = (row["title"].strip().lower(), row["link"].strip().lower())
        if key not in seen:
            seen.add(key)
            unique.append(row)
    return unique

class UnionFind:
    def __init__(self, n):
        self.parent = list(range(n))
        self.rank = [0] * n
    def find(self, x):
        if self.parent[x] != x:
            self.parent[x] = self.find(self.parent[x])
        return self.parent[x]
    def union(self, x, y):
        px, py = self.find(x), self.find(y)
        if px == py:
            return
        if self.rank[px] < self.rank[py]:
            px, py = py, px
        self.parent[py] = px
        if self.rank[px] == self.rank[py]:
            self.rank[px] += 1

def group_duplicate_events(rows, similarity_threshold=SIMILARITY_THRESHOLD):
    if not rows:
        return rows
    n = len(rows)
    uf = UnionFind(n)
    seen_urls = set()
    unique_indices = []
    for i, row in enumerate(rows):
        link = row["link"].strip().lower()
        if link not in seen_urls:
            seen_urls.add(link)
            unique_indices.append(i)
    normalized_keys = {i: normalized_key(rows[i]["title"]) for i in unique_indices}
    unique_list = list(unique_indices)
    for i in range(len(unique_list)):
        for j in range(i + 1, len(unique_list)):
            idx_i = unique_list[i]
            idx_j = unique_list[j]
            key_i = normalized_keys[idx_i]
            key_j = normalized_keys[idx_j]
            similarity = difflib.SequenceMatcher(None, key_i, key_j).ratio()
            if similarity >= similarity_threshold:
                uf.union(idx_i, idx_j)
    clusters = defaultdict(list)
    for i in unique_indices:
        root = uf.find(i)
        clusters[root].append(i)
    merged_rows = []
    group_counter = 1
    for root, indices in clusters.items():
        if len(indices) == 1:
            idx = indices[0]
            row = rows[idx].copy()
            row["duplicate_count"] = 1
            row["all_sources"] = f"{row.get('feed_name', 'Unknown')} | {row.get('source_domain', 'Unknown')}"
            row["event_group_id"] = f"G{group_counter:04d}"
            row["group_type"] = "SINGLE"
            merged_rows.append(row)
            group_counter += 1
        else:
            primary_idx = indices[0]
            primary_date = None
            for idx in indices:
                pub_str = rows[idx].get("published_at", "")
                try:
                    pub_date = datetime.fromisoformat(pub_str) if pub_str else datetime.max
                except Exception:
                    pub_date = datetime.max
                if primary_date is None or pub_date < primary_date:
                    primary_date = pub_date
                    primary_idx = idx
            primary_row = rows[primary_idx].copy()
            sources = []
            for idx in sorted(indices):
                sources.append({
                    "feed_name": rows[idx].get("feed_name", "Unknown"),
                    "source_domain": rows[idx].get("source_domain", "Unknown"),
                    "link": rows[idx].get("link", ""),
                    "published": rows[idx].get("published_at", "")
                })
            sources_str = " | ".join([f"{s['feed_name']} ({s['source_domain']})" for s in sources])
            primary_row["duplicate_count"] = len(sources)
            primary_row["all_sources"] = sources_str
            primary_row["event_group_id"] = f"G{group_counter:04d}"
            primary_row["group_type"] = "GROUPED_PRIMARY"
            merged_rows.append(primary_row)
            group_counter += 1
    return merged_rows

FIELDNAMES = [
    "event_number",
    "date",
    "event_type",
    "severity",
    "state",
    "sector",
    "incident_categories",
    "headlines",
    "resources",
    "duplicate_count",
    "summary",
    "training_modules",
    "event_group_id",
    "group_type",
]

def generate_event_type_description(row):
    incident = row.get("incident_categories", "UNRELATED").split("|")[0].strip()
    sector = row.get("sector", "UNKNOWN")
    state = row.get("state", "")
    desc_parts = [incident]
    if sector and sector != "UNKNOWN":
        desc_parts.append(f"[{sector}]")
    if state:
        desc_parts.append(f"({state})")
    return " ".join(desc_parts)

def format_resources(row):
    sources = row.get("all_sources", "").strip()
    if not sources:
        feed = row.get("feed_name", "Unknown")
        domain = row.get("source_domain", "Unknown")
        link = row.get("link", "")
        return f"{feed} ({domain}): {link}"
    return sources

def sanitize_csv_field(value):
    """Remove/escape problematic characters from CSV fields."""
    if not isinstance(value, str):
        value = str(value)
    # Replace newlines and tabs with spaces
    value = value.replace('\n', ' ').replace('\r', ' ').replace('\t', ' ')
    # Trim excessive spaces
    return ' '.join(value.split())


def save_csv(rows, output_file=OUTPUT_FILE):
    """Save main event summary CSV with all sources listed in source_list column."""
    os.makedirs(os.path.dirname(output_file), exist_ok=True)
    csv_rows = []
    for event_num, row in enumerate(rows, 1):
        # Get all sources - either from all_sources field or format single source
        all_sources_list = row.get("all_sources", "")
        if not all_sources_list:
            all_sources_list = f"{row.get('feed_name', 'Unknown')} ({row.get('source_domain', 'Unknown')})"
        
        csv_rows.append({
            "event_number": event_num,
            "date": row.get("published_at", "").split("T")[0],
            "event_type": sanitize_csv_field(generate_event_type_description(row)),
            "severity": row.get("severity", "0"),
            "state": row.get("state", ""),
            "sector": row.get("sector", ""),
            "incident_categories": sanitize_csv_field(row.get("incident_categories", "")),
            "headlines": sanitize_csv_field(row.get("title", "")),
            "source_list": sanitize_csv_field(all_sources_list),  # ALL sources here
            "duplicate_count": row.get("duplicate_count", "1"),
            "summary": sanitize_csv_field(row.get("summary", "")),
            "training_modules": sanitize_csv_field(row.get("training_modules", "")),
            "event_group_id": row.get("event_group_id", ""),
        })
    
    fieldnames = [
        "event_number", "date", "event_type", "severity", "state", "sector",
        "incident_categories", "headlines", "source_list", "duplicate_count",
        "summary", "training_modules", "event_group_id"
    ]
    
    with open(output_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(csv_rows)


def save_grouped_events_csv(rows, output_dir=OUTPUT_DIR):
    """Save detailed grouping CSV - shows all sources for each unique event with source count."""
    os.makedirs(output_dir, exist_ok=True)
    grouped_file = os.path.join(output_dir, "india_grouped_events_detail.csv")
    
    grouped_fieldnames = [
        "event_id", "event_number", "date", "incident_type", "severity", "state",
        "duplicate_count", "all_sources", "primary_article_title", "summary"
    ]
    
    grouped_rows = []
    for event_num, row in enumerate(rows, 1):
        # Show all sources for this event
        all_sources = row.get("all_sources", "")
        if not all_sources:
            all_sources = f"{row.get('feed_name', 'Unknown')} ({row.get('source_domain', 'Unknown')})"
        
        grouped_rows.append({
            "event_id": row.get("event_group_id", f"G{event_num:04d}"),
            "event_number": event_num,
            "date": row.get("published_at", "").split("T")[0],
            "incident_type": sanitize_csv_field(generate_event_type_description(row)),
            "severity": row.get("severity", "0"),
            "state": row.get("state", ""),
            "duplicate_count": row.get("duplicate_count", "1"),
            "all_sources": sanitize_csv_field(all_sources),  # All reporting sources
            "primary_article_title": sanitize_csv_field(row.get("title", "")),
            "summary": sanitize_csv_field(row.get("summary", "")),
        })
    
    with open(grouped_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=grouped_fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(grouped_rows)
    
    return grouped_file


def save_unique_events_csv(rows, output_dir=OUTPUT_DIR):
    """Save unique events CSV with expanded sources - one row per event, sources in separate columns."""
    os.makedirs(output_dir, exist_ok=True)
    unique_events_file = os.path.join(output_dir, "india_unique_events_expanded.csv")
    
    # Collect all source information for reconstruction
    # For consolidation mode, we need to parse the all_sources field
    # For keyword mode, we use individual article data
    source_map = {}  # event_number -> list of (source_name, link, domain)
    event_details = {}  # event_number -> event metadata
    
    for event_num, row in enumerate(rows, 1):
        event_key = event_num
        all_sources_str = row.get("all_sources", "")
        
        sources_list = []
        
        # Parse all_sources field which contains pipe-separated "Source Name (Domain)" entries
        if all_sources_str:
            # Format: "Source1 (domain1) | Source2 (domain2) | ..."
            source_entries = [s.strip() for s in all_sources_str.split("|") if s.strip()]
            for entry in source_entries:
                # Try to extract source name and domain from "Name (domain)" format
                match = re.match(r"^(.+?)\s*\(([^)]+)\)\s*$", entry)
                if match:
                    source_name = match.group(1).strip()
                    domain = match.group(2).strip()
                    sources_list.append({
                        "name": source_name,
                        "domain": domain,
                        "link": f"https://{domain}" if domain else ""
                    })
                else:
                    # Fallback if format doesn't match
                    sources_list.append({
                        "name": entry,
                        "domain": "",
                        "link": ""
                    })
        else:
            # Single source fallback
            sources_list.append({
                "name": row.get("feed_name", "Unknown"),
                "domain": row.get("source_domain", ""),
                "link": row.get("link", "")
            })
        
        source_map[event_key] = sources_list
        
        event_details[event_key] = {
            "event_number": event_num,
            "date": row.get("published_at", "").split("T")[0],
            "event_type": sanitize_csv_field(generate_event_type_description(row)),
            "severity": row.get("severity", "0"),
            "state": row.get("state", ""),
            "sector": row.get("sector", ""),
            "incident_categories": sanitize_csv_field(row.get("incident_categories", "")),
            "summary": sanitize_csv_field(row.get("summary", "")),
            "training_modules": sanitize_csv_field(row.get("training_modules", "")),
            "source_count": len(sources_list),
        }
    
    # Build fieldnames dynamically based on max number of sources
    max_sources = max((len(sources_list) for sources_list in source_map.values()), default=1)
    
    base_fieldnames = [
        "event_number", "date", "event_type", "severity", "state", "sector",
        "incident_categories", "summary", "training_modules", "source_count"
    ]
    
    # Add source columns
    source_fieldnames = [f"source_{i+1}" for i in range(max_sources)]
    
    fieldnames = base_fieldnames + source_fieldnames
    
    # Build CSV rows
    unique_rows = []
    for event_num in sorted(event_details.keys()):
        row_dict = event_details[event_num].copy()
        
        # Add source columns
        sources_list = source_map[event_num]
        for i in range(max_sources):
            if i < len(sources_list):
                src = sources_list[i]
                # Format: "Source Name [Domain]" or with link if available
                source_display = f"{src['name']} [{src['domain']}]"
                if src.get('link'):
                    source_display += f" {src['link']}"
                row_dict[f"source_{i+1}"] = source_display
            else:
                row_dict[f"source_{i+1}"] = ""
        
        unique_rows.append(row_dict)
    
    # Write CSV
    with open(unique_events_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(unique_rows)
    
    return unique_events_file

def main():
    date_info = f"{FETCH_FROM.date()} → {FETCH_TO.date()}" if FETCH_FROM and FETCH_TO else "no filter (all dates)"
    print(f"Date range  : {date_info}")
    print(f"LLM tagging : {'ON  model=' + OLLAMA_MODEL if USE_LLM else 'OFF (keyword only)'}")
    if USE_LLM and USE_LLM_CONSOLIDATION:
        print(f"Two-pass    : ON  (PASS 1: individual tagging → PASS 2: LLM consolidation)")
    print(f"Feeds       : {len(DEFAULT_FEEDS)}\n")
    
    all_rows = []
    for feed in DEFAULT_FEEDS:
        try:
            rows = fetch_feed(feed["name"], feed["url"])
            print(f"  [{len(rows):>2}] {feed['name']}")
            all_rows.extend(rows)
        except Exception as e:
            print(f"  [ERR] {feed['name']}: {e}")
        time.sleep(SLEEP_BETWEEN_FEEDS)
    
    all_rows = dedupe_rows(all_rows)
    print(f"\nTagging {len(all_rows)} unique articles ...")
    
    # PASS 1: Tag all articles individually
    for i, row in enumerate(all_rows):
        row.update(tag_article(row["title"], row["summary"]))
        if (i + 1) % 10 == 0:
            print(f"  Tagged {i + 1}/{len(all_rows)}")
    
    # Filter relevant articles (severity >= 1)
    relevant = [r for r in all_rows if int(r.get("severity", 0)) >= 1]
    
    # PASS 2: LLM-based consolidation of similar articles
    if USE_LLM and USE_LLM_CONSOLIDATION and len(relevant) > 0:
        print(f"\nPass 2: LLM consolidation of similar events...")
        
        # First, use Union-Find to group articles by CONTENT SIMILARITY
        # This finds articles about the same event even if tags differ slightly
        uf = UnionFind(len(relevant))
        for i in range(len(relevant)):
            for j in range(i + 1, len(relevant)):
                key_i = normalized_key(relevant[i].get("title", ""))
                key_j = normalized_key(relevant[j].get("title", ""))
                similarity = difflib.SequenceMatcher(None, key_i, key_j).ratio()
                if similarity >= SIMILARITY_THRESHOLD:
                    uf.union(i, j)
        
        # Group articles by Union-Find clusters
        clusters = defaultdict(list)
        for idx in range(len(relevant)):
            root = uf.find(idx)
            clusters[root].append((idx, relevant[idx]))
        
        print(f"  Found {len(clusters)} similar event clusters")
        
        # For each cluster with multiple articles, consolidate
        consolidated_tags = {}
        for root, articles_in_cluster in clusters.items():
            if len(articles_in_cluster) > 1:
                # Multiple sources reporting similar event - consolidate via LLM
                article_list = [art for _, art in articles_in_cluster]
                consolidated = consolidate_similar_articles(article_list)
                
                # Apply consolidated tags to all articles in this cluster
                for idx, _ in articles_in_cluster:
                    consolidated_tags[idx] = consolidated
        
        # Apply consolidated tags
        for idx, consolidated_tag in consolidated_tags.items():
            relevant[idx].update(consolidated_tag)
        
        print(f"  Consolidated {len(consolidated_tags)} group(s) with multiple sources")
    
    # Ensure all articles have all_sources field set
    for i, article in enumerate(relevant):
        if not article.get("all_sources"):
            article["all_sources"] = f"{article.get('feed_name', 'Unknown')} ({article.get('source_domain', 'Unknown')})"
        if not article.get("duplicate_count"):
            article["duplicate_count"] = 1
    
    # Final stage: Group remaining duplicates by keyword similarity
    # (Skip if LLM consolidation already did the grouping to preserve all_sources)
    if not (USE_LLM and USE_LLM_CONSOLIDATION):
        print(f"Grouping duplicate events from multiple sources...")
        relevant = group_duplicate_events(relevant, similarity_threshold=SIMILARITY_THRESHOLD)
    
    total_sources = sum(int(r.get("duplicate_count", 1)) for r in relevant)
    unique_events = len(relevant)
    grouped_events = [r for r in relevant if int(r.get("duplicate_count", 1)) > 1]
    
    print(f"\n{'='*60}")
    print(f"DEDUPLICATION SUMMARY")
    print(f"{'='*60}")
    print(f"  • Total articles processed : {len(all_rows)}")
    print(f"  • After exact dedup        : {len(all_rows)}")
    print(f"  • Articles tagged          : {len(all_rows)}")
    print(f"  • Relevant articles (sev≥1): {len(relevant)}")
    print(f"  • Unique events            : {unique_events}")
    print(f"  • Grouped events           : {len(grouped_events)} (replicated across sources)")
    print(f"  • Total source mentions    : {total_sources}")
    print(f"  • Avg sources per event    : {total_sources / unique_events if unique_events > 0 else 0:.1f}x")
    print(f"{'='*60}")
    
    # Save both CSVs
    save_csv(relevant)
    print(f"✓ Main output  → {OUTPUT_FILE}")
    
    grouped_file = save_grouped_events_csv(relevant)
    print(f"✓ Grouped data → {grouped_file}")
    
    unique_file = save_unique_events_csv(relevant)
    print(f"✓ Unique events (expanded sources) → {unique_file}")
    
    # Show top replicated events
    print(f"\nTop Replicated Events:")
    top_grouped = sorted(grouped_events, key=lambda x: int(x.get("duplicate_count", 1)), reverse=True)[:5]
    for i, event in enumerate(top_grouped, 1):
        count = event.get("duplicate_count", 1)
        title = event.get("title", "")[:60]
        print(f"  {i}. [{count}x] {title}...")

if __name__ == "__main__":
    main()
