/**
 * Zero-dependency Markdown -> warm-paper HTML renderer for `labs/ROADMAP.md`
 * and `labs/CHANGELOG.md`, sharing the exact Anthropic editorial paper theme,
 * sticky left TOC, and top navigation bar with `labs/DASHBOARD.html`.
 */

import {
  ENHANCE_UI_JS,
  PAPER_THEME_CSS,
  type ActiveNavTab,
  escapeHtml,
  renderFooterHtml,
  renderTopbarHtml,
  slugifyHeading,
} from "./theme.ts";

interface TocHeading {
  readonly level: 2 | 3;
  readonly id: string;
  readonly text: string;
}

function rewriteSiblingHtmlHref(rawHref: string): { readonly href: string; readonly labelOverride?: string } | null {
  const trimmed = rawHref.trim();
  if (/^roadmap\.(md|html)(#.*)?$/i.test(trimmed)) {
    return { href: trimmed.replace(/\.md/i, ".html"), labelOverride: "路线图" };
  }
  if (/^changelog\.(md|html)(#.*)?$/i.test(trimmed)) {
    return { href: trimmed.replace(/\.md/i, ".html"), labelOverride: "变更记录" };
  }
  if (/^dashboard\.(md|html)(#.*)?$/i.test(trimmed)) {
    return { href: trimmed.replace(/\.md/i, ".html"), labelOverride: "基准报告" };
  }
  return null;
}

function renderStatusCodeSpan(codeBody: string): string | null {
  if (codeBody === "[x]" || codeBody === "[X]") {
    return '<span class="status-pill status-done" title="已完成">✓</span>';
  }
  if (codeBody === "[~]") {
    return '<span class="status-pill status-wip" title="进行中">~</span>';
  }
  if (codeBody === "[ ]") {
    return '<span class="status-pill status-todo" title="待启动">·</span>';
  }
  if (codeBody === "[H]") {
    return '<span class="status-pill status-handoff" title="跨机交接">H</span>';
  }
  return null;
}

function renderInline(raw: string): string {
  // 1. Protect inline code spans first with unique tokens so links/bold wrapping `code`
  //    (e.g. **[`counting`](counting/)**) parse cleanly without breaking on backticks.
  const codeHtmls: string[] = [];
  const withTokens = raw.replace(/`([^`]+)`/g, (_m, body: string) => {
    const idx = codeHtmls.length;
    const statusBadge = renderStatusCodeSpan(body);
    codeHtmls.push(statusBadge ?? `<code>${escapeHtml(body)}</code>`);
    return `\u0001CODE${idx}\u0001`;
  });

  // 2. Escape plain text.
  let out = escapeHtml(withTokens);

  // 3. Render simple math superscripts such as $N^*$ cleanly.
  out = out.replace(/\$([A-Za-z0-9]+)\^\*\$/g, "<em>$1</em><sup>*</sup>");

  // 4. Render Markdown links [label](href), rewriting sibling pages to HTML and
  //    avoiding raw local .md / directory links in the browser.
  out = out.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_m, label: string, href: string) => {
    const sibling = rewriteSiblingHtmlHref(href);
    if (sibling !== null) {
      const displayLabel = /\.(md|html)$/i.test(label.trim()) && sibling.labelOverride
        ? sibling.labelOverride
        : label;
      return `<a href="${escapeHtml(sibling.href)}">${displayLabel}</a>`;
    }
    const trimmedHref = href.trim();
    if (/^https?:\/\//i.test(trimmedHref)) {
      return `<a href="${escapeHtml(trimmedHref)}" target="_blank" rel="noopener noreferrer">${label}</a>`;
    }
    if (trimmedHref.startsWith("#")) {
      return `<a href="${escapeHtml(trimmedHref)}">${label}</a>`;
    }
    // Non-HTML local repo path (e.g. counting/, counting/RESULTS.md, tools/modules.toml):
    // never open raw Markdown or a directory index in the browser.
    if (/^\u0001CODE\d+\u0001$/.test(label.trim())) {
      return label;
    }
    return `<span class="doc-ref">${label}</span>`;
  });

  // 5. Bold and italic emphasis.
  out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  out = out.replace(/(?<!\*)\*([^*]+)\*(?!\*)/g, "<em>$1</em>");

  // 6. Restore protected inline code spans.
  return out.replace(/\u0001CODE(\d+)\u0001/g, (_m, idxStr: string) => codeHtmls[Number(idxStr)] ?? "");
}

function isTableSeparator(line: string): boolean {
  return /^\|(?:\s*:?-{1,}:?\s*\|)+\s*$/.test(line.trim());
}

function splitTableRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  return trimmed.split("|").map((c) => c.trim());
}

function renderListItemInner(content: string, subItemsHtml: string): string {
  const taskMatch = content.match(/^\[(x|~| )\]\s+(.+)$/i);
  if (taskMatch) {
    const mark = taskMatch[1]!.toLowerCase();
    const badge =
      mark === "x"
        ? '<span class="task-mark task-done" aria-label="已完成">✓</span>'
        : mark === "~"
          ? '<span class="task-mark task-wip" aria-label="进行中">~</span>'
          : '<span class="task-mark task-todo" aria-label="待启动">·</span>';
    return `<li class="task-item">${badge}<div class="task-body">${renderInline(taskMatch[2]!)}${subItemsHtml}</div></li>`;
  }
  return `<li>${renderInline(content)}${subItemsHtml}</li>`;
}

function consumeNestedBullets(lines: readonly string[], startIdx: number): { html: string; nextIdx: number } {
  const subItems: string[] = [];
  let i = startIdx;
  while (i < lines.length && /^\s{2,}-\s+/.test(lines[i] ?? "")) {
    const content = (lines[i] ?? "").replace(/^\s+-\s+/, "");
    subItems.push(renderListItemInner(content, ""));
    i += 1;
  }
  if (subItems.length === 0) return { html: "", nextIdx: startIdx };
  return { html: `<ul class="sub-list">${subItems.join("")}</ul>`, nextIdx: i };
}

export function renderMarkdownDocumentHtml(
  markdown: string,
  options: {
    readonly title: string;
    readonly activeTab: ActiveNavTab;
    readonly chip?: string;
    readonly footerNote?: string;
  },
): string {
  const lines = markdown.replace(/\r\n/g, "\n").split("\n");
  const toc: TocHeading[] = [];
  const usedIds = new Map<string, number>();
  const allocId = (text: string): string => {
    const base = slugifyHeading(text);
    const count = usedIds.get(base) ?? 0;
    usedIds.set(base, count + 1);
    return count === 0 ? base : `${base}-${count + 1}`;
  };

  const parts: string[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i] ?? "";
    const trimmed = line.trim();

    if (trimmed.length === 0) {
      i += 1;
      continue;
    }

    // Horizontal rule
    if (/^-{3,}$/.test(trimmed)) {
      parts.push("<hr />");
      i += 1;
      continue;
    }

    // Fenced code block
    if (trimmed.startsWith("```")) {
      const lang = trimmed.slice(3).trim();
      i += 1;
      const codeLines: string[] = [];
      while (i < lines.length && !(lines[i] ?? "").trim().startsWith("```")) {
        codeLines.push(lines[i] ?? "");
        i += 1;
      }
      i += 1; // closing fence
      const cls = lang ? ` class="lang-${escapeHtml(lang)}"` : "";
      parts.push(`<pre><code${cls}>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
      continue;
    }

    // Heading
    const headingMatch = line.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      const level = headingMatch[1]!.length;
      const rawText = headingMatch[2]!.trim();
      const plainText = rawText.replace(/\[([^\]]+)\]\([^)]+\)/g, "$1").replace(/[`*]/g, "");
      const id = allocId(plainText);
      if (level === 2 || level === 3) {
        toc.push({ level, id, text: plainText });
      }
      parts.push(`<h${level} id="${escapeHtml(id)}">${renderInline(rawText)}</h${level}>`);
      i += 1;
      continue;
    }

    // Blockquote
    if (trimmed.startsWith(">")) {
      const quoteLines: string[] = [];
      while (i < lines.length && (lines[i] ?? "").trim().startsWith(">")) {
        quoteLines.push((lines[i] ?? "").trim().replace(/^>\s?/, ""));
        i += 1;
      }
      parts.push(`<blockquote><p>${renderInline(quoteLines.join(" "))}</p></blockquote>`);
      continue;
    }

    // Pipe table
    if (trimmed.startsWith("|") && i + 1 < lines.length && isTableSeparator(lines[i + 1] ?? "")) {
      const headers = splitTableRow(line);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && (lines[i] ?? "").trim().startsWith("|")) {
        rows.push(splitTableRow(lines[i] ?? ""));
        i += 1;
      }
      const headHtml = headers.map((h) => `<th>${renderInline(h)}</th>`).join("");
      const bodyHtml = rows
        .map(
          (r) =>
            `<tr>${headers
              .map((_h, idx) => `<td>${renderInline(r[idx] ?? "")}</td>`)
              .join("")}</tr>`,
        )
        .join("");
      parts.push(
        `<div class="table-wrap"><table><thead><tr>${headHtml}</tr></thead><tbody>${bodyHtml}</tbody></table></div>`,
      );
      continue;
    }

    // Unordered / task list (with nested sub-bullets)
    if (/^-\s+/.test(line) || /^\s+-\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*-\s+/.test(lines[i] ?? "")) {
        const content = (lines[i] ?? "").replace(/^\s*-\s+/, "");
        const nested = consumeNestedBullets(lines, i + 1);
        items.push(renderListItemInner(content, nested.html));
        i = nested.nextIdx;
      }
      parts.push(`<ul>${items.join("")}</ul>`);
      continue;
    }

    // Ordered list (preserving numbering across indented sub-bullets)
    if (/^\s*\d+\.\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i] ?? "")) {
        const content = (lines[i] ?? "").replace(/^\s*\d+\.\s+/, "");
        const nested = consumeNestedBullets(lines, i + 1);
        items.push(`<li>${renderInline(content)}${nested.html}</li>`);
        i = nested.nextIdx;
      }
      parts.push(`<ol>${items.join("")}</ol>`);
      continue;
    }

    // Paragraph
    const paraLines: string[] = [];
    while (
      i < lines.length &&
      (lines[i] ?? "").trim().length > 0 &&
      !(lines[i] ?? "").trim().startsWith("#") &&
      !(lines[i] ?? "").trim().startsWith(">") &&
      !(lines[i] ?? "").trim().startsWith("|") &&
      !(lines[i] ?? "").trim().startsWith("```") &&
      !/^-{3,}$/.test((lines[i] ?? "").trim()) &&
      !/^\s*(?:-|\d+\.)\s+/.test(lines[i] ?? "")
    ) {
      paraLines.push((lines[i] ?? "").trim());
      i += 1;
    }
    if (paraLines.length > 0) {
      parts.push(`<p>${renderInline(paraLines.join(" "))}</p>`);
    } else {
      parts.push(`<p>${renderInline(trimmed)}</p>`);
      i += 1;
    }
  }

  // Build hierarchical 2-level left TOC from h2 / h3 headings
  const tocItems: string[] = [];
  let idx = 0;
  while (idx < toc.length) {
    const item = toc[idx]!;
    if (item.level === 2) {
      const children: TocHeading[] = [];
      idx += 1;
      while (idx < toc.length && toc[idx]!.level === 3) {
        children.push(toc[idx]!);
        idx += 1;
      }
      const subHtml =
        children.length > 0
          ? `<ul class="toc-sublist">${children
              .map(
                (c) =>
                  `<li><a class="toc-link toc-doc-sub" href="#${escapeHtml(c.id)}">${escapeHtml(c.text)}</a></li>`,
              )
              .join("")}</ul>`
          : "";
      tocItems.push(
        `<li class="toc-group"><a class="toc-link toc-domain-link" href="#${escapeHtml(item.id)}">${escapeHtml(item.text)}</a>${subHtml}</li>`,
      );
    } else {
      tocItems.push(
        `<li><a class="toc-link" href="#${escapeHtml(item.id)}">${escapeHtml(item.text)}</a></li>`,
      );
      idx += 1;
    }
  }

  const tocFooterLinks = [
    '<a href="#top">↑ 顶部</a>',
    options.activeTab !== "dashboard" ? '<a href="DASHBOARD.html">基准报告</a>' : "",
    options.activeTab !== "roadmap" ? '<a href="ROADMAP.html">路线图</a>' : "",
    options.activeTab !== "changelog" ? '<a href="CHANGELOG.html">变更记录</a>' : "",
  ].filter(Boolean);

  const tocSidebarHtml = `<aside class="toc-sidebar" aria-label="目录">
  <details class="toc-drawer" open>
    <summary>目录</summary>
    <nav aria-label="章节导航">
      <ul class="toc-list">${tocItems.join("")}</ul>
    </nav>
    <div class="toc-footer">
      ${tocFooterLinks.join("\n      ")}
    </div>
  </details>
</aside>`;

  const topbar = renderTopbarHtml(options.activeTab, options.chip);
  const footer = renderFooterHtml(
    options.footerNote ?? "由 <code>python3 tools/lab.py dashboard</code> 离线渲染",
  );

  return `<!doctype html>
<html lang="zh-CN" data-theme="light">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>${escapeHtml(options.title)}</title>
<style>${PAPER_THEME_CSS}</style>
</head>
<body id="top">
${topbar}
<div class="page-layout">
${tocSidebarHtml}
<main class="page-content">
  <article class="doc-article">
    ${parts.join("\n    ")}
  </article>
  ${footer}
</main>
</div>
<script>
${ENHANCE_UI_JS}
</script>
</body>
</html>
`;
}
