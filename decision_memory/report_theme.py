"""Shared offline stylesheet for answer pages."""

STYLES = """
:root {
  color-scheme: light;
  --paper: #f5f2eb;
  --card: #fffdf8;
  --tint: #eeebe1;
  --ink: #252921;
  --muted: #5e6258;
  --line: #dcd7c9;
  --accent: #904631;
  --green: #315749;
  --serif: 'Songti SC', 'Noto Serif CJK SC', 'STSong', 'SimSun', Georgia, serif;
  --mono: ui-monospace, 'SF Mono', Consolas, monospace;
  font-family: system-ui, 'PingFang SC', 'Microsoft YaHei', sans-serif;
}
* { box-sizing: border-box; }
html { scroll-padding-top: 24px; }
body { margin: 0; color: var(--ink); background: var(--paper); font-size: 15px; line-height: 1.6; }
h1, h2, h3, p, dl, dd { margin: 0; }
h1, h2 { font-family: var(--serif); line-height: 1.25; }
h1 { font-size: clamp(2.25rem, 5vw, 4.15rem); overflow-wrap: anywhere; }
h2 { font-size: clamp(1.65rem, 3.5vw, 2.35rem); }
h3 { font-size: 1.075rem; line-height: 1.45; }
a { color: var(--green); text-underline-offset: .21em; }
a:focus-visible, summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 4px; }
summary { cursor: pointer; }
code, .sample-id, .source-id { font-family: var(--mono); overflow-wrap: anywhere; }

.masthead { border-bottom: 1px solid var(--line); }
.masthead-inner, .shell { width: min(1120px, calc(100% - 64px)); margin-inline: auto; }
.masthead-inner {
  min-height: 65px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px 32px;
  padding-block: 12px;
}
.brand { font-family: Georgia, var(--serif); font-size: 1.25rem; font-weight: 700; letter-spacing: -.035em; }
.masthead nav { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 24px; }
.masthead a { color: var(--ink); text-decoration: none; }
.masthead nav a { padding-block: 4px; font-size: .9rem; }
.masthead nav a:hover, .directory a:hover { color: var(--accent); text-decoration: underline; }
.shell { padding-bottom: 64px; }

.hero { padding-block: clamp(34px, 6vw, 72px) 30px; }
.hero-head { display: flex; justify-content: space-between; align-items: baseline; gap: 12px 28px; flex-wrap: wrap; }
.sample-id, .row-meta { color: var(--muted); }
.sample-id { font-size: .79rem; }
.status {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  width: max-content;
  max-width: 100%;
  padding: 4px 10px;
  border: 1px solid transparent;
  border-radius: 999px;
  background: var(--tint);
  color: var(--muted);
  font-size: .82rem;
  line-height: 1.4;
}
.status::before { content: ''; width: 6px; height: 6px; background: currentColor; border-radius: 50%; }
.status-good { background: #e8efe7; color: #2f5547; border-color: #d7e3d8; }
.status-wait { background: #f2e8d5; color: #744c23; border-color: #ebdcc2; }
.status-error { background: #f4e5df; color: #813e2d; border-color: #ecd3c9; }

.stats {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.stats > div {
  min-width: 0;
  padding: 15px 19px 16px;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 12px;
}
.stats dt { color: var(--muted); font-size: .85rem; }
.stats dd { margin-top: 4px; font-size: clamp(1.28rem, 2.9vw, 2rem); font-weight: 670; line-height: 1.4; }
.stats dd, .row-meta { font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.section { margin-top: clamp(32px, 5.5vw, 64px); }
.section-heading { display: flex; flex-wrap: wrap; gap: 6px 20px; align-items: baseline; margin-bottom: 14px; }

.stage-list, .entry-list, .directory ul { list-style: none; padding: 0; margin: 0; }
.stage-list { display: grid; gap: 10px; }
.stage-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto;
  align-items: center;
  gap: 8px 24px;
  padding: 17px 21px;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 12px;
}
.stage-label { color: var(--accent); font-size: .79rem; font-weight: 650; }
.stage-row h3 { margin: 2px 0; overflow-wrap: anywhere; }
.stage-row .sample-id { display: block; }
.row-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 5px 13px; font-size: .875rem; }
.stage-link { justify-self: end; font-weight: 630; white-space: nowrap; }
.stage-link:hover { color: var(--accent); }
.row-error {
  grid-column: 1 / -1;
  padding: 10px 12px;
  background: #f4e5df;
  border-radius: 8px;
  color: #773a2c;
  font-size: .875rem;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.answer-hero { padding-bottom: 22px; }
.answer-hero h1 { font-size: clamp(2rem, 4.5vw, 3.5rem); margin-top: 5px; }
.answer-meta { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 16px; margin-top: 12px; }
.answer-meta .sample-id { margin-left: auto; }
.answer-layout { display: grid; grid-template-columns: 202px minmax(0, 1fr); gap: 28px; align-items: start; }
.directory {
  position: sticky;
  top: 20px;
  max-height: calc(100vh - 40px);
  overflow: auto;
  padding: 14px;
  background: var(--tint);
  border: 1px solid var(--line);
  border-radius: 12px;
}
.directory > summary { padding: 2px 4px 7px; font-weight: 660; }
.directory li + li { margin-top: 4px; }
.directory a {
  display: flex;
  align-items: baseline;
  gap: 6px;
  padding: 4px;
  color: var(--ink);
  text-decoration: none;
  font-size: .84rem;
  border-radius: 5px;
}
.directory a code { flex: none; max-width: 50%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.directory a span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.entry-list { display: grid; gap: 14px; }
.entry {
  padding: clamp(17px, 3.2vw, 30px);
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 13px;
}
.entry:target, .quote blockquote:target { outline: 2px solid var(--accent); outline-offset: 3px; }
.entry .item-id { color: var(--green); font-size: .82rem; font-weight: 700; }
.entry h2 { margin: 4px 0 10px; font-family: inherit; font-size: clamp(1.13rem, 2vw, 1.5rem); line-height: 1.5; }
.field-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px 22px;
  border-top: 1px solid var(--line);
  margin-top: 15px;
  padding-top: 14px;
}
.field-grid h3 { color: var(--muted); font-size: .83rem; margin-bottom: 4px; }
.field-grid > :only-child { grid-column: 1 / -1; }
.entry h2, .field-grid p { white-space: pre-wrap; overflow-wrap: anywhere; }
.unstated { color: var(--muted); }
.citations { margin-top: 8px; display: flex; flex-wrap: wrap; gap: 5px; align-items: start; }
.citation { max-width: 100%; min-width: 0; background: #edf0e9; border: 1px solid #dce3d7; border-radius: 8px; }
.citation > summary { color: var(--green); padding: 3px 7px; font-size: .79rem; }
.citation > summary:hover { color: var(--accent); }
.citation[open] { width: 100%; background: var(--card); }
.quote { padding: 0 10px 9px; }
.quote-location { margin-top: 4px; color: var(--muted); font-size: .78rem; overflow-wrap: anywhere; }
.quote blockquote {
  margin: 6px 0 8px;
  padding: 8px 10px;
  border-left: 2px solid #b5a796;
  background: var(--tint);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font: inherit;
}

@media (max-width: 740px) {
  .masthead-inner, .shell { width: calc(100% - 36px); }
  .stage-row { grid-template-columns: minmax(0, 1fr); gap: 8px; padding: 14px 16px; }
  .stage-link { justify-self: start; }
  .answer-layout { grid-template-columns: minmax(0, 1fr); gap: 14px; }
  .directory { position: static; max-height: 180px; }
  .directory ul { columns: 2; }
  .directory li { break-inside: avoid; }
  .answer-meta .sample-id { margin-left: 0; }
}
@media (max-width: 460px) {
  .masthead-inner { align-items: flex-start; gap: 7px 12px; flex-direction: column; }
  .masthead nav { gap: 4px 16px; }
  .stats > div { padding-inline: 12px; }
  .field-grid { grid-template-columns: minmax(0, 1fr); }
}
@media print {
  :root { --paper: #fff; --card: #fff; }
  .masthead nav, .directory { display: none; }
  .masthead-inner, .shell { width: 100%; }
  .hero { padding-top: 18px; }
  .answer-layout { display: block; }
  .stage-row, .entry { break-inside: avoid; }
  .citations { display: block; }
  .citation { margin-bottom: 5px; }
  .citation::details-content { content-visibility: visible; }
  .section { margin-top: 20px; }
  a { color: inherit; }
}
"""
