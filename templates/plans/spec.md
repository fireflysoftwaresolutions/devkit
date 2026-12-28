## Summary

_One paragraph: the feature, who it is for, and the outcome it creates._

## Problem

_What users cannot do today, and what it costs them. Evidence first._

## Users and scenarios

- _`As a <role>, I want <capability>, so that <outcome>.`_

## Requirements

| ID | Requirement | Priority |
| --- | --- | --- |
| R1 | _The system shall …_ | _must / should / could_ |

## Slices

Each slice is a piece a user can use on its own; slices are built and shipped in order. Its "Check it live" line is the one thing
a person does in the running product to see the slice work.

| Slice | Criteria | Check it live |
| --- | --- | --- |
| _1. The smallest piece a user can use_ | _`<KEY>-AC-1`, `<KEY>-AC-2`_ | _Open … and … : … appears_ |

## Out of scope

- _…_

## User experience

_Flows, states (empty, loading, error), copy, accessibility. Link designs._

## API and data

_Contract changes (OpenAPI, events, schema), migrations, compatibility, versioning._

## Acceptance criteria

- Key: _2 to 12 upper-case letters and digits, unique among the project's specs, such as SHOP_

Each criterion's id is `<KEY>-AC-<n>`, numbered from 1 and never reused; a split criterion takes a letter
(`<KEY>-AC-4b`). The test that proves it names the id, and `dev flow check <spec>` lists each criterion no test names.

- [ ] _`<KEY>-AC-1` (R1) Given … when … then …_

## Metrics

_How the team can tell that it works after release._

## Risks and open questions

- _…_
