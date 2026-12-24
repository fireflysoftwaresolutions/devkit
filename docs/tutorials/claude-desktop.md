# Tutorial: your first task in Claude Desktop's Code tab

In this tutorial you open a project in the **Code** tab of Claude Desktop, check that devkit is active, and give
devkit's crew a real task: a small reading-list web page. On the way you learn to read everything devkit shows you:
the status block, the progress updates, the moments it waits for you, the crew graph, and the dashboard. It takes
about 30 minutes, most of it while the crew works.

In Claude Desktop, development happens in the **Code** tab. It runs Claude Code on your Mac with the same settings,
hooks, skills, and crew as Claude Code in Terminal. The **Chat** and **Cowork** tabs do not change code: they
report and plan (see [Claude Desktop chat and Cowork](desktop-chat-and-cowork.md)).

## What you need

- devkit installed on your Mac, with Claude Code chosen in the setup wizard and every line of `dev doctor` showing
  `✓`. If you have not installed it yet, follow
  [Your first install, step by step](../getting-started.md#your-first-install-step-by-step).
- Claude Desktop for Mac, signed in with a Claude account that includes Claude Code.
- Bypass mode allowed, for the setup devkit recommends. In Claude Desktop, open **Settings › Code** and turn on
  **Allow bypass permissions mode**. devkit never turns it on for you, because that switch is your consent. On Team
  and Enterprise plans there is no switch, and your organization decides; `dev doctor` tells you which case you are
  in. Without it, choose **Accept edits** in step 2.

## Step 1: create the project folder

A project is a folder with your code in it. Create one in Terminal (Command-Space, type `Terminal`, press Return):

```bash
dev new reading-list
```

It creates `~/Development/_local/reading-list` and prints that path. For a project from GitHub, run
`dev clone <owner>/<repo>` instead; it goes to `~/Development/<owner>/<repo>`.

## Step 2: open the project in the Code tab

1. In Claude Desktop, click **Code** at the top of the window.
2. Open the environment selector under the box where you type, and choose **Local**. A **Cloud** or **SSH** session
   runs on another computer, without devkit.
3. Click the project folder control next to it and choose `~/Development/_local/reading-list`. In the folder window,
   Command-Shift-G lets you type the path.
4. Leave **Worktree** off. When you need a separate copy of a branch, devkit makes one in its own place
   (`dev wt new`), which keeps the workspace tidy.
5. In the mode selector, choose **Bypass permissions**. Claude then works without asking before each command, with
   your permissions: what it runs is at your risk, and devkit refuses nothing. Choose **Accept edits** if you want to
   approve each command. Check the selector before your first message, because Claude Desktop remembers the mode per
   folder.

## Step 3: check that devkit is active

Before you type, look at the top of the session: devkit shows a short welcome there. For this new project it reads:

```text
devkit · reading-list · new project
› No history yet: say what you want to build
· main · no commits yet
```

It is `dev status` in a few lines: what needs you, what runs, what is next, and where you are. [Concepts › The
session-start welcome](../concepts.md#the-session-start-welcome) explains each line.

Type this and press Return:

```text
What is this project, and what is its status?
```

The reply starts with a bold line that begins with `[Firefly> DevKit]`, followed by three bullets. For example:

```markdown
**[Firefly> DevKit]** reading-list · `main` · Project status
- **Done:** read the project: an empty git repository with no commits and no tasks yet.
- **Check:** – nothing to verify, a status question
- **Next:** tell me what to build; I plan it and bring in the crew.
```

That block is the **status block**. Every development reply starts with it, so it also proves that devkit's rules are
loaded in this session. If the reply has no such line, go to [When something goes wrong](#when-something-goes-wrong).

## Step 4: give the crew a task

Type this request and press Return:

```text
Build a one-page web app in this folder where I can add books to a reading list and mark them as read. Keep the
list in the browser, add tests, and write a short README that explains how to open it.
```

What happens, and what you see:

1. **devkit reminds the tech lead how to route.** Along with your request, devkit reminds Claude that it is the tech
   lead: declare the request's kinds of work by their ids from the catalog and route each to the member the RACI
   makes Responsible. For this request, the tech lead declares front-end work, done by the Frontend engineer (Trinity)
   and approved by the Code reviewer (Seraph).
2. **Claude answers as the tech lead (Morpheus).** He posts a plan and an estimate. Work under ten minutes he does
   himself; this request gets steps for the crew.
3. **The crew starts.** Each member the tech lead launches appears in the conversation as an agent with its description,
   for example `Frontend engineer (Trinity): reading list page`.
4. **Progress updates arrive** after each finished step, and every ten minutes or so while a long step runs.
5. **The final report** closes the run: what changed, the evidence, what is not done, and the next step.

You can keep typing while the crew works. A question such as `How is it going?` gets an answer built from devkit's
records.

## Step 5: read what devkit shows you

### The status block, line by line

```markdown
**[Firefly> DevKit]** reading-list · `main` · Reading list
- **Done:** the page adds books and marks them as read; the list stays after a reload.
- **Check:** ✓ 6 tests pass in a headless browser
- **Progress:** 3 of 4 steps · now 4. review · 31m active of ~45m · ETA ~10m–15m
- **Crew:** Frontend engineer (Trinity) ✓ the page · QA engineer (Mouse) ✓ the tests · Code reviewer (Seraph) ▸ the review
- **Next:** the Code reviewer finishes the review, then I write the final report.
```

| Line | What it tells you |
| --- | --- |
| Header | The project, the branch, and the task in a few words |
| **Done** | What was done or found, in one sentence |
| **Check** | The proof. `✓` checked in this session, `⚠` partly or not checked, `✗` failed, `–` nothing to check |
| **Progress** | Required while a run is going: steps done of the total, the step running now, active time against the estimate, and when it is likely to finish. When it is missing, devkit reminds the agent at your next development prompt instead of sending the reply back |
| **Crew** | Only when crew members work: each one by its role and name, with `▸` working, `✓` done, or `✗` failed |
| **You** | Only when something waits for you: an action on your Mac or account, such as signing in; in guided mode, also a decision that is yours |
| **Next** | The next step, and who takes it |

macOS shows a notification when a run finishes or gets blocked, so you can switch to other work.

### When devkit waits for you

In auto, the default, the crew takes technical decisions with their recommended option and records them. Taste, and what
only you may decide, such as spending or publishing, wait for you on the **You** line, next to what you alone can do on
your Mac or account, such as signing in. In guided mode (`dev crew mode guided`), a crew member that reaches a choice that is yours, for example whether
finished books move to the bottom of the list, stops, and Claude shows you the question with its options and a
recommendation. Pick an option or type your answer; the tech lead records it and the member goes on.

devkit holds no command for your OK. Claude acts with the permissions of its mode (see
[Concepts › Agents act with your permissions](../concepts.md#agents-act-with-your-permissions)). When a `dev` command
refuses something, such as a push without local CI evidence, the conversation shows the reason, and Claude follows
it.

### The crew graph

The crew graph shows the whole run at once, with every step, what it waits for, the crew member on it, and what
waits for you. Ask in the session:

```text
Show the crew graph.
```

Or, in Terminal, run `dev crew graph --latest` (the newest run on this Mac). The steps carry `✓` done, `▸` running,
`◇` ready to start, `○` waiting for another step, `✗` blocked, `–` skipped, and `!` reopened to check again; the
[Claude Code tutorial](claude-code.md#the-crew-graph) shows a full example.

### The dashboard

Run `dev dashboard` in Terminal, or ask Claude to open the dashboard. Your browser opens devkit's dashboard, a page on
your Mac that updates by itself while it is open. It opens on **Now**, which says in one sentence whether anything
needs you and when your run lands. Open **Background** (or press `g` then `b`): your run is there with
every step, who owns it, and anything waiting for you.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/dashboard/background-1440-dark.webp">
  <img src="../images/dashboard/background-1440-light.webp" alt="The dashboard's Background work view: four figures (one decision waiting for you, one run running and one blocked, one CI failure in 14 days, and five scheduled jobs, with doctor failed on its last run), the waiting decision with its options and an Open the run button, the two run cards with their steps and owners, and a failed CI result with the first error from its log." width="100%">
</picture>

The [Dashboard](../dashboard.md) guide describes every view.

## Step 6: finish

The run ends when every approver has reviewed the work they own: here, the Code reviewer (Seraph) reviews the Frontend
engineer's page. The final report starts with the status block, then lists what changed and what is not done. Ask
Claude how to open what it built: a one-page app is a file that opens in your browser.

devkit records the session in the project's handoff note, so the next session, in any app or terminal, starts from
where this one stopped.

## When something goes wrong

| What you see | What to do |
| --- | --- |
| The reply has no `[Firefly> DevKit]` line | Check that the environment is **Local**. Then start a new session in the same folder and ask again. Still missing: run `dev doctor` in Terminal and follow the fix it prints |
| No **Bypass permissions** in the mode selector | Turn on **Settings › Code › Allow bypass permissions mode**. On a Team or Enterprise plan, ask your administrator, or use **Accept edits** |
| Claude asks before every command | The mode selector shows another mode. Choose **Bypass permissions** (or **Accept edits**) |
| devkit changed, but the session behaves as before | Sessions read devkit's rules and hooks when they start. After `dev update` or `dev install`, start a new session |
| A `dev` command refused something | Expected: the command checks its own work and told Claude the right way |
| The work seems stuck | Look at the **You** line, or ask for the crew graph. In guided mode, a step that says `waiting for decision D1` waits for your answer |
| You asked for a code change in **Chat** or **Cowork** | Those tabs send you here: open the project in the **Code** tab |

[Troubleshooting](../troubleshooting.md) has more problems and their fixes.

See also [Where to use devkit](../surfaces.md), [The crew](../crew.md), and [Agent setup › Claude Desktop and the ChatGPT
app](../agent-setup.md#claude-desktop-and-the-chatgpt-app).
