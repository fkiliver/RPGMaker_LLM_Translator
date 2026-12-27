'use strict';

// All comparisons stay in this tab. No file names, glossary or old translations go to a model.
const Review = (() => {
  const syntax = typeof module === 'undefined' ? GameSyntax : require('./game-text.js');
  const resource = syntax.resource;
  const kana = /[ぁ-ゖァ-ヺｦ-ﾟ]/;
  const breaks = /\r\n|\n|\r/;
  const labels = {
    control:'控制符变化', lines:'换行变化', path:'资源路径变化', invalid:'异常输出',
    kana:'残留假名', term:'术语未命中', number:'数字或百分比变化',
    name:'专名或语言标签变化', meaning:'数值条件变化', quotes:'对白引号变化', address:'句首称呼需核对', width:'超出参考行宽'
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

  function checker(dict,limit=0) {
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
      if (state !== 'skip' && !(identical && syntax.languageSelector(left)) &&
          kana.test(right.plain.split(breaks).filter(s => !resource.test(s.trim())).join('')))
        flags.push('kana');
      const term=state==='skip' ? null : syntax.missed(left,right,lookup);
      if (state !== 'skip' && !identical && syntax.numbersChanged(left,right)) flags.push('number');
      if (!identical && syntax.nameChanged(left,right,lookup)) flags.push('name');
      if (state !== 'skip' && !identical && syntax.meaningChanged(left,right)) flags.push('meaning');
      if (state !== 'skip' && !identical && syntax.quotesChanged(left,right)) flags.push('quotes');
      if (!term && state !== 'skip' && !identical && syntax.addressMoved(left,right,lookup)) flags.push('address');
      const item = {state,flags,term};
      const width=state==='skip'?'':syntax.widthWarning(right,limit);
      if (width) { flags.push('width'); item.width=width; }
      if (identical) item.identical = true;
      if (term) {
        flags.push('term');
        if (right.parts.some(part=>part.includes(term[1]))) item.termOrder = true;
      }
      return item;
    };
  }

  // A one-off retry may send a visible name as a normal glossary hint. Do
  // not weaken its lock elsewhere in the sentence, or in the saved glossary.
  function addressOverride(source,dict) {
    const left=syntax.scan(source);
    if (left.broken || breaks.test(source)) return null;
    const lookup=syntax.dictionary(dict), term=syntax.addressTerm(left.plain,lookup);
    if (!term?.[2] || lookup(left).filter(hit=>hit[0]===term[0]).length!==1) return null;
    const [name,target]=term;
    const note=dict[name][1];
    return {name,dict:{...dict,[name]:[target,note || '人名']}};
  }

  // Browsers normalize line endings in textareas. Restore each original separator individually.
  function restoreLines(source, value) {
    const lines = source.match(/\r\n|\n|\r/g) || [];
    let i = 0;
    return value.replace(/\r\n|\n|\r/g, () => lines[i++] ?? lines[0] ?? '\n');
  }

  function memory(current, previous, identical=new Set(),dict={}) {
    const entries = [];
    // Keep longest-match precedence for ordinary terms, enforce only explicit locks.
    const lookup = syntax.dictionary(dict);
    const required = info => lookup(info).filter(term=>term[2]);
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
        const left=syntax.scan(s), right=syntax.scan(after,left);
        if (unsafe(structure(s,after,left,right)) || syntax.missed(left,right,required) ||
            syntax.nameChanged(left,right,lookup) || syntax.meaningChanged(left,right,true)) blocked++;
        else entries.push({source:s, before:t, after});
      }
    }
    return {entries,existing,conflict,missing,blocked,skipped};
  }

  // MTool can export both a whole dialogue box and individual lines from it. Only
  // use complete, literally matching lines. A second translation vetoes reuse.
  function* fragmentPlan(data, dict={}, identical=new Set(), limit=0) {
    const rows=Object.entries(data), pending=new Map(), check=checker(dict,limit);
    let scanned=0;
    for (const [source,text] of rows) {
      if (++scanned%256===0) yield scanned;
      if (breaks.test(source) || ready(source,text) || (source===text && identical.has(source)) || !needs(source)) continue;
      pending.set(source,{source,before:text,count:0});
    }
    function spansLines(parsed) {
      let template=false;
      for (const token of parsed.controls) {
        if (token==='`') template=!template;
        if (breaks.test(token) && (template || !/^(?:\r\n?|\n)$/.test(token))) return true;
      }
      return false;
    }
    const waiting=new Set();
    for (const [index,[source,text]] of rows.entries()) {
      if (++scanned%256===0) yield scanned;
      if (!breaks.test(source)) continue;
      const lines=source.split(breaks);
      if (!lines.some(line=>pending.has(line))) continue;
      const left=syntax.scan(source);
      if (!ready(source,text)) {
        if (source===text && identical.has(source) || left.broken || spansLines(left)) continue;
        for (const line of lines) if (pending.has(line)) waiting.add(line);
        continue;
      }
      const translated=text.split(breaks), right=syntax.scan(text,left);
      const invalid=structure(source,text,left,right).length || spansLines(left) || spansLines(right);
      for (const [i,line] of lines.entries()) {
        const item=pending.get(line);
        if (!item) continue;
        const target=translated[i];
        if (invalid || !ready(line,target) || check(line,target).flags.length) {
          item.blocked=true;
          continue;
        }
        if (!item.count) {
          item.after=target;
          item.row=index+1;
          item.line=i+1;
        } else if (target!==item.after) item.conflict=true;
        item.count++;
      }
    }
    const entries=[], deferred=[];
    let conflict=0, blocked=0, missing=0;
    for (const item of pending.values()) {
      if (item.conflict) conflict++;
      else if (item.blocked) blocked++;
      else if (waiting.has(item.source)) deferred.push(item.source);
      else if (!item.count) missing++;
      else entries.push(item);
    }
    return {entries,conflict,blocked,missing,deferred};
  }
  function fragments(...args) {
    const scan=fragmentPlan(...args);
    let step;
    do { step=scan.next(); } while (!step.done);
    return step.value;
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
  function progress(data, identical, boundaries=[], speakers={}, sourceId=null) {
    const doc = {format, rows:Object.keys(data).map(s => [s,data[s],s === data[s] && identical.has(s)])};
    const marked = [...boundaries];
    if (marked.length) doc.boundaries = marked;
    if (Object.keys(speakers).length) doc.speakers = speakers;
    if (sourceId) doc.source_id = sourceId;
    return doc;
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
    const result={data,identical};
    if (doc.boundaries !== undefined) {
      if (!Array.isArray(doc.boundaries) || doc.boundaries.length > doc.rows.length ||
          doc.boundaries.some(s=>typeof s !== 'string' || !Object.hasOwn(data,s)))
        throw Error('进度文件中的剧情分段与原文不一致。');
      result.boundaries=new Set(doc.boundaries);
    }
    if (doc.speakers !== undefined) {
      if (!doc.speakers || typeof doc.speakers!=='object' || Array.isArray(doc.speakers) ||
          Object.entries(doc.speakers).some(([s,v])=>!Object.hasOwn(data,s) || typeof v!=='string' ||
            !v || [...v].length>64 || /[\0\r\n]/.test(v)))
        throw Error('进度文件中的说话人信息无效。');
      result.speakers=Object.assign(Object.create(null),doc.speakers);
    }
    if (doc.source_id !== undefined) {
      if (typeof doc.source_id!=='string' || !/^[a-f0-9]{64}$/.test(doc.source_id))
        throw Error('进度文件中的游戏数据标记无效。');
      result.source_id=doc.source_id;
    }
    return result;
  }
  return {labels,checker,structure,unsafe,ready,needs,restoreLines,addressOverride,memory,fragmentPlan,fragments,apply,progress,openProgress};
})();
if (typeof module !== 'undefined') module.exports = Review;
