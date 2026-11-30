# Working rules for Claude in this repository

## Project and scope
* The golf swing analyzer lives in `golf-swing-analyzer/`. Start with its `STATUS.md`.
* The user's brief `sse-gl1-update.md` (2026-11-30) uses Sony's SSE-GL1 as a benchmark. It
  applies to **Parts 1 and 2 only**, which run on the existing M5Stack StickS3 / BMI270.
* **Part 3 is our own device** (custom board, LSM6DSV320X, own clamp). Don't carry the brief's
  StickS3 constraints into Part 3. When a change could touch both paths, or the scope is
  unclear, ask the user which part it's for.

## Keep context saved (the user's rule, 2026-11-30)
Work can run for hours in a cloud session while the user's computer is off. The context can
be compacted or restarted at any time. So:

1. **`WORKLOG.md`** (repository root) is the hand-off file. It holds:
   * the current task;
   * the plan, with what is done and what comes next;
   * findings not yet written into the docs;
   * open questions for the user;
   * the last commit.

   Update it after every milestone, and at least once an hour while working. Then commit
   and push it with the work.
2. **On every start, and whenever the context looks refreshed** (you see a summary instead
   of the full history, or you're unsure what you were doing):
   * read `CLAUDE.md`, then `WORKLOG.md`, then `golf-swing-analyzer/STATUS.md`;
   * run `git log --oneline -5` and `git status`;
   * continue from WORKLOG's next step. Don't redo finished steps.
3. **Hourly check-in.** At the start of a long working session, schedule a recurring hourly
   job with CronCreate, at an off-minute such as `17 * * * *`. Its prompt: "Hourly check-in:
   follow CLAUDE.md 'Keep context saved' step 2, save WORKLOG.md, then continue the next
   step if idle."
   * When nothing in WORKLOG can go on without the user or hardware, delete the job
     (CronDelete) and say what is waiting on the user.
   * Recurring jobs expire after 30 days.
4. `STATUS.md` records the project's state; `WORKLOG.md` only the work in flight. Move
   finished findings into the docs and STATUS, then trim WORKLOG.

## Git
* Commit in small steps and push regularly, so nothing lives only in one session.
* If a push is refused for lack of permission:
  * keep committing locally;
  * note it in WORKLOG;
  * tell the user. The repository is public, so cloning works, but pushing from a cloud
    session needs the Claude GitHub app with write access to `alvin-KZ83/golf-swing-analyzer`.
