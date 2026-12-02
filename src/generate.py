"""Generate a synthetic Asana-style workspace as a SQLite database.

The data follows ``schema.sql`` and is meant as seed data for reinforcement
learning environments that act on a project-management tool. Generation is
deterministic for a given seed, uses only the Python standard library, and
enforces the realism rules listed in the README (assignees belong to the
project's team, completion follows creation, subtasks stay in their parent's
project, and so on).

    python src/generate.py                       # 500 users -> output/asana_simulation.sqlite
    python src/generate.py --users 2000 --seed 7 --out output/large.sqlite
"""

from __future__ import annotations

import argparse
import random
import sqlite3
import uuid
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FIRST = ["Aarav", "Priya", "Rohan", "Ananya", "Vikram", "Sneha", "Arjun", "Kavya", "Rahul", "Isha",
         "Daniel", "Emma", "Liam", "Olivia", "Noah", "Sophia", "Lucas", "Mia", "Ethan", "Chloe",
         "Mei", "Kenji", "Fatima", "Omar", "Elena", "Mateo", "Zara", "Tomás", "Hannah", "Yusuf"]
LAST = ["Sharma", "Patel", "Iyer", "Reddy", "Kulkarni", "Mehta", "Nair", "Gupta", "Smith", "Johnson",
        "Brown", "Garcia", "Miller", "Davis", "Wilson", "Chen", "Tanaka", "Khan", "Rossi", "Silva",
        "Müller", "Novak", "Okafor", "Haddad", "Kim", "Lopez", "Andersen", "Costa", "Ali", "Walker"]

# team name -> (share of headcount, project types it runs)
TEAMS = {
    "Engineering":      (0.30, ["sprint", "bug_tracker", "roadmap"]),
    "Product":          (0.08, ["roadmap", "research"]),
    "Design":           (0.06, ["sprint", "research"]),
    "Data":             (0.06, ["sprint", "roadmap"]),
    "Marketing":        (0.10, ["campaign", "content"]),
    "Sales":            (0.14, ["pipeline", "campaign"]),
    "Customer Success": (0.12, ["onboarding", "bug_tracker"]),
    "Finance":          (0.05, ["close", "roadmap"]),
    "People":           (0.05, ["onboarding", "roadmap"]),
    "IT":               (0.04, ["bug_tracker", "roadmap"]),
}

SECTIONS = {
    "sprint":      ["Backlog", "To Do", "In Progress", "In Review", "Done"],
    "bug_tracker": ["Triage", "Confirmed", "Fixing", "Verified", "Closed"],
    "roadmap":     ["Now", "Next", "Later", "Shipped"],
    "research":    ["Questions", "Interviews", "Synthesis", "Published"],
    "campaign":    ["Ideas", "Planning", "In Production", "Live", "Wrapped"],
    "content":     ["Pitches", "Drafting", "Editing", "Published"],
    "pipeline":    ["Prospecting", "Qualified", "Proposal", "Negotiation", "Closed"],
    "onboarding":  ["Kick-off", "Setup", "Training", "Go-live", "Complete"],
    "close":       ["Pre-close", "Reconciliations", "Review", "Closed"],
}
DONE_SECTIONS = {"Done", "Closed", "Shipped", "Published", "Wrapped", "Complete", "Verified"}

TASK_VERBS = {
    "sprint":      ["Implement", "Refactor", "Write tests for", "Add metrics to", "Migrate", "Review"],
    "bug_tracker": ["Fix", "Investigate", "Reproduce", "Patch", "Add regression test for"],
    "roadmap":     ["Scope", "Define success metrics for", "Plan", "Ship", "Write spec for"],
    "research":    ["Interview users about", "Synthesise findings on", "Survey", "Benchmark"],
    "campaign":    ["Brief agency on", "Draft copy for", "Launch", "Report results of", "Set budget for"],
    "content":     ["Draft", "Edit", "Publish", "Commission graphics for", "Promote"],
    "pipeline":    ["Call", "Send proposal to", "Negotiate renewal with", "Demo for", "Follow up with"],
    "onboarding":  ["Kick off", "Configure SSO for", "Train admins at", "Import data for", "Run QBR with"],
    "close":       ["Reconcile", "Accrue", "Review variance in", "Post journal for", "Sign off"],
}
TASK_OBJECTS = {
    "sprint":      ["auth service", "billing API", "search index", "mobile onboarding", "audit log",
                    "rate limiter", "webhooks", "export pipeline", "dashboard filters", "SSO login"],
    "bug_tracker": ["login timeout", "duplicate invoices", "broken CSV export", "slow page load",
                    "missing notifications", "timezone offset", "upload failure", "crash on save"],
    "roadmap":     ["workflow automation", "AI summaries", "enterprise SSO", "usage-based pricing",
                    "data residency", "mobile offline mode", "admin console", "public API v2"],
    "research":    ["onboarding friction", "pricing perception", "reporting needs", "admin pain points"],
    "campaign":    ["Q3 webinar", "product launch", "partner promotion", "customer story series"],
    "content":     ["release notes", "case study", "how-to guide", "blog post", "newsletter"],
    "pipeline":    ["Acme Corp", "Globex", "Initech", "Umbrella Health", "Stark Logistics", "Wayne Retail"],
    "onboarding":  ["Acme Corp", "Globex", "Initech", "Umbrella Health", "Hooli", "Vandelay Imports"],
    "close":       ["bank accounts", "AWS spend", "payroll", "deferred revenue", "prepaid expenses"],
}
TAGS = ["urgent", "blocked", "customer-request", "tech-debt", "quick-win", "security",
        "compliance", "needs-design", "q-goal", "follow-up"]
COMMENTS = ["Picked this up.", "Blocked on review from {who}.", "Can we push the due date by a week?",
            "Shared a draft in the doc.", "Done, please verify.", "Adding {who} for context.",
            "Customer confirmed the fix.", "Moving to next sprint.", "Estimate looks low to me.",
            "Synced with {who}; plan agreed."]
CUSTOM_FIELDS = [("Priority", "enum", ["Low", "Medium", "High", "Critical"]),
                 ("Story points", "number", [1, 2, 3, 5, 8, 13]),
                 ("Effort", "enum", ["S", "M", "L", "XL"]),
                 ("Region", "enum", ["India", "EMEA", "Americas", "APAC"])]


class Generator:
    def __init__(self, n_users: int, seed: int, now: datetime):
        self.rng = random.Random(seed)
        self.n_users = n_users
        self.now = now
        self.rows: dict[str, list[tuple]] = {t: [] for t in [
            "organizations", "teams", "users", "team_memberships", "projects", "sections", "tasks",
            "comments", "tags", "task_tags", "custom_field_definitions", "custom_field_values"]}

    def uid(self) -> str:
        return str(uuid.UUID(int=self.rng.getrandbits(128), version=4))

    def ts(self, start: datetime, end: datetime) -> datetime:
        """Random timestamp in [start, end], weighted to working hours on weekdays."""
        span = max((end - start).total_seconds(), 60)
        for _ in range(10):
            t = start + timedelta(seconds=self.rng.uniform(0, span))
            if t.weekday() < 5 and 9 <= t.hour < 19:
                return t
        return t

    def build(self) -> None:
        r = self.rng
        org_id = self.uid()
        org_start = self.now - timedelta(days=3 * 365)
        self.rows["organizations"].append((org_id, "Northwind Cloud", org_start.isoformat()))

        # teams and users, with headcount split by team share
        team_ids, team_members = {}, {}
        users_by_team = {}
        remaining = self.n_users
        names = list(TEAMS)
        for i, name in enumerate(names):
            share = TEAMS[name][0]
            count = remaining if i == len(names) - 1 else max(3, round(self.n_users * share))
            remaining -= count
            users_by_team[name] = count
        seen_emails = set()
        for name in names:
            tid = self.uid()
            team_ids[name] = tid
            team_members[name] = []
            self.rows["teams"].append((tid, org_id, name))
            for _ in range(users_by_team[name]):
                first, last = r.choice(FIRST), r.choice(LAST)
                base = f"{first}.{last}".lower().replace("ü", "u").replace("á", "a")
                email, k = f"{base}@northwind.example", 1
                while email in seen_emails:
                    k += 1
                    email = f"{base}{k}@northwind.example"
                seen_emails.add(email)
                user_id = self.uid()
                role = r.choices(["member", "admin", "guest"], [0.9, 0.03, 0.07])[0]
                self.rows["users"].append((user_id, org_id, f"{first} {last}", email, role))
                team_members[name].append(user_id)
                self.rows["team_memberships"].append((tid, user_id))
        # ~15% of people also sit on a second team
        all_users = [(u, t) for t, us in team_members.items() for u in us]
        for user_id, home in all_users:
            if r.random() < 0.15:
                other = r.choice([t for t in names if t != home])
                team_members[other].append(user_id)
                self.rows["team_memberships"].append((team_ids[other], user_id))

        tag_ids = {}
        for tag in TAGS:
            tag_ids[tag] = self.uid()
            self.rows["tags"].append((tag_ids[tag], tag))

        for team in names:
            members = team_members[team]
            n_projects = max(2, round(len(members) / 6))
            for _ in range(n_projects):
                ptype = r.choice(TEAMS[team][1])
                self._project(team_ids[team], team, ptype, members, tag_ids, org_start)

    def _project(self, team_id, team, ptype, members, tag_ids, org_start) -> None:
        r = self.rng
        pid = self.uid()
        created = self.ts(max(org_start, self.now - timedelta(days=540)), self.now - timedelta(days=14))
        obj = r.choice(TASK_OBJECTS[ptype])
        label = {"sprint": f"{team} Sprint {r.randint(1, 40)}", "bug_tracker": f"{team} Bugs",
                 "pipeline": f"{r.choice(['North', 'South', 'West', 'Enterprise'])} Pipeline",
                 "close": f"Month-end Close {created:%b %Y}"}.get(ptype, f"{team}: {obj.title()}")
        self.rows["projects"].append((pid, team_id, label, ptype, created.isoformat()))

        section_ids = []
        for s in SECTIONS[ptype]:
            sid = self.uid()
            section_ids.append((sid, s))
            self.rows["sections"].append((sid, pid, s))

        fields = r.sample(CUSTOM_FIELDS, k=r.randint(1, 3))
        field_ids = []
        for fname, ftype, options in fields:
            fid = self.uid()
            field_ids.append((fid, options))
            self.rows["custom_field_definitions"].append((fid, pid, fname, ftype))

        for _ in range(r.randint(25, 90)):
            parent = self._task(pid, ptype, section_ids, members, created, None, tag_ids, field_ids)
            if r.random() < 0.2:  # subtasks inherit project and section
                for _ in range(r.randint(1, 4)):
                    self._task(pid, ptype, section_ids, members, parent["created"], parent,
                               tag_ids, field_ids)

    def _task(self, pid, ptype, section_ids, members, earliest, parent, tag_ids, field_ids) -> dict:
        r = self.rng
        tid = self.uid()
        created = self.ts(earliest, self.now - timedelta(hours=1))
        if parent:
            sid, sname = parent["section"]
            name = f"{r.choice(['Draft', 'Check', 'Update', 'Confirm', 'Document'])} "\
                   f"{r.choice(['details', 'numbers', 'owner sign-off', 'edge cases', 'next steps'])}"
        else:
            # older tasks are more likely to sit in a finished section
            age_days = (self.now - created).days
            p_done = min(0.85, 0.15 + age_days / 400)
            done_secs = [s for s in section_ids if s[1] in DONE_SECTIONS]
            open_secs = [s for s in section_ids if s[1] not in DONE_SECTIONS]
            sid, sname = r.choice(done_secs) if r.random() < p_done else r.choice(open_secs)
            name = f"{r.choice(TASK_VERBS[ptype])} {r.choice(TASK_OBJECTS[ptype])}"

        assignee = None if r.random() < 0.15 else r.choice(members)
        due = None
        if r.random() < 0.7:
            due = (created + timedelta(days=r.choice([2, 3, 5, 7, 10, 14, 21, 30]))).date().isoformat()
        completed = sname in DONE_SECTIONS
        if parent and parent["completed"]:
            completed = True
        completed_at = None
        if completed:
            lag = timedelta(hours=r.lognormvariate(3.5, 1.0))  # median ~1.4 days, long tail
            completed_at = min(created + lag, self.now).isoformat()
        description = r.choice(["", "See linked doc for context.", "Acceptance criteria in the spec.",
                                "Raised in weekly sync.", "Customer escalation."])
        self.rows["tasks"].append((tid, pid, sid, parent["id"] if parent else None, name, description,
                                   assignee, created.isoformat(), due, int(completed), completed_at))

        for _ in range(min(int(r.expovariate(0.7)), 8)):
            author = r.choice(members)
            text = r.choice(COMMENTS).format(who=self._name(r.choice(members)))
            when = self.ts(created, datetime.fromisoformat(completed_at) if completed_at else self.now)
            self.rows["comments"].append((self.uid(), tid, author, text, when.isoformat()))

        for tag in r.sample(TAGS, k=r.choices([0, 1, 2], [0.6, 0.3, 0.1])[0]):
            self.rows["task_tags"].append((tid, tag_ids[tag]))
        for fid, options in field_ids:
            if r.random() < 0.8:
                self.rows["custom_field_values"].append((tid, fid, str(r.choice(options))))
        return {"id": tid, "created": created, "section": (sid, sname), "completed": completed}

    def _name(self, user_id: str) -> str:
        if not hasattr(self, "_names"):
            self._names = {u[0]: u[2].split()[0] for u in self.rows["users"]}
        return self._names[user_id]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            path.unlink()
        con = sqlite3.connect(path)
        con.executescript((ROOT / "schema.sql").read_text())
        with con:
            for table, rows in self.rows.items():
                if rows:
                    marks = ",".join("?" * len(rows[0]))
                    con.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)
        con.close()


INTEGRITY_CHECKS = {
    "tasks whose assignee is not on the project's team": """
        SELECT COUNT(*) FROM tasks t JOIN projects p USING (project_id)
        WHERE t.assignee_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM team_memberships m WHERE m.team_id = p.team_id AND m.user_id = t.assignee_id)""",
    "tasks in a section of another project": """
        SELECT COUNT(*) FROM tasks t JOIN sections s USING (section_id) WHERE s.project_id <> t.project_id""",
    "subtasks in a different project from their parent": """
        SELECT COUNT(*) FROM tasks c JOIN tasks p ON c.parent_task_id = p.task_id
        WHERE c.project_id <> p.project_id""",
    "completed tasks without a valid completion time": """
        SELECT COUNT(*) FROM tasks WHERE completed = 1 AND (completed_at IS NULL OR completed_at < created_at)""",
    "open tasks with a completion time": "SELECT COUNT(*) FROM tasks WHERE completed = 0 AND completed_at IS NOT NULL",
    "comments dated before their task": """
        SELECT COUNT(*) FROM comments c JOIN tasks t USING (task_id) WHERE c.created_at < t.created_at""",
    "tasks created before their project": """
        SELECT COUNT(*) FROM tasks t JOIN projects p USING (project_id) WHERE t.created_at < p.created_at""",
    "custom-field values for a field of another project": """
        SELECT COUNT(*) FROM custom_field_values v JOIN custom_field_definitions d USING (field_id)
        JOIN tasks t USING (task_id) WHERE d.project_id <> t.project_id""",
}


def check(path: Path) -> dict[str, int]:
    con = sqlite3.connect(path)
    out = {name: con.execute(sql).fetchone()[0] for name, sql in INTEGRITY_CHECKS.items()}
    con.close()
    return out


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--users", type=int, default=500)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--now", default="2026-01-01T00:00:00", help="reference 'today' for timestamps")
    p.add_argument("--out", type=Path, default=ROOT / "output" / "asana_simulation.sqlite")
    args = p.parse_args()

    gen = Generator(args.users, args.seed, datetime.fromisoformat(args.now))
    gen.build()
    gen.write(args.out)

    print(f"Wrote {args.out}")
    for table, rows in gen.rows.items():
        print(f"  {table:26s} {len(rows):>8,}")
    problems = {k: v for k, v in check(args.out).items() if v}
    print("Integrity checks:", "all passed" if not problems else problems)
    if problems:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
