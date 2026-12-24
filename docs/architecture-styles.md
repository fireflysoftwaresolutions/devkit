# Choose an architecture style

Use this guide when you start a system or a module, or when somebody proposes to split one. Start from the simplest
style that meets the forces, and make every step up pay for itself.

## The decision aid

Answer in order, and stop at the first style that meets every force you wrote down with a number.

1. **One domain, small, short life, one owner?** A script or a plain application.
2. **A new product, one team, boundaries still being learned?** A modular monolith.
3. **Do some parts need different trust, scaling, or exposure, but the same release?** A modular monolith started in
   several process roles.
4. **Is the work rare or in bursts, short, and stateless?** Functions, for that work only.
5. **Can the work happen later, or does one fact have many consequences?** Events and a queue, inside any style above.
6. **Must teams release alone, with a measurement that proves it?** Microservices.

| Style | Choose it when | Do not choose it because |
| --- | --- | --- |
| Script or plain application | One domain, small, short life, one owner | It is quick today, and it will grow for years |
| Modular monolith | The default for a new product: one team, boundaries still being learned, changes that must be atomic | "We will put boundaries later." Without checks in CI (imports, one schema per module, one public file) it becomes a plain monolith |
| Modular monolith with several process roles | Parts need different trust, scaling, or exposure, and share a release: a public site, a private admin, workers, a reader of untrusted files | It looks like microservices. It is one code base and one image, started in different roles |
| Microservices | At least two are true and measured: teams that must release alone; very different load or availability; legal or security isolation; a technology the rest cannot use. And the boundaries have been stable for a while | "It scales," "it is modern," or the module is big. The price is distributed transactions, versioned contracts, tracing, and a team that runs it |
| Functions | Rare or bursty events and short, stateless work: files, webhooks, schedules, glue between cloud services | Long tasks, constant high load, strict latency, many database connections, or a need to run everything on a laptop |
| Events and queues | The work can happen later, or one fact has many consequences. Write the event with the data it tells of (an outbox) | The caller needs the answer now |
| Event sourcing, separate read models | The history itself is the product, or reads and writes differ greatly | An activity log is enough. Moving into event sourcing, or out of it, is expensive |

The limits that decide most often:

- A function on AWS Lambda stops after 15 minutes, and each concurrent one can open its own database connection, so a
  relational database needs a proxy in front.
- A monolith keeps its boundaries only when CI fails on a forbidden import.
- A service split before its boundaries are known costs what microservices cost and gives none of what they give.

## Questions that come with every style

- **A managed service or your own?** Managed, unless it cannot meet a force with a number (cost at your real volume,
  where data must live, a feature it lacks). Count the hours of the person who would run your own.
- **A broker or the database you have?** Start with a table in the database: the event and the data are written in one
  transaction. A broker is worth it when several systems read the same events, the volume hurts the database, or events
  must be replayed.
- **An integration that does not exist yet?** Write its port. The port answers "not connected" and offers the manual
  path. It never fakes a success, and one test covers every such port.

## What the record must hold

`dev plan new "<title>" --kind architecture` gives the template and `dev flow check <file>` names what is missing:

- the forces, each with a number and where it comes from;
- at least two options that somebody would defend, with what each costs to run and to undo;
- for microservices, two reasons with a measurement;
- the boundaries, the contracts, and the check in CI that keeps each one;
- the threats, and what each part can never do;
- the signs that would justify a split later, with a threshold, and what would be split first;
- what was left out on purpose;
- each claim as proven by a run, read in a source, or assumed.

A threshold is a starting value, never a fact. Change it when you measure.

## Three examples

- **A shop sends a file each night, and 20 stores call a webhook now and then.** Short, rare, stateless: functions, with
  a queue for the retries.
- **A new parcel locker product, four people, rules that change each week.** A modular monolith. The part that talks to
  the locks runs as its own process role, because it is exposed to the internet.
- **"Let us build the new product as eight services."** One team and a domain nobody has built yet: no measured reason,
  and boundaries that will move. Build the modules first, and write down the sign that would split one.

## Sources

Read on 2026-12-24:

- [Monolith First](https://www.martinfowler.com/bliki/MonolithFirst.html), Martin Fowler. It also says that the evidence
  is anecdotal.
- [In defense of the monolith](https://www.infoq.com/articles/monolith-defense-part-1), InfoQ: a monolith lasts only
  with modules defined from the start.
- [Lambda quotas](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html) and
  [Lambda with RDS Proxy](https://aws.amazon.com/blogs/compute/using-amazon-rds-proxy-with-aws-lambda), AWS.
- [Event sourcing pattern](https://learn.microsoft.com/azure/architecture/patterns/event-sourcing) and
  [CQRS pattern](https://learn.microsoft.com/azure/architecture/patterns/cqrs), Microsoft.

The advice on brokers, on managed services, and on pending integrations is devkit's own experience, not a citation.
