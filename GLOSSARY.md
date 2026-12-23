# PM Project Management

The language of a product that takes over paper jobs at one firm, which supervises construction projects for investors.

## Language

### People

**Firm** (фирмата):
The one company this product is built for. It supervises construction on behalf of investors and does not build.
_Avoid_: tenant, organization, customer

**Director** (директор):
The person at the **Firm** who runs the project budgets and, with an **Engineer**, judges whether something is useful.
_Avoid_: owner, admin

**Engineer** (инженер):
A person at the **Firm** who supervises work on site and prepares **Payment requests**.
_Avoid_: user, estimator

### Work

**Paper job** (ръчна задача):
A task a named person at the **Firm** already does by hand, again and again. The product grows one paper job at a time.
_Avoid_: automation, workflow, feature

**Payment request** (искане за плащане):
One PDF asking for an invoice to be paid: a cover page followed by the original documents behind it.
_Avoid_: iskania, payment order, invoice

**Budget workbook** (бюджетна таблица):
The spreadsheet in which the **Director** tracks what each project was meant to cost, what is certified and what is paid.
_Avoid_: cost model, 5D, BOQ

### Artificial intelligence

**AI reading** (автоматично четене):
A model copying values off a scanned page. Nothing it reads counts until a person confirms it.
_Avoid_: agent, automation

**Coding agent**:
An AI tool that writes this product's code. It is never part of the product, and nobody at the **Firm** meets it.
_Avoid_: agent on its own

### The product

**Core menu** (основни модули):
The short list of screens everybody sees first. Every other screen sits behind "More modules".
_Avoid_: profile, simple mode

**Lab**:
The frozen build plan of December 2026 and its unfinished code. It is a store of parts, not a second product and not a test environment.
_Avoid_: pm-erp-lab, staging, version 2
