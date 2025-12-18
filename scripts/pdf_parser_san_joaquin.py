#!/usr/bin/env python3
"""
San Joaquin County Statement of Vote Parser
Pure text-based, line-by-line, no table extraction
Builds Candidate and Precinct objects first, then flattens detailed results
"""

# OFFICE_KEYWORDS = [
#             "Governor", "Lieutenant", "Secretary", "Controller", "Treasurer", "Attorney", "Insurance",
#             "Superintendent", "Senator", "Representative", "Assembly", "Judge", "Justice", "District",
#             "Board", "Council", "Mayor", "City", "Town", "Proposition", "Measure", "Shall", "President",
#             "Electors", "Clerk", "Assessor", "Commissioner", "Trustee", "Member", "Constable",
#             "FEES", "INSTRUCTION", "AREA", "SCH", "SERVICES", "FIRE", "SANITARY", "WATER", "DIST", "COURT",
#             "LEGALIZES", "REDISTRICTING", "ESTABLISHES", "PROHIBITS", "SUSPENDS", "REPEALS", "LEGISLATIVE",
#             "STATE", "TAX", "SCHOOL", "MEETING"
#         ]

import os
import sys
import logging
import pdfplumber
import re
import numpy as np
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Tuple, Optional

# ==============================
# Configuration & Paths
# ==============================
BASE_DIR = Path(__file__).parent.parent
INPUT_DIR  = BASE_DIR / "input"
OUTPUT_DIR = BASE_DIR / "output"
LOG_DIR    = BASE_DIR / "logs"
LOG_FILE   = LOG_DIR / "parser.log"          # <-- this is the actual file

# ==============================
# Logging Setup — ONE CLEAN LOG PER RUN (100% FIXED)
# ==============================
# Create folders if missing
INPUT_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)
LOG_DIR.mkdir(exist_ok=True)

# ---- DELETE ONLY THE LOG FILE (never the directory!) ----
if LOG_FILE.exists():
    try:
        LOG_FILE.unlink()                   # removes the old parser.log
        print(f"Cleared previous log: {LOG_FILE}")
    except Exception as e:
        print(f"Could not delete old log file (continuing anyway): {e}")

# Create a fresh empty log file
LOG_FILE.touch()

# Now configure logging to write to the fresh file
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout)
    ],
    force=True                     # overrides any previous logging config
)

logger = logging.getLogger(__name__)

# Fresh-run banner
logger.info("=" * 80)
logger.info("NEW PARSER RUN STARTED")
logger.info(f"Time      : {datetime.now():%Y-%m-%d %H:%M:%S}")
logger.info(f"PDFs      : {', '.join(p.name for p in INPUT_DIR.glob('*.pdf')) or 'None found'}")
logger.info("=" * 80)
# ==============================
# Data Classes
# ==============================

class Candidate:
    def __init__(self, name: str, party: Optional[str] = None):
        self.name = name.strip().title()
        self.party = party.strip().upper() if party else None
        self.total_votes: int = 0
        self.key = f"{self.name}_{self.party or 'NOPARTY'}".replace(" ", "_")

    def __repr__(self):
        return f"Candidate({self.name}, {self.party}, {self.total_votes:,} votes)"


class Contest:
    def __init__(self, title: str, vote_for: int = 1):
        self.title = title.strip()
        self.vote_for = vote_for
        self.total_votes_cast: int = 0
        self.candidates: List[Candidate] = []
        self.candidate_by_name: Dict[str, Candidate] = {}

    def add_candidate(self, candidate: Candidate, votes: int):
        candidate.total_votes = votes
        self.candidates.append(candidate)
        self.candidate_by_name[candidate.name] = candidate

    def __repr__(self):
        return f"Contest('{self.title}', {len(self.candidates)} cand, {self.total_votes_cast:,} votes)"

class Event:
    def __init__(self, county="", event_type="", date="", voters="", ballots=""):
        self.county = county.strip()
        self.event_type = event_type.strip()
        self.date = date.strip()
        self.voters = voters.strip()          # Registered voters
        self.ballots = ballots.strip()        # Cards cast
        self.contests: Dict[str, Contest] = {}
        self.contest_list: List[Contest] = []

    def add_contest(self, contest: Contest):
        if contest.title not in self.contests:
            self.contests[contest.title] = contest
            self.contest_list.append(contest)

    def __repr__(self):
        return f"Event({self.county} | {self.event_type} | {self.date} | {self.voters} voters | {self.ballots} ballots)"
    
class Precinct:
    def __init__(self, id_or_name: str):
        self.id = id_or_name.strip()
        self.name = self.id
        self.key = self.id.replace(" ", "").upper()
        self.registered_voters = 0
        self.ballots_cast = 0
        self.votes_by_candidate = {}  # For Phase 3
        self.turnout_by_jurisdiction = {}

    def __repr__(self):
        return f"Precinct({self.id}: {self.registered_voters} reg, {self.ballots_cast} cast)"


# ==============================
# Main Parser Class
# ==============================
# scripts/pdf_parser_san_joaquin.py
# ... [imports and setup unchanged] ...



class SanJoaquinParser:
    def __init__(self, pdf_path: Path):
        self.pdf_path = pdf_path
        self.filename = pdf_path.stem
        self.pdf = None

        self.event = Event()
        self.precincts: Dict[str, Precinct] = {}
        self.results: List[Tuple[str, str, str, str, str, int]] = []

    def run(self):
        logger.info(f"Starting parsing of: {self.pdf_path.name}")
        start_time = datetime.now()

        try:
            with pdfplumber.open(self.pdf_path) as pdf:
                self.pdf = pdf
                total_pages = len(pdf.pages)
                logger.info(f"PDF loaded — {total_pages} pages")

                self.extract_event_metadata()        # Now includes voters + ballots
                self.parse_countywide_summary()
                self.parse_precinct_turnout()      # Your improved logic

                # PHASE 2 & 3 will come next
                logger.info("PHASE 3 — Parsing detailed precinct vote pages (page 28+)")

                self.save_results()

        except Exception as e:
            logger.error(f"Failed to process {self.pdf_path.name}: {e}", exc_info=True)
            raise

        duration = datetime.now() - start_time
        logger.info(f"Completed {self.pdf_path.name} in {duration}")
        logger.info(f"   → {len(self.event.contest_list)} contests | {sum(len(c.candidates) for c in self.event.contest_list)} candidates")

    def get_clean_text(self, page):
        """
        Returns clean, human-readable text from a pdfplumber page.
        Mimics manual copy-paste behavior. Works reliably across all sections.
        """
        # Primary method: best visual flow, closest to copy-paste
        text = page.extract_text(
            x_tolerance=3,
            y_tolerance=3,
            use_text_flow=True,
            keep_blank_chars=False
        )

        # Fallback 1: simpler extraction
        if not text or len(text.strip()) < 50:
            text = page.extract_text(x_tolerance=2, y_tolerance=5)

        # Fallback 2: nuclear option
        if not text or len(text.strip()) < 50:
            text = page.extract_text() or ""

        return text.strip()

    def extract_event_metadata(self):
        logger.info("=" * 60)
        logger.info("PHASE 0: Extracting event metadata + voter stats from page 9")
        logger.info("=" * 60)

        page = self.pdf.pages[8]
        text = page.extract_text()
        if not text:
            logger.error("No text on page 9")
            return

        lines = [line.strip() for line in text.splitlines() if line.strip()]

        # === YOUR PATTERNS ===
        registered_voters_pattern = re.compile(
            r'registered\s+voters\s+([0-9,]+).*cards\s+cast\s+([0-9,]+)', re.IGNORECASE
        )
        election_type_pattern = re.compile(r'(.*(?:election|General|Primary|Special)).*', re.IGNORECASE)
        date_pattern = re.compile(r'([A-Za-z]+ \d{1,2}.? \d{4})', re.IGNORECASE)

        for line in lines[:20]:
            raw = line
            title_case = line.title()

            if "county" in raw.lower():
                self.event.county = title_case
                logger.info(f"County: {self.event.county}")

            if match := election_type_pattern.search(raw):
                self.event.event_type = match.group(1).strip().title()
                logger.info(f"Event Type: {self.event.event_type}")

            if match := date_pattern.search(raw):
                self.event.date = match.group(1).title()
                logger.info(f"Date: {self.event.date}")

            if match := registered_voters_pattern.search(raw):
                self.event.voters = match.group(1).replace(',', '')
                self.event.ballots = match.group(2).replace(',', '')
                logger.info(f"Voters: {self.event.voters} | Ballots Cast: {self.event.ballots}")

        logger.info("EVENT METADATA COMPLETE:")
        logger.info(f"   {self.event}")
        logger.info("=" * 60)

    def parse_countywide_summary(self):
        logger.info("PHASE 1: Parsing countywide summary – clean single-column blocks")

        def get_clean_text(page):
            """
            Returns clean, human-readable text from a pdfplumber page.
            Mimics manual copy-paste behavior. Works reliably across all sections.
            """
            # Primary method: best visual flow, closest to copy-paste
            text = page.extract_text(
                x_tolerance=3,
                y_tolerance=3,
                use_text_flow=True,
                keep_blank_chars=False
            )

            # Fallback 1: simpler extraction
            if not text or len(text.strip()) < 50:
                text = page.extract_text(x_tolerance=2, y_tolerance=5)

            # Fallback 2: nuclear option
            if not text or len(text.strip()) < 50:
                text = page.extract_text() or ""

            return text.strip()

        # Office keywords to detect contest title
        OFFICE_KEYWORDS = [
            "Governor", "Lieutenant", "Secretary", "Controller", "Treasurer", "Attorney", "Insurance",
            "Superintendent", "Senator", "Representative", "Assembly", "Judge", "Justice", "District",
            "Board", "Council", "Mayor", "City", "Town", "Proposition", "Measure", "Shall", "President",
            "Electors", "Clerk", "Assessor", "Commissioner", "Trustee", "Member", "Constable",
            "FEES", "INSTRUCTION", "AREA", "SCH", "SERVICES", "FIRE", "SANITARY", "WATER", "DIST", "COURT",
            "LEGALIZES", "REDISTRICTING", "ESTABLISHES", "PROHIBITS", "SUSPENDS", "REPEALS", "LEGISLATIVE",
            "STATE", "TAX", "SCHOOL", "MEETING", "DIST"
        ]
        office_pattern = re.compile(r'\b(?:' + '|'.join(re.escape(k) for k in OFFICE_KEYWORDS) + r')\b', re.IGNORECASE)

        CANDIDATE_RE = re.compile(r'^(?!Registered)(.+?)\s+(?:[A-Z]{2,3}\s+)?([\d,]+)\s+\d+\.\d+%$', re.IGNORECASE)
        WRITEIN_RE   = re.compile(r'^Write[\s-]?in\s+Votes?\s+([\d,]+)', re.IGNORECASE)
        VOTE_FOR_RE  = re.compile(r'^Vote For\s+(\d+)', re.IGNORECASE)
        TOTAL_VOTES_RE = re.compile(r'^Total Votes?\s+([\d,]+)', re.IGNORECASE)

        current_contest = None
        contests = []

        for page_num in range(7, 21):
            if page_num >= len(self.pdf.pages):
                break
            page = self.pdf.pages[page_num]
            text = get_clean_text(page)
            lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]

            for raw in lines:
                line = raw.strip()
                
                # === NEW CONTEST TITLE ===
                if office_pattern.search(line) and len(line) < 100:
                    if current_contest:
                        contests.append(current_contest)
                        logger.info(f"Contest closed: {current_contest.title} – {len(current_contest.candidates)} candidates")

                    current_contest = Contest(title=line.strip(), vote_for=1)
                    logger.info(f"NEW CONTEST: {line.strip()}")

                # Need current contest to continue
                if not current_contest:
                    continue

                # === Vote For ===
                if m := VOTE_FOR_RE.search(raw):
                    current_contest.vote_for = int(m.group(1))
                    logger.info(f"  Vote For: {current_contest.vote_for}")

                # === Total Votes ===
                if m := TOTAL_VOTES_RE.search(raw):
                    total = int(m.group(1).replace(',', ''))
                    current_contest.total_votes_cast = total
                    logger.info(f"  Total Votes: {total:,}")

                # === CANDIDATE ===
                elif m := CANDIDATE_RE.match(raw):
                    name = m.group(1).strip()
                    votes = int(m.group(2).replace(',', ''))
                    cand = Candidate(name=name)
                    current_contest.add_candidate(cand, votes)
                    logger.info(f"  → {name} — {votes:,} votes")

                # === WRITE-IN (ends contest) ===
                elif m := WRITEIN_RE.match(raw):
                    votes = int(m.group(1).replace(',', ''))
                    cand = Candidate(name="Write-in", party=None)
                    current_contest.add_candidate(cand, votes)
                    logger.info(f"  → Write-in — {votes:,} votes (contest complete)")

                    # Contest is done
                    contests.append(current_contest)
                    logger.info(f"FINALIZED: {current_contest.title} – {len(current_contest.candidates)} candidates")
                    current_contest = None

        # Don't forget last contest if no write-in
        if current_contest:
            contests.append(current_contest)
            logger.info(f"Final contest saved: {current_contest.title}")

        # Save all
        for contest in contests:
            self.event.add_contest(contest)

        logger.info(f"PHASE 1 DONE: {len(contests)} contests parsed perfectly")


    def parse_precinct_turnout(self):
        logger.info("PHASE 2: Parsing precinct turnout (registered voters + ballots cast)")

        def get_text(page):
            """
            Returns clean, human-readable text from a pdfplumber page.
            Mimics manual copy-paste behavior. Works reliably across all sections.
            """
            # Primary method: best visual flow, closest to copy-paste
            text = page.extract_text(
                x_tolerance=3,
                y_tolerance=3,
                layout=True,
                keep_blank_chars=False
            )

            # Fallback 1: simpler extraction
            if not text or len(text.strip()) < 50:
                text = page.extract_text(x_tolerance=2, y_tolerance=5)

            # Fallback 2: nuclear option
            if not text or len(text.strip()) < 50:
                text = page.extract_text() or ""

            return text.strip()


        VOTE_MODE_RE = re.compile(
            r'^(Polling OS|Polling TS|Vote By Mail|Provisional|Total)\s+'
            r'([\d,]+)\s+'
            r'([\d,]+)\s+'
            r'([\d.]+)%?',
            re.IGNORECASE
        )

        current_jurisdiction = "San Joaquin County (Countywide)"  # default
        turnout_entries = []  # List of dicts — will become pseudo-precincts

        for page_num in range(22, 27):
            if page_num >= len(self.pdf.pages):
                break
            page = self.pdf.pages[page_num]
            text = get_text(page)
            if not text:
                continue

            lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

            for raw in lines:
                logger.info(f"line: {raw}")

                # === Detect new jurisdiction ===
                # Any line that is NOT a vote mode line and not just numbers
                if not raw.startswith(("Polling", "Vote By Mail", "Provisional", "Total")):
                    if len(raw) > 5 and not raw.replace(" ", "").isdigit():
                        current_jurisdiction = raw.strip()
                        logger.info(f"NEW JURISDICTION → {current_jurisdiction}")

                # === Parse vote mode line ===
                if m := VOTE_MODE_RE.match(raw):
                    vote_mode = m.group(1).strip()
                    registered = int(m.group(2).replace(',', ''))
                    cast = int(m.group(3).replace(',', ''))
                    pct = float(m.group(4))

                    # Create a unique "precinct" name
                    precinct_name = f"{current_jurisdiction} — {vote_mode}"
                    precinct_id = f"{hash(current_jurisdiction + vote_mode) & 0xFFFFFF:06X}"  # short unique ID

                    # Create precinct object
                    precinct = Precinct(id_or_name=precinct_id)
                    precinct.name = precinct_name
                    precinct.jurisdiction = current_jurisdiction
                    precinct.vote_mode = vote_mode
                    precinct.registered_voters = registered
                    precinct.ballots_cast = cast
                    precinct.turnout_pct = pct

                    # Store
                    self.precincts[precinct_id] = precinct
                    turnout_entries.append(precinct)

                    logger.info(f"PRECINCT → {precinct_name} | {registered:,} reg → {cast:,} cast ({pct:.2f}%)")

        # === Update countywide totals ===
        countywide = next((p for p in turnout_entries if "Countywide" in p.jurisdiction and p.vote_mode == "Total"), None)
        if countywide:
            self.event.voters = str(countywide.registered_voters)
            self.event.ballots = str(countywide.ballots_cast)

        logger.info(f"PHASE 2 DONE: {len(turnout_entries)} vote-mode entries parsed across {len(set(p.jurisdiction for p in turnout_entries))} jurisdictions")


    def save_results(self):
        """
        Save current state — now includes precinct turnout from Phase 2!
        """
        logger.info("Starting save_results() — writing full state to disk")

        try:
            # === 1. Enhanced Event Metadata + Contests + Precinct Summary ===
            metadata_file = OUTPUT_DIR / f"{self.filename}_EVENT_METADATA.txt"
            with open(metadata_file, "w", encoding="utf-8") as f:
                f.write("=== SAN JOAQUIN COUNTY ELECTION RESULTS ===\n\n")
                f.write(f"County            : {self.event.county}\n")
                f.write(f"Event Type        : {self.event.event_type}\n")
                f.write(f"Election Date     : {self.event.date}\n")
                f.write(f"Registered Voters : {self.event.voters}\n")
                f.write(f"Ballots Cast      : {self.event.ballots}\n")
                f.write(f"Generated On      : {datetime.now():%Y-%m-%d %H:%M:%S}\n\n")

                f.write("="*70 + "\n")
                f.write("CONTESTS SUMMARY\n")
                f.write("="*70 + "\n")
                f.write(f"Total Contests    : {len(self.event.contest_list)}\n")
                f.write(f"Total Candidates  : {sum(len(c.candidates) for c in self.event.contest_list)}\n\n")

                for i, contest in enumerate(self.event.contest_list, 1):
                    f.write(f"{i:3d}. [{contest.vote_for} vote{'s' if contest.vote_for > 1 else ''}] {contest.title}\n")
                    for cand in contest.candidates:
                        party = f" ({cand.party})" if cand.party else ""
                        f.write(f"     → {cand.name}{party} — {cand.total_votes:,} votes\n")
                    f.write("\n")

                # === PRECINCT TURNOUT SUMMARY ===
                f.write("="*70 + "\n")
                f.write("PRECINCT TURNOUT SUMMARY (PHASE 2)\n")
                f.write("="*70 + "\n")

                total_reg = sum(p.registered_voters for p in self.precincts.values() if hasattr(p, 'registered_voters'))
                total_cast = sum(p.ballots_cast for p in self.precincts.values() if hasattr(p, 'ballots_cast'))
                turnout_pct = (total_cast / total_reg * 100) if total_reg > 0 else 0

                f.write(f"Total Precincts Parsed     : {len(self.precincts)}\n")
                f.write(f"Total Registered Voters    : {total_reg:,}\n")
                f.write(f"Total Ballots Cast         : {total_cast:,}\n")
                f.write(f"Overall Turnout            : {turnout_pct:.2f}%\n\n")

                # Optional: list all precincts (comment out if too long)
                f.write("Precinct-level Turnout:\n")
                f.write("-" * 50 + "\n")
                for pid in sorted(self.precincts.keys()):
                    p = self.precincts[pid]
                    reg = getattr(p, 'registered_voters', 0)
                    cast = getattr(p, 'ballots_cast', 0)
                    pct = (cast / reg * 100) if reg > 0 else 0
                    f.write(f"{pid:10} | Reg: {reg:6,} | Cast: {cast:6,} | Turnout: {pct:5.1f}%\n")

            logger.info(f"Full metadata + precinct turnout saved → {metadata_file.name}")

            # === 2. Contests & Candidates CSV ===
            csv_file = OUTPUT_DIR / f"{self.filename}_CONTESTS_AND_CANDIDATES.csv"
            with open(csv_file, "w", encoding="utf-8", newline="") as f:
                import csv
                writer = csv.writer(f)
                writer.writerow(["contest_number", "contest_title", "vote_for", "candidate_name", "party", "total_votes"])
                for i, contest in enumerate(self.event.contest_list, 1):
                    for cand in contest.candidates:
                        writer.writerow([
                            i,
                            contest.title,
                            contest.vote_for,
                            cand.name,
                            cand.party or "",
                            cand.total_votes
                        ])
            logger.info(f"Contest CSV saved → {csv_file.name}")

            # === 3. Precinct Turnout CSV ===
            turnout_file = OUTPUT_DIR / f"{self.filename}_PRECINCT_TURNOUT.csv"
            with open(turnout_file, "w", encoding="utf-8", newline="") as f:
                import csv
                writer = csv.writer(f)
                writer.writerow(["precinct_id", "registered_voters", "ballots_cast", "turnout_percent"])
                for pid in sorted(self.precincts.keys()):
                    p = self.precincts[pid]
                    reg = getattr(p, 'registered_voters', 0)
                    cast = getattr(p, 'ballots_cast', 0)
                    pct = (cast / reg * 100) if reg > 0 else 0
                    writer.writerow([pid, reg, cast, f"{pct:.2f}%"])
            logger.info(f"Precinct turnout CSV saved → {turnout_file.name}")

            # === 4. Flat results placeholder ===
            if self.results:
                flat_file = OUTPUT_DIR / f"{self.filename}_FLAT_RESULTS.csv"
                # Phase 3 will fill this
                pass
            else:
                logger.info("No precinct-level vote detail yet — will be added in Phase 3")

            logger.info("save_results() completed — all outputs updated with precinct turnout!")

        except Exception as e:
            logger.error(f"save_results() failed: {e}", exc_info=True)


# ==============================
# Entry Point — Process all PDFs in input/
# ==============================
def main():
    pdf_files = list(INPUT_DIR.glob("*.pdf"))
    if not pdf_files:
        logger.error("No PDF files found in input/ folder")
        sys.exit(1)

    logger.info(f"Found {len(pdf_files)} PDF(s) to process")

    for pdf_path in pdf_files:
        parser = SanJoaquinParser(pdf_path)
        parser.run()

    logger.info("All PDFs processed.")
    logger.info(f"Log saved to: {LOG_FILE}")
    logger.info("Check output/ for results")
    logger.info("=" * 80)

if __name__ == "__main__":
    main()