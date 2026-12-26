'use strict';

// All comparisons stay in this tab. No file names, glossary or old translations go to a model.
const Review = (() => {
  // Keep these in sync with Mtool/game_text.py. Paths are checked per line, even inside dialogue.
  const resource = /(?:^|[/\\])(?:audio|img|movies|fonts|pictures|bgm|bgs|se|me)[/\\]|\.(?:[a-z0-9]{3}|jpeg|webp|webm|rpgmvp|rpgmvo|rpgmvm|ogg_|png_|m4a_)$/i;
  const japanese = /[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff66-\uff9f]/;
  const kana = /[ぁ-ゖァ-ヺｦ-ﾟ]/;
  const controls = /控制符【\d+】|\\(?:[a-z0-9]+(?:\[[^\]\r\n]*\]|<[^>\r\n]*>)|[a-z]+|[{}\\$.|<>^!])|\$(?:\{dat\[\d+\]\}|dat\[\d+\])|%(?:\d+\$)?[-+0]?\d*(?:\.\d+)?[sdifux]|%\d+|\{\d+(?:[,:][^{}\r\n]*)?\}|<\/?(?:color|size|b|i|u|ruby|br)(?=[\s=>/])[^<>\r\n]*>/gi;
  const breaks = /\r\n|\n|\r/;
  const labels = {
    control:'控制符变化', lines:'换行变化', path:'资源路径变化', invalid:'异常输出',
    kana:'残留假名', term:'术语未命中'
  };
  const hard = new Set(['control','lines','path','invalid']);
  const ready = (s,t) => Boolean(t?.trim() && s !== t);
  const needs = s => s.split(breaks).some(l => japanese.test(l) && !resource.test(l.trim()));
  const unsafe = flags => flags.some(f => hard.has(f));

  function structure(source, target) {
    const issues = new Set();
    if (/<\/?think>|\0/i.test(target)) issues.add('invalid');
    const a = source.split(breaks), b = target.split(breaks);
    const same = (l,r) => l.length === r.length && l.every((v,i) => v === r[i]);
    if (!same(source.match(/\r\n|\r|\n/g) || [],target.match(/\r\n|\r|\n/g) || []) ||
        a.some((s,i) => !s.trim() !== !b[i]?.trim())) issues.add('lines');
    for (let i=0; i<Math.max(a.length,b.length); i++) {
      const s = a[i] || '', t = b[i] || '';
      if ((resource.test(s.trim()) || resource.test(t.trim())) && s !== t) issues.add('path');
      if (!same(s.match(controls) || [], t.match(controls) || [])) issues.add('control');
    }
    return [...issues];
  }

  // Compare only source-side glossary matches, using a prefix index for large dictionaries.
  function checker(dict) {
    const terms = new Map();
    for (const [source,value] of Object.entries(dict)) {
      const first = source[0];
      if (!terms.has(first)) terms.set(first,[]);
      terms.get(first).push([source,Array.isArray(value) ? value[0] : value]);
    }
    return (source,target,confirmed=false) => {
      if (confirmed && source === target && needs(source)) {
        const flags = kana.test(source.replace(controls,'')) ? ['kana'] : [];
        return {state:'ready',identical:true,flags};
      }
      const state = !needs(source) ? 'skip' : ready(source,target) ? 'ready' : 'todo';
      if (!ready(source,target)) return {state, flags:[]};
      const flags = structure(source,target);
      if (state !== 'skip' && kana.test(target.split(breaks).filter(s => !resource.test(s.trim())).join('').replace(controls,'')))
        flags.push('kana');
      let term;
      if (terms.size && state !== 'skip') {
        for (let i=0; i<source.length && !term; i++) {
          term = terms.get(source[i])?.find(([key,val]) => source.startsWith(key,i) && !target.includes(val));
        }
        if (term) flags.push('term');
      }
      return {state,flags,term};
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
