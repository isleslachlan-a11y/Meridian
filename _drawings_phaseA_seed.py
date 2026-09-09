"""Drawing Library Phase A -- seed demo fixtures.

Disposable harness -- same convention as _drawings_phaseA_apply.py. Inserts
~10 rows (5 standard_detail / 5 project_precedent) for one real tenant so
Phases C/D are demonstrable without an ingestion pipeline (out of scope --
see the prompt's "Out of scope" section). Idempotent: re-running clears rows
previously seeded by this script (matched by a "__drawings_seed__" marker in
`note`) before re-inserting, so it never accumulates duplicates.

Run from meridian/ as cwd:
    ./venv/Scripts/python.exe _drawings_phaseA_seed.py [--tenant-id UUID]

Defaults to the sole tenant currently in public.tenants ("isleslachlan") if
--tenant-id is omitted; exits loudly if there's more than one tenant and none
was specified, rather than guessing.
"""
from __future__ import annotations

import argparse
import json
import sys
from urllib.parse import urlparse

import psycopg2
import psycopg2.extras
from dotenv import load_dotenv
import os

load_dotenv()

SEED_MARKER = "__drawings_seed__"


def _connect():
    supabase_url = os.environ["NEXT_PUBLIC_SUPABASE_URL"].rstrip("/")
    ref = urlparse(supabase_url).hostname.split(".")[0]
    host = os.environ.get("SUPABASE_POOLER_HOST", "aws-1-ap-northeast-1.pooler.supabase.com")
    return psycopg2.connect(
        host=host,
        port=5432,
        dbname="postgres",
        user=f"postgres.{ref}",
        password=os.environ["SUPABASE_DATABASE_PASSWORD"],
        connect_timeout=10,
        sslmode="require",
    )


def _resolve_tenant_id(conn, explicit: str | None) -> str:
    if explicit:
        return explicit
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT tenant_id, name FROM public.tenants")
        rows = cur.fetchall()
    if len(rows) == 1:
        print(f"  Using sole tenant: {rows[0]['name']} ({rows[0]['tenant_id']})")
        return str(rows[0]["tenant_id"])
    if not rows:
        sys.exit("No tenants found in public.tenants -- create one before seeding.")
    sys.exit(
        f"Multiple tenants found ({[r['name'] for r in rows]}); "
        "pass --tenant-id explicitly rather than guessing."
    )


# ── Fixtures ─────────────────────────────────────────────────────────────────────
# Each tuple: (tier, validation_status, discipline, drawing_no, revision, title,
#              project, drawn_by, checked_by, approved_by, drawing_date,
#              referenced_standards, superseded_edition, note)
#
# The SEED_MARKER lives in source_ref (never rendered by DrawingCard/
# DrawingDetail), not in note -- note is a real, user-facing field, and an
# earlier version of this script prefixed note with the marker, which leaked
# into the UI ("__drawings_seed__ As-drawn precedent...").

FIXTURES = [
    # -- standard_detail (engineer-validated, no project) --
    (
        "standard_detail", "validated", "hydraulic", "STD-HYD-001", "C",
        "TMV3 Blending Valve Detail -- Aged Care Outlet",
        None, None, "M. Okafor", "S. Patel", "2023",
        ["AS/NZS 3500.4:2021", "PCA B2D5"], None,
        "Standard firm detail for TMV3 install at aged-care fixtures (<=45C outlet).",
    ),
    (
        "standard_detail", "validated", "hydraulic", "STD-HYD-014", "B",
        "Testable RPZD Backflow Assembly -- Boundary Set",
        None, None, "M. Okafor", "S. Patel", "2022",
        ["AS/NZS 3500.1:2021"], None,
        "Standard boundary backflow prevention detail, high-hazard connection.",
    ),
    (
        "standard_detail", "validated", "mechanical", "STD-MEC-002", "D",
        "Carpark Jet Fan Layout -- Simple Method Eligibility",
        None, None, "R. Nguyen", "S. Patel", "2024",
        ["AS 1668.2-2012"], None,
        "Standard jet-fan spacing/layout detail for <=40 space carparks.",
    ),
    (
        "standard_detail", "validated", "hydraulic", "STD-HYD-021", "A",
        "Grease Arrestor Installation -- In-ground Trafficable Lid",
        None, None, "M. Okafor", "T. Bianchi", "2023",
        ["AS/NZS 3500.2:2021"], None,
        "Standard grease arrestor detail, trafficable-rated lid variant.",
    ),
    (
        "standard_detail", "validated", "mechanical", "STD-MEC-009", "C",
        "AHU Plant Room -- Clearances and Acoustic Isolation",
        None, None, "R. Nguyen", "T. Bianchi", "2024",
        ["AIRAH DA09"], None,
        "Standard plant room layout detail, acoustic isolation plinth.",
    ),
    # -- project_precedent (as-drawn, unverified) --
    (
        "project_precedent", "unverified", "hydraulic", "P2101-HYD-405", "2",
        "Hydraulic Riser Diagram -- Levels 1-8",
        "Riverside Residences", "J. Alcock", "M. Okafor", None, "Nov 2019",
        ["AS/NZS 3500.1:2021"], "Detailed under superseded AS/NZS 3500.1-2015",
        "As-drawn riser for an 8-storey residential tower; verify against 2021 edition before reuse.",
    ),
    (
        "project_precedent", "unverified", "hydraulic", "P2308-HYD-112", "1",
        "TMV Blending Valve Detail -- Patient Care Bathroom",
        "Northgate Private Hospital", "J. Alcock", "M. Okafor", "S. Patel", "Mar 2023",
        ["AS/NZS 3500.4:2021", "PCA B2D5"], None,
        "As-drawn precedent for a health-care patient-care TMV install.",
    ),
    (
        "project_precedent", "unverified", "mechanical", "P1907-MEC-220", "3",
        "Carpark Jet Fan Layout -- Basement 2",
        "Coastal Quarter Mixed Use", "R. Nguyen", "T. Bianchi", None, "2018",
        ["AS 1668.2-2012"], "Detailed under superseded AS 1668.2-1991 transitional guidance",
        "As-drawn precedent, large basement carpark; detailed method not simple method.",
    ),
    (
        "project_precedent", "unverified", "mechanical", "P2402-MEC-071", "1",
        "AHU Plant Room Layout -- Roof Level",
        "Elmhurst Corporate Campus", "R. Nguyen", None, None, "Jan 2024",
        ["AIRAH DA09"], None,
        "As-drawn precedent, not yet checked -- drawn_by only, no checked_by/approved_by.",
    ),
    (
        "project_precedent", "unverified", "hydraulic", "P1804-HYD-330", "0",
        "Grease Arrestor Installation -- Food Court Tenancies",
        "Bellview Shopping Centre", "J. Alcock", "M. Okafor", "S. Patel", "2018",
        ["AS/NZS 3500.2:2021"], "Detailed under superseded AS/NZS 3500.2-2015",
        "As-drawn precedent, multi-tenancy shared arrestor arrangement.",
    ),
]


def seed(conn, tenant_id: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "DELETE FROM public.drawings WHERE tenant_id = %s AND source_ref = %s",
            (tenant_id, SEED_MARKER),
        )
        deleted = cur.rowcount
        for fixture in FIXTURES:
            (tier, validation_status, discipline, drawing_no, revision, title,
             project, drawn_by, checked_by, approved_by, drawing_date,
             referenced_standards, superseded_edition, note) = fixture
            cur.execute(
                """
                INSERT INTO public.drawings
                    (tenant_id, tier, validation_status, discipline, drawing_no,
                     revision, title, project, drawn_by, checked_by, approved_by,
                     drawing_date, referenced_standards, superseded_edition, note,
                     source_ref)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (tenant_id, tier, validation_status, discipline, drawing_no,
                 revision, title, project, drawn_by, checked_by, approved_by,
                 drawing_date, json.dumps(referenced_standards), superseded_edition, note,
                 SEED_MARKER),
            )
    conn.commit()
    print(f"  Removed {deleted} previously-seeded row(s); inserted {len(FIXTURES)} fixture row(s).")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant-id", default=None)
    args = parser.parse_args()

    conn = _connect()
    try:
        tenant_id = _resolve_tenant_id(conn, args.tenant_id)
        seed(conn, tenant_id)
    finally:
        conn.close()

    print("Done.")


if __name__ == "__main__":
    main()
