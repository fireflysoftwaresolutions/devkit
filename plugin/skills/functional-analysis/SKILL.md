---
name: functional-analysis
description: "Turn a request into the functional analysis that design, build and tests share: use cases, business rules, edge cases, acceptance criteria (Given/When/Then). Use when a request is a new feature, changes what users see or is unclear, before design or code, and to check that each criterion has a test."
---

# Functional analysis

Record who decided: in auto, devkit takes a decision of class `take` or `tell` and marks it automatic, which is never the
developer's answer. In guided, the decision waits for the developer. Neither mode invents missing domain facts or replaces the assigned technical
review; identify unresolved requirements and continue independent work.

Build the right thing before you build it right. A functional analysis turns a request into numbered rules and
acceptance criteria that can be tested, so the Software architect, the builders, and the QA engineer work from the
same list, and every criterion ends up with a test that proves it.

## The procedure

1. **Read first.** The code that owns the behavior, the docs, the handoff note, and the specs that exist
   (`dev plan ls`). Ask nothing the material already answers.
2. **Find the question behind the request.** What problem does it solve, for whom, and how do they know it is
   solved? The solution in the request is one option, not the requirement.
3. **Write the spec** with `dev plan new "<feature>" --kind spec`, section by section (the outline below).
4. **Walk the edge-case checklist** and turn each relevant row into a rule or a criterion.
5. **Turn open questions into decisions** (below), then revise the spec with the answers.
6. **Hand off** to the members who design, draw, and test it (below).

## The spec outline

The spec template's sections, and what goes in each:

| Section | What goes in it |
| --- | --- |
| Summary | The feature, who it is for, and the outcome, in one paragraph |
| Problem | The question behind the request, with evidence: what users cannot do today and what it costs them |
| Users and scenarios | The actors and their goals; a use case or user story per goal, with its main, alternative, and exception flows |
| Requirements | Business rules `R1`, `R2`, …, each testable, with its priority (must, should, could) |
| Slices | The pieces a user can use on their own, in build order; each with its criteria and one "Check it live" line |
| Out of scope | The non-goals, said plainly, so nobody builds them |
| User experience | Flows and states (empty, loading, error, success), copy, accessibility; links to the designs |
| API and data | The data and its states (a table of states and the events that move them); the contract and schema changes |
| Acceptance criteria | The spec's `- Key:`, then Given/When/Then criteria; each has an id `<KEY>-AC-<n>` and names the rule it proves |
| Metrics | Non-functional needs with numbers, and how the team can tell it works after release |
| Risks and open questions | Each open question with its decision id once asked |

Add a **Glossary** section for the domain's terms (the `domain-modeling` skill), or update the project's glossary
when it keeps one. Use the same word for the same thing in the spec, the code, and the tests.

A use case, with its flows:

```markdown
### UC-1 Export a month of invoices
Actor: finance clerk · Goal: get a month's invoices into a spreadsheet · Trigger: month-end close
Main flow: 1. The clerk picks a month that has ended. 2. The system streams a CSV file. 3. The download starts.
Alternative: 1a. The month has no invoices: the system says so and creates no file.
Exception: 2x. The invoice store does not answer within 10 s: the export stops with a retry message.
```

## Business rules

One rule per line, numbered, with an outcome someone can observe:

| Untestable | Testable |
| --- | --- |
| Exports should be fast | `R4`: an export of up to 10,000 invoices finishes in under 5 s in 95 percent of exports |
| Handle invalid months | `R2`: a month that has not ended is refused with "Choose a month that has ended" |

## The edge-case checklist

Go through every row. Each one ends as a rule, a criterion, or "does not apply" with the reason.

| Edge | Ask |
| --- | --- |
| Empty | No data; empty input; a blank or missing field |
| One | Exactly one item |
| Many | The largest realistic volume; pagination; the time it takes |
| Limits | Zero, negative, minimum, maximum, maximum plus one; length limits; rounding and currency |
| Text | Unicode and emoji; right-to-left scripts; values at 10 times the usual length; spaces before or after a value |
| Time | Time zones, daylight saving changes, end of month, leap years, midnight, clock skew |
| Permissions | Each role; no permission; another tenant's data; access revoked during the flow |
| Concurrency | Two users at once; a double submit; a retry after a timeout (idempotency) |
| States | Each state's allowed transitions; a deleted, archived, or locked record |
| Dependencies | Each dependency slow, down, wrong, or partly done: one row per dependency |
| Existing data | Old records without the new field, duplicates, the migration of what is stored |
| Access and language | Keyboard only; screen readers; other languages; the formats of dates and numbers |

## Non-functional needs, with numbers

Performance (a percentile and a load), volume, availability, security and personal data, accessibility (WCAG 2.2
AA unless the project says otherwise), compatibility (browsers, API versions), and what is logged or measured.
"Fast," "secure," and "scalable" are not requirements until they have a number or a named standard.

## Slices: each one has a "Check it live" line

Split the feature into slices a user can use on their own, in the order they are built. Each slice lists its
criteria and has one "Check it live" line: the one thing a person does in the running product to see the slice work,
such as "Open Invoices, pick October, choose Export: a file with 1,204 rows downloads." A slice nobody can check live
is not a slice yet: merge it with the next one.

| Slice | Criteria | Check it live |
| --- | --- | --- |
| 1. Export a month that has ended | EXPORT-AC-1, EXPORT-AC-3 | Open Invoices, pick October, choose Export: the CSV downloads |

## Acceptance criteria

Each criterion has an id, names the rule it proves, and uses concrete values:

```gherkin
EXPORT-AC-3 (R2) Refuse a month that has not ended
  Given a finance clerk on the invoice list on 2026-11-08
  When they export the month 2026-12
  Then the export is refused with "Choose a month that has ended"
  And no file is created
```

- **One behavior per criterion,** with an outcome someone can observe: a value, a message, a stored state, an event.
- **Ids are `<KEY>-AC-<n>`.** The spec states its key once, in its `- Key:` field: 2 to 12 upper-case letters and
  digits, a letter first, unique among the project's specs (`EXPORT`). `n` counts from 1; a criterion split in two
  takes a letter (`EXPORT-AC-4b`). Never reuse or renumber an id: a dropped criterion keeps its id, marked dropped. A
  bare id with no key matches every spec's criteria, so the trace cannot tell which one a test proves.
- **A criterion of a later release** says so in its text, `(second release)`, so the trace lists it as deferred
  instead of untraced.
- **Every rule has at least one criterion,** and every criterion names its rule.
- **Ask what wrong program would pass the examples.** Write its name down; when there is one, add the case that stops it.
  Refusing 2026-12 in November is also what a program that compares month numbers does: add the current month, and
  January of the next year.

## Traceability: every criterion has a test

The criterion's id appears in the name, the docstring, or a comment on the line before the test that proves it, so
anyone can find the test from the spec and the spec from the test. It is the one id of a plan that delivered code
may carry:

```python
def test_export_ac_3_refuses_a_month_that_has_not_ended():
    """EXPORT-AC-3: a month that has not ended is refused, and no file is created."""
```

In frameworks with text names, put the exact id in the name: `it("EXPORT-AC-3: refuses a month that has not ended")`,
`@DisplayName("EXPORT-AC-3: refuses a month that has not ended")`. A name with underscores carries the key and the
number with underscores: `export_ac_3`.

`dev flow check <spec>` reads the ids, never the prose, so it works in any language. Run it from the repository
(or pass `--tests <folder>`): it lists each criterion no test names, each id in the tests that no spec of the
project defines, and each bare `AC-<n>` as a warning, and exits 1 on the first two. `--json` gives each criterion
with its tests (path and line) and its state: `traced`, `untraced`, `deferred`, `unknown` or `bare`.

- The **QA engineer (Mouse)** runs the trace, then judges whether each named test proves its criterion: the trace
  finds only a missing name, never a weak test.
- The **Code reviewer (Seraph)** refuses a feature whose criteria have no test.

## Open questions become decisions

Ask the developer only what the material cannot answer. Ask one decision per question, and give its options and
your recommendation:

```bash
dev crew ask --decision "Skip empty lines or reject the file?" --options "A: skip | B: reject" --recommend A \
  --class tell
```

Record the answer in the spec and version it: `dev plan revise <file> --why "<decision>: <answer>"`. A guess
written as a rule becomes a defect that the tests then protect.

## Hand off

The Business analyst (The Oracle) does `requirements` work and the Product owner (Councillor Hamann) approves it.
The hand-off names the spec's path and who takes it next:

| To | For | From the spec |
| --- | --- | --- |
| Software architect (The Architect) | Design: components, contracts, an ADR | Rules, data and states, non-functional needs |
| UX designer (Sati) | Screens and flows | Use cases, states, edge cases, copy |
| QA engineer (Mouse) | The test plan and the criterion-to-test map | Acceptance criteria and their ids |
| Tech lead (Morpheus) | Routing the build steps, and the approval | The spec, and the decisions still open |

## Done when

- Every rule is numbered and testable, and every row of the edge-case checklist is answered.
- Every criterion has an id `<KEY>-AC-<n>`, the rule it proves, and concrete values in Given/When/Then, and no named
  wrong program passes.
- Every slice has its criteria and one "Check it live" line.
- Open questions were asked as decisions, not guessed, and the spec is revised with the answers.
- The hand-off names the Software architect, the UX designer, the QA engineer, and the tech lead.
