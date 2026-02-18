.PHONY: install install-browsers dashboard dashboard-public tunnel \
        run run-live search search-exa search-linkedin search-ats \
        dry-run status clean-db seed-db help

# ── setup ──────────────────────────────────────────────────────────────────

install:
	pip install -r requirements.txt

install-browsers:
	playwright install chromium

# ── dashboard ──────────────────────────────────────────────────────────────

dashboard:
	python run.py --dashboard

dashboard-public:
	python run.py --dashboard --host 0.0.0.0

tunnel:
	cloudflared tunnel --url http://localhost:8000

# ── pipeline ───────────────────────────────────────────────────────────────

dry-run:
	python run.py --dry-run

run:
	python run.py --live

search:
	python run.py --dry-run --search-only

search-linkedin:
	python search_test.py --platform linkedin --max 20

search-ats:
	python search_test.py --platform ats --max 20

search-exa:
	python search_test.py --platform exa --max 20

# ── database ───────────────────────────────────────────────────────────────

status:
	python -c "\
from pathlib import Path; \
from jobclaw.tracking import get_stats; \
s = get_stats(Path('jobclaw.db')); \
print(); \
print('  JobClaw Status'); \
print('  ' + '-'*33); \
print(f'  Total applied : {s[\"total_applied\"]}'); \
print(f'  Today         : {s[\"today_applied\"]}'); \
print(f'  Interviews    : {s[\"interviews\"]}'); \
print(f'  Rejections    : {s[\"rejections\"]}'); \
print(f'  Skipped       : {s[\"total_skipped\"]}'); \
print(f'  Avg score     : {int(s[\"avg_score\"]*100)}%'); \
[print(f'  {k:<25} {v}') for k,v in s['status_breakdown'].items()]; \
print()"

seed-db:
	python -c "\
from pathlib import Path; \
from jobclaw.tracking import init_db, log_application, log_skipped; \
db = Path('jobclaw.db'); init_db(db); \
[log_application(Path('applications.csv'),c,r,p,u,sc,v,status=st,db_path=db) for c,r,p,u,sc,v,st in [('Notion','Senior Software Engineer','ashby','https://jobs.ashbyhq.com/notion/abc123',0.87,'v1','dry_run'),('Stripe','Software Engineer','greenhouse','https://boards.greenhouse.io/stripe/jobs/456',0.82,'v1','dry_run'),('Anthropic','ML Engineer','ashby','https://jobs.ashbyhq.com/anthropic/def789',0.91,'v1','interview_requested'),('Linear','Frontend Engineer','lever','https://jobs.lever.co/linear/ghi012',0.75,'v1','applied'),('Vercel','Platform Engineer','greenhouse','https://boards.greenhouse.io/vercel/jobs/345',0.68,'v1','rejected')]]; \
[log_skipped(Path('skipped_jobs.csv'),c,r,p,u,rs,db_path=db) for c,r,p,u,rs in [('Meta','SWE E4','linkedin','https://linkedin.com/jobs/1111','Score too low'),('Amazon','SDE II','linkedin','https://linkedin.com/jobs/2222','Red flags: Java required')]]; \
print('Seeded sample data into jobclaw.db')"

clean-db:
	rm -f jobclaw.db jobclaw_state.json
	@echo "Database and state cleared."

# ── help ───────────────────────────────────────────────────────────────────

help:
	@echo ""
	@echo "  JobClaw — available commands"
	@echo "  ─────────────────────────────────────────────────"
	@echo "  Setup"
	@echo "    make install           Install Python dependencies"
	@echo "    make install-browsers  Install Playwright Chromium"
	@echo ""
	@echo "  Dashboard"
	@echo "    make dashboard         Start dashboard at localhost:8000"
	@echo "    make dashboard-public  Start dashboard on all interfaces"
	@echo "    make tunnel            Expose dashboard via Cloudflare Tunnel"
	@echo ""
	@echo "  Pipeline"
	@echo "    make dry-run           Full pipeline, no real submissions"
	@echo "    make run               Full pipeline, live applications"
	@echo "    make search            Search + score only, no applying"
	@echo ""
	@echo "  Search (individual platforms)"
	@echo "    make search-linkedin   Test LinkedIn search"
	@echo "    make search-ats        Test ATS boards (Ashby/Greenhouse/Lever)"
	@echo "    make search-exa        Test Exa neural discovery"
	@echo ""
	@echo "  Database"
	@echo "    make status            Print application stats to terminal"
	@echo "    make seed-db           Insert sample data for dashboard testing"
	@echo "    make clean-db          Delete database and state files"
	@echo ""
