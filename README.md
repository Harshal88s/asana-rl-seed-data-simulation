# Asana Workspace Seed-Data Simulator

Generates a realistic, internally consistent SQLite database of an Asana-style workspace (organisation, teams, users, projects, sections, tasks, subtasks, comments, tags and custom fields). It is designed as seed data for reinforcement-learning environments in which an agent operates a project-management tool, where unrealistic or contradictory data would teach the agent the wrong things.

## Data model

13 tables defined in [`schema.sql`](schema.sql); entity-relationship diagram in [`docs/er_diagram.png`](docs/er_diagram.png).

![ER diagram](docs/er_diagram.png)

## How realism is enforced

| Rule | Implementation |
|---|---|
| Headcount mirrors a B2B SaaS company | 10 teams with fixed shares (Engineering 30%, Sales 14%, Customer Success 12% ...); about 15% of people sit on a second team |
| Projects fit the team | Each team runs its own project types (sprints and bug trackers for Engineering, pipelines for Sales, month-end close for Finance), each with its own section workflow |
| Assignees are plausible | Assignees are always members of the project's team; 15% of tasks are unassigned |
| Time is consistent | Tasks are created after their project, comments after their task and before completion, and completion after creation; timestamps favour weekday working hours |
| Completion depends on age | Older tasks are more likely to be finished; completion lag is log-normal (median about 1.4 days, long tail) |
| Structure stays valid | Subtasks inherit their parent's project and section; custom-field values only use fields defined on the task's project |

Eight SQL integrity checks run after every generation and the script exits with an error if any fails.

## Usage

Python 3.10+, standard library only.

```bash
python src/generate.py                                   # 500 users -> output/asana_simulation.sqlite
python src/generate.py --users 2000 --seed 7 --out output/large.sqlite
pip install pytest && pytest -q                          # 4 tests
```

Output for the default settings (seed 42, reference date 1 Jan 2026):

| Table | Rows |
|---|---|
| users | 500 |
| team_memberships | 573 |
| projects | 96 |
| sections | 445 |
| tasks (incl. subtasks) | 7,940 |
| comments | 7,776 |
| task_tags | 3,936 |
| custom_field_values | 12,575 |

44.5% of tasks are complete. The same seed always produces the same database.

## Limitations

- Names, task titles and comments come from fixed templates rather than a language model, so text variety is limited.
- No attachments, followers, dependencies between tasks or portfolio-level objects.
- Distribution parameters (team shares, completion rates, comment counts) are assumptions, not fitted to real Asana usage data.
