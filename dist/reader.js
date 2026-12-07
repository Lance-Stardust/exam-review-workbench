(() => {
  "use strict";

  const reader = document.getElementById("reader");
  const exam = window.SAMPLE_EXAM;
  const list = value => Array.isArray(value) ? value : [];

  function element(tag, className, value) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (value != null) node.textContent = String(value);
    return node;
  }

  function button(label, className, onClick) {
    const node = element("button", className, label);
    node.type = "button";
    node.addEventListener("click", onClick);
    return node;
  }

  // Offsets are UTF-16 string positions. Splitting at every boundary lets a
  // highlighted quotation overlap underlining or italics without losing either.
  function formatted(node, text, formatting, quote = "") {
    const matchesSource = formatting && formatting.source_text === text;
    const runs = matchesSource ? list(formatting.runs).filter(run =>
      run && Number.isInteger(run.start) && Number.isInteger(run.end)
      && run.start >= 0 && run.end <= text.length && run.start < run.end
    ) : [];
    const start = quote ? text.indexOf(quote) : -1;
    const end = start + quote.length;
    const boundaries = new Set([0, text.length]);
    for (const run of runs) {
      boundaries.add(run.start);
      boundaries.add(run.end);
    }
    if (start >= 0) {
      boundaries.add(start);
      boundaries.add(end);
    }
    node.replaceChildren();
    const offsets = [...boundaries].sort((a, b) => a - b);
    for (let i = 1; i < offsets.length; i++) {
      const lo = offsets[i - 1], hi = offsets[i];
      const styles = runs.filter(run => run.start <= lo && run.end >= hi);
      let fragment = document.createTextNode(text.slice(lo, hi));
      for (const [flag, tag] of [["bold", "strong"], ["italic", "em"], ["underline", "u"]]) {
        if (!styles.some(run => run[flag] === true)) continue;
        const wrapper = document.createElement(tag);
        wrapper.append(fragment);
        fragment = wrapper;
      }
      if (start >= 0 && lo >= start && hi <= end) {
        const marker = document.createElement("mark");
        marker.append(fragment);
        fragment = marker;
      }
      node.append(fragment);
    }
  }

  function translation(text) {
    const details = element("details", "translation");
    details.append(element("summary", "", "译文"), element("p", "", text));
    return details;
  }

  function renderSection(section, host) {
    const paragraphs = new Map();
    let highlighted;
    let backButton;
    host.replaceChildren();
    if (section.title) host.append(element("h2", "section-name", section.title));
    const spread = element("div", "spread");
    const passage = element("section", "pane");
    const questions = element("section", "pane");
    passage.append(element("h2", "pane-head", "原文"));
    questions.append(element("h2", "pane-head", "题目与解析"));
    spread.append(passage, questions);
    host.append(spread);
    for (const p of list(section.paragraphs)) {
      const block = element("div", "passage reading");
      block.tabIndex = -1;
      const output = element(p.role === "heading" ? "h3" : "p", "source-text");
      const text = String(p.text ?? "");
      formatted(output, text, p.formatting);
      if (p.formatting?.source_text === text && ["left", "center", "right", "justify"].includes(p.formatting.align)) {
        output.style.textAlign = p.formatting.align;
      }
      block.append(output);
      if (p.translation) block.append(translation(p.translation));
      if (p.formatting && p.formatting.source_text !== text) {
        block.append(element("p", "question-note", "本段文字有改动，原有格式待核。"));
      }
      for (const note of list(exam.source_notes)) {
        if (note.section_id === section.id && note.paragraph_id === p.id && note.note) {
          block.append(element("p", "question-note", note.note));
        }
      }
      passage.append(block);
      paragraphs.set(String(p.id), {block, output, text, formatting: p.formatting});
    }

    function locate(target, quote, trigger) {
      if (highlighted) formatted(highlighted.output, highlighted.text, highlighted.formatting);
      if (backButton) backButton.remove();
      formatted(target.output, target.text, target.formatting, quote);
      highlighted = target;
      backButton = button("返回题目", "return", () => trigger.focus());
      target.block.append(backButton);
      target.block.focus({preventScroll: true});
      target.block.scrollIntoView({block: "center"});
    }

    for (const q of list(section.questions)) {
      const card = element("article", "question");
      const number = q.source_number ?? q.id;
      card.append(element("div", "number", "第 " + number + " 题"));
      const stem = element("h3");
      formatted(stem, String(q.stem ?? ""), q.stem_formatting);
      card.append(stem);
      if (q.source_warning) card.append(element("p", "question-note", q.source_warning));

      const options = Object.keys(q.options || {}).length ? q.options : section.shared_options || {};
      if (Object.keys(options).length) {
        const rows = element("ul", "options");
        for (const [key, value] of Object.entries(options)) {
          const row = element("li");
          row.append(element("span", "letter", key), element("span", "option-text", value));
          rows.append(row);
        }
        card.append(rows);
      }
      const response = element("details", "response");
      response.append(element("summary", "", "查看解析与依据"));
      const confirmed = ["verified", "official", "teacher", "sample"].includes(q.answer_status);
      const answer = Array.isArray(q.answer) ? q.answer.join(" / ") : String(q.answer ?? "");
      if (!answer || !confirmed) {
        response.append(element("strong", "answer pending", answer ? "建议答案 " + answer + "（待核）" : "答案待核"));
      } else {
        const caption = {sample: "参考范文", teacher: "拟定答案", verified: "已核答案", official: "随附答案"};
        response.append(element("strong", "answer", caption[q.answer_status] + " " + answer));
      }
      if (q.analysis) response.append(element("p", "", q.analysis));
      if (q.answer_source) response.append(element("p", "translation", "答案来源　" + q.answer_source));
      for (const ev of list(q.evidence)) {
        const box = element("div", "evidence");
        const quote = String(ev.quote ?? "");
        if (quote) box.append(element("q", "", quote));
        const target = paragraphs.get(String(ev.paragraph_id));
        if (target && (!quote || target.text.includes(quote))) {
          const trigger = button(quote ? "定位原句" : "定位段落", "locate", () => locate(target, quote, trigger));
          box.append(trigger);
        } else {
          box.append(element("span", "pending", "引用与当前原文不符，待核。"));
        }
        response.append(box);
      }
      card.append(response);
      questions.append(card);
    }
  }

  const sections = list(exam?.sections);
  if (!sections.length) {
    reader.replaceChildren(element("h1", "", "未读取到试题"), element("p", "", "请通过生成的 HTML 或带有示例数据的目录打开页面。"));
    return;
  }
  const title = exam.title || "试题与原文核对";
  document.title = title;
  const identity = element("div", "identity");
  const symbol = element("span", "book-symbol");
  symbol.setAttribute("aria-hidden", "true");
  identity.append(symbol, "试题与原文核对");
  reader.replaceChildren(identity, element("h1", "", title));
  if (exam.subtitle) reader.append(element("p", "subtitle", exam.subtitle));
  if (exam.review_notice) reader.append(element("p", "source-notice", exam.review_notice));
  const host = element("div");
  if (sections.length > 1) {
    const picker = element("label", "section-select", "选择篇目");
    const select = element("select");
    sections.forEach((section, i) => {
      const opt = element("option", "", section.title || section.id);
      opt.value = String(i);
      select.append(opt);
    });
    select.addEventListener("change", () => renderSection(sections[Number(select.value)], host));
    picker.append(select);
    reader.append(picker);
  }
  reader.append(host);
  renderSection(sections[0], host);
})();
