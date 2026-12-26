'use strict';

// All comparisons stay in this tab. No file names, glossary or old translations go to a model.
const Review = (() => {
  const syntax = typeof module === 'undefined' ? GameSyntax : require('./game-text.js');
  const resource = syntax.resource;
  const kana = /[ぁ-ゖァ-ヺｦ-ﾟ]/;
  const breaks = /\r\n|\n|\r/;
  const labels = {
    control:'控制符变化', lines:'换行变化', path:'资源路径变化', invalid:'异常输出',
    kana:'残留假名', term:'术语未命中'
  };
  const hard = new Set(['control','lines','path','invalid']);
  const ready = (s,t) => Boolean(t?.trim() && s !== t);
  const needs = (s,parsed=syntax.scan(s)) => {
    if (!syntax.japanese.test(s)) return false;
    const plain=parsed.plain.split(breaks);
    return s.split(breaks).some((line,i) => !resource.test(line.trim()) &&
      (syntax.japanese.test(plain[i]) || parsed.broken));
  };
  const unsafe = flags => flags.some(f => hard.has(f));

  function structure(source,target,left=syntax.scan(source),right=syntax.scan(target,left)) {
    const issues = new Set();
    if (left.broken || right.broken || /<\/?think>|\0/i.test(target)) issues.add('invalid');
    const a = source.split(breaks), b = target.split(breaks);
    const same = (l,r) => l.length === r.length && l.every((v,i) => v === r[i]);
    if (!same(source.match(/\r\n|\r|\n/g) || [],target.match(/\r\n|\r|\n/g) || []) ||
        a.some((s,i) => !s.trim() !== !b[i]?.trim())) issues.add('lines');
    for (let i=0; i<Math.max(a.length,b.length); i++) {
      const s = a[i] || '', t = b[i] || '';
      if ((resource.test(s.trim()) || resource.test(t.trim())) && s !== t) issues.add('path');
    }
    const controls = info => info.controls.map(c=>/^[\r\n]/.test(c)?'\n':c);
    if ((left.controls.some(c=>!/^[\r\n]/.test(c)) || right.controls.some(c=>!/^[\r\n]/.test(c))) &&
        !same(controls(left), controls(right))) issues.add('control');
    return [...issues];
  }

  function checker(dict) {
    const lookup = syntax.dictionary(dict);
    return (source,target,confirmed=false) => {
      const left = syntax.scan(source);
      const translate = needs(source,left);
      // Keeping a line verbatim suppresses translation, not warnings about malformed code or names.
      const identical = confirmed && source === target && translate;
      const complete = identical || ready(source,target);
      const state = !translate ? 'skip' : complete ? 'ready' : 'todo';
      if (!complete) return {state, flags:left.broken && translate ? ['invalid'] : []};
      const right = identical ? left : syntax.scan(target,left);
      const flags = structure(source,target,left,right);
      if (state !== 'skip' && kana.test(right.plain.split(breaks).filter(s => !resource.test(s.trim())).join('')))
        flags.push('kana');
      const term=state==='skip' ? null : syntax.missed(left,right,lookup);
      const item = {state,flags,term};
      if (identical) item.identical = true;
      if (term) {
        flags.push('term');
        if (right.parts.some(part=>part.includes(term[1]))) item.termOrder = true;
      }
      return item;
    };
  }

  // Browsers normalize line endings in textareas. Restore each original separator individually.
  function restoreLines(source, value) {
    const lines = source.match(/\r\n|\n|\r/g) || [];
    let i = 0;
    return value.replace(/\r\n|\n|\r/g, () => lines[i++] ?? lines[0] ?? '\n');
  }

  function memory(current, previous, identical=new Set()) {
    const entries = [];
    let existing = 0, conflict = 0, missing = 0, blocked = 0, skipped = 0;
    for (const [s,t] of Object.entries(current)) {
      if (!needs(s)) { skipped++; continue; }
      const old = Object.hasOwn(previous,s) ? previous[s] : null;
      if (ready(s,t) || (s === t && identical.has(s))) {
        existing++;
        if (ready(s,old) && old !== t) conflict++;
      } else if (!ready(s,old)) missing++;
      else {
        const after = restoreLines(s,old);
        if (unsafe(structure(s,after))) blocked++;
        else entries.push({source:s, before:t, after});
      }
    }
    return {entries,existing,conflict,missing,blocked,skipped};
  }
  // A manual edit made after reuse must win, including when the user undoes the import.
  function apply(data,entries,undo=false) {
    const from = undo ? 'after' : 'before', to = undo ? 'before' : 'after';
    let count = 0;
    for (const item of entries) {
      if (!Object.hasOwn(data,item.source) || data[item.source] !== item[from]) continue;
      data[item.source] = item[to];
      count++;
    }
    return count;
  }
  // Array entries cannot collide with metadata, even when a game's text is "format" or "rows".
  // Keep this document separate from the plain map loaded by MTool. No model settings are saved.
  const format = 'RPGMaker-Workbench/1';
  function progress(data, identical) {
    return {format, rows:Object.keys(data).map(s => [s,data[s],s === data[s] && identical.has(s)])};
  }
  function openProgress(doc) {
    if (doc.format !== format || !Array.isArray(doc.rows)) return null;
    const data = Object.create(null), identical = new Set();
    if (!doc.rows.length) throw Error('进度文件中没有条目。');
    for (const row of doc.rows) {
      if (!Array.isArray(row) || row.length !== 3 || typeof row[0] !== 'string' ||
          (typeof row[1] !== 'string' && row[1] !== null) || typeof row[2] !== 'boolean' ||
          (row[2] && row[0] !== row[1]) || Object.hasOwn(data,row[0]))
        throw Error('进度文件含无效或重复的条目，已停止导入。');
      data[row[0]] = row[1];
      if (row[2]) identical.add(row[0]);
    }
    return {data,identical};
  }
  return {labels,checker,structure,unsafe,ready,needs,restoreLines,memory,apply,progress,openProgress};
})();
if (typeof module !== 'undefined') module.exports = Review;
