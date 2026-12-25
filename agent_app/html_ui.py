"""Shared offline HTML rendering, escaping and CSS primitives.

All styles are embedded in the generated report, so saved HTML remains
standalone and does not load external files or fonts. View-specific rules
deliberately preserve the distinct dashboard and audit layouts.
"""

from __future__ import annotations

from html import escape
from typing import Any


def escape_html(value: Any) -> str:
    """Escape dynamic HTML text and quoted attribute values."""
    return escape(str(value), quote=True)


COMMON_CSS = """
/* Shared report primitives; each view supplies its own palette and spacing. */
* {
    box-sizing: border-box;
}

body {
    margin: 0;
    color: var(--ink);
}

main {
    margin: auto;
}

.brand {
    font-size: 24px;
}

summary {
    cursor: pointer;
}

table {
    width: 100%;
    border-collapse: collapse;
    text-align: left;
}

footer {
    color: var(--muted);
}
"""

DASHBOARD_CSS = COMMON_CSS + """
:root {
    --ink: #18252b;
    --muted: #52656c;
    --page: #f3f5f1;
    --line: #d9dfd9;
    --teal: #127565;
    --blue: #5577ad;
    --red: #b9463a;
}

body {
    background: var(--page);
    font: 15px/1.55 system-ui,sans-serif;
}

main {
    max-width: 1260px;
    padding: 42px 32px 70px;
}

.mast {
    display: flex;
    justify-content: space-between;
    align-items: center;
    border-bottom: 1px solid var(--line);
    padding-bottom: 14px;
}

.brand {
    font-weight: 750;
    letter-spacing: -.04em;
}

.eyebrow,.section-head>span,.mode {
    font: 12px/1.4 ui-monospace,monospace;
    letter-spacing: .08em;
    color: var(--muted);
    text-transform: uppercase;
}

.hero {
    padding: 46px 0 28px;
}

h1 {
    font-size: clamp(34px,6vw,64px);
    line-height: 1.02;
    letter-spacing: -.055em;
    margin: 8px 0 16px;
    max-width: 770px;
}

.hero p {
    max-width: 720px;
    color: var(--muted);
    margin: 0;
}

.kpis {
    display: grid;
    grid-template-columns: repeat(4,1fr);
    gap: 12px;
    margin: 0 0 30px;
}

.kpi,.panel,.lane {
    border: 1px solid var(--line);
    background: white;
    border-radius: 12px;
}

.kpi {
    padding: 22px;
    min-width: 0;
}

.kpi span,.kpi small {
    display: block;
    color: var(--muted);
}

.kpi strong {
    font-size: clamp(21px,3vw,37px);
    letter-spacing: -.045em;
    display: block;
    margin: 8px 0 4px;
}

.kpi small {
    color: var(--teal);
}

.panel {
    margin: 20px 0;
    padding: 24px;
}

.section-head {
    margin-bottom: 20px;
}

h2 {
    font-size: 26px;
    letter-spacing: -.035em;
    margin: 4px 0;
}

h3 {
    font-size: 21px;
    margin: 4px 0;
}

.lanes {
    display: grid;
    grid-template-columns: repeat(2,minmax(0,1fr));
    gap: 14px;
}

.lane {
    padding: 17px;
    min-width: 0;
}

.lane code {
    font-size: 10px;
    overflow-wrap: anywhere;
    color: var(--muted);
}

.scale {
    display: flex;
    justify-content: space-between;
    margin: 16px 0 6px;
    color: var(--muted);
    font: 10px ui-monospace,monospace;
}

.span {
    padding: 6px 0;
    border-bottom: 1px solid #edf0ed;
}

.span summary {
    display: grid;
    grid-template-columns: 1fr auto;
    gap: 4px;
    font-size: 12px;
    align-items: center;
}

.duration {
    color: var(--muted);
    font: 11px ui-monospace,monospace;
}

.track {
    position: relative;
    height: 9px;
    grid-column: 1/-1;
    background: repeating-linear-gradient(to right,#f3f5f3 0,#f3f5f3 calc(25% - 1px),#dfe4df calc(25% - 1px),#dfe4df 25%);
    border-radius: 3px;
    overflow: hidden;
}

.bar {
    height: 100%;
    position: absolute;
    min-width: 1px;
    border-radius: 2px;
}

.root {
    background: #303f48;
}

.model {
    background: var(--blue);
}

.tool {
    background: var(--teal);
}

.failed {
    background: var(--red);
}

.span-detail {
    font-size: 11px;
    color: var(--muted);
    padding: 8px 0;
    overflow-wrap: anywhere;
}

.scroll {
    overflow-x: auto;
}

table {
    min-width: 540px;
}

th,td {
    padding: 12px;
    border-bottom: 1px solid var(--line);
    vertical-align: top;
}

thead th {
    font-size: 11px;
    letter-spacing: .06em;
    text-transform: uppercase;
    color: var(--muted);
}

tbody th {
    font-weight: 550;
}

td {
    font-variant-numeric: tabular-nums;
}

.claim-id {
    font: 11px ui-monospace,monospace;
    display: block;
    color: var(--muted);
}

.badge {
    font-size: 11px;
    padding: 3px 7px;
    border-radius: 5px;
    background: #ebefed;
    white-space: nowrap;
    display: inline-block;
}

.supported {
    background: #e1f0e7;
    color: #126346;
}

.contradicted {
    background: #fbe9e5;
    color: #9f312a;
}

.unsupported {
    background: #fff2d4;
    color: #856014;
}

.unavailable,.unverified {
    color: #506069;
}

.report {
    margin-top: 14px;
    padding: 12px;
    border: 1px solid var(--line);
    border-radius: 8px;
}

pre {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    color: var(--muted);
    font: 12px/1.6 ui-monospace,monospace;
}

footer {
    font-size: 12px;
    border-top: 1px solid var(--line);
    padding-top: 18px;
    margin-top: 30px;
}

@media(max-width:800px) {
    main {
        padding: 22px 16px 45px;
    }
    .kpis {
        grid-template-columns: repeat(2,1fr);
    }
    .lanes {
        grid-template-columns: 1fr;
    }
    .panel {
        padding: 16px;
    }
}

@media(prefers-reduced-motion:no-preference) {
    summary:focus-visible {
        outline: 2px solid var(--teal);
    }
}
"""

AUDIT_CSS = COMMON_CSS + """
:root {
    --bg: #ecf0ec;
    --ink: #142b2b;
    --muted: #4f6464;
    --line: #d6ddda;
    --green: #0e6d5d;
}

body {
    background: var(--bg);
    font: 14px/1.5 system-ui,sans-serif;
}

main {
    max-width: 1100px;
    padding: 36px 24px 72px;
}

nav {
    display: flex;
    justify-content: space-between;
    border-bottom: 1px solid var(--line);
    padding-bottom: 12px;
}

.brand {
    font-weight: bold;
    letter-spacing: -1px;
}

.overline {
    font: 12px ui-monospace,monospace;
    color: var(--muted);
    text-transform: uppercase;
    overflow-wrap: anywhere;
}

h1 {
    font-size: clamp(34px,7vw,68px);
    line-height: 1;
    letter-spacing: -.055em;
    margin: 48px 0 14px;
}

h2 {
    font-size: 28px;
    letter-spacing: -.04em;
    margin: 8px 0 14px;
}

p {
    color: var(--muted);
}

.hero {
    padding-bottom: 18px;
}

.summary,.stats {
    display: grid;
    gap: 10px;
    grid-template-columns: repeat(auto-fit,minmax(128px,1fr));
}

.stat {
    padding: 14px;
    border: 1px solid var(--line);
    background: #fafbf8;
}

.stat b,.stat small {
    display: block;
}

.stat b {
    font-size: 22px;
    overflow-wrap: anywhere;
}

.stat small {
    color: var(--muted);
}

.panel {
    background: #fff;
    padding: 22px;
    margin-top: 18px;
    border: 1px solid var(--line);
    border-radius: 8px;
}

.finding {
    padding: 12px 0;
    border-bottom: 1px solid var(--line);
}

summary {
    display: grid;
    grid-template-columns: 80px 1fr auto;
    align-items: center;
    gap: 12px;
}

.level {
    padding: 4px 8px;
    border-radius: 3px;
    text-transform: uppercase;
    font: 11px ui-monospace,monospace;
    width: max-content;
}

.high {
    background: #f9ddd3;
    color: #8b2918;
}

.medium {
    background: #fae8bd;
    color: #78511d;
}

.info {
    background: #d9e9ef;
    color: #344c60;
}

.count,code {
    color: var(--muted);
    font-size: 11px;
    overflow-wrap: anywhere;
}

.filters {
    display: flex;
    gap: 10px;
    flex-wrap: wrap;
    margin-top: 18px;
}

button {
    border: 1px solid var(--line);
    border-radius: 4px;
    padding: 8px 12px;
    background: white;
    color: var(--ink);
    cursor: pointer;
}

button[aria-pressed=true] {
    background: #143d36;
    color: white;
}

.scroll {
    overflow: auto;
}

table {
    min-width: 550px;
}

td,th {
    border-bottom: 1px solid var(--line);
    padding: 10px;
}

footer {
    margin-top: 25px;
}

@media(max-width:550px) {
    main {
        padding: 20px 14px;
    }
    .panel {
        padding: 14px;
    }
    summary {
        grid-template-columns: 65px 1fr;
    }
    .count {
        display: none;
    }
}
"""


def document_start(title: str, css: str) -> str:
    """Open a standalone HTML document with trusted, embedded stylesheet."""
    return (
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape_html(title)}</title><style>\n{css}</style></head>"
        "<body>"
    )


DOCUMENT_END = "</body></html>"
