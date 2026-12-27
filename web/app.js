'use strict';
const $ = id => document.getElementById(id);
const form = $('config');
const field = name => form.elements.namedItem(name);
const show = (id, visible) => $(id).hidden = !visible;
const message = (text,success=false) => {
  $('notice').classList.toggle('success',success);
  $('notice').textContent = text;
  show('notice', !!text);
};
const guard = fn => async (...args) => {
  message('');
  try { await fn(...args); } catch (e) { message(e.message); }
};
async function api(path, body) {
  const response = await fetch('/api/' + path, body === undefined ? {} : {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)
  });
  if (!(response.headers.get('content-type') || '').includes('application/json')) throw Error('工作台响应异常，请检查本地服务。');
  const result = await response.json();
  if (!response.ok) throw Object.assign(Error(result.detail || '工作台请求失败，请检查设置。'), {status:response.status});
  return result;
}

// Reject duplicate source strings before JSON.parse can silently discard a translation.
function parseMap(raw) {
  let data;
  try { data = JSON.parse(raw); } catch { throw Error('JSON 解析失败，请检查双引号、逗号和编码。'); }
  if (!data || typeof data !== 'object' || Array.isArray(data)) throw Error('需要以日文原文为键的 JSON 对象。');
  const seen = new Set();
  for (const hit of raw.matchAll(/("(?:[^"\\]|\\.)*")\s*:?/g)) {
    if (!hit[0].endsWith(':')) continue;
    const key = JSON.parse(hit[1]);
    if (seen.has(key)) throw Error('发现重复原文，请先合并：' + key.slice(0,80));
    seen.add(key);
  }
  return data;
}

function readTerms(raw) {
  const terms = parseMap(raw.trim() || '{}');
  for (const [key,val] of Object.entries(terms)) GameSyntax.validate(key,val);
  return terms;
}
function clearTerm() {
  for (const id of ['termKey','termTarget','termNote']) $(id).value = '';
  $('lockTerm').checked = true;
  $('termResult').textContent = '锁定后将直接还原指定译名。普通术语只给模型作参考。';
}
$('saveTerm').onclick = () => {
  try {
    const terms = readTerms($('terms').value);
    const key = $('termKey').value.trim(), target = $('termTarget').value.trim(), note = $('termNote').value.trim();
    const value = $('lockTerm').checked ? [target,note,'lock'] : note ? [target,note] : target;
    GameSyntax.validate(key,value);
    if (Object.hasOwn(terms,key) && !confirm('替换词表中已有的「'+key+'」？')) return;
    $('terms').value = JSON.stringify({...terms,[key]:value},null,2);
    clearTerm();
    $('problem').textContent = '';
    $('termResult').textContent = '已写入 '+key+' → '+target+'。应用设置后生效。';
    $('termKey').focus();
  } catch (error) { $('problem').textContent = error.message; }
};
$('readTerms').onclick = () => $('termFile').click();
$('mergeTerms').onclick = () => $('mergeFile').click();
$('termFile').onchange = $('mergeFile').onchange = async event => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    const terms = readTerms(new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer()));
    if (event.target.id==='mergeFile') {
      if (!$('dialog').open || panel!=='termsPanel') return;
      $('problem').textContent='';
      TermReview.openMerge(()=>readTerms($('terms').value),terms,(result,count)=>{
        $('terms').value=JSON.stringify(result,null,2);
        $('termResult').textContent='已合并 '+count+' 条。应用设置后生效。';
      });
      return;
    }
    if ($('terms').value.trim() && !confirm('用新词表替换当前页面中的词条？')) return;
    $('terms').value = JSON.stringify(terms,null,2);
    $('problem').textContent = '';
  } catch (error) { $('problem').textContent = error.message; }
  finally { event.target.value = ''; }
};
$('writeTerms').onclick = () => {
  try { download('glossary.json',readTerms($('terms').value)); }
  catch (error) { $('problem').textContent = error.message; }
};
$('discoverTerms').onclick = async () => {
  const current=()=>readTerms($('terms').value);
  function* rows() {
    for (const source of keys) yield {source,text:data[source]};
  }
  try {
    if (!data || busy || partial) return;
    $('problem').textContent='';
    await TermReview.open(rows(),current,additions=>{
      $('terms').value=JSON.stringify({...current(),...additions},null,2);
      $('discoverNote').textContent='已加入 '+Object.keys(additions).length+' 条。应用设置后生效。';
    },'当前文本');
  } catch (error) { $('problem').textContent=error.message; }
};

function readSettings() {
  const config = Object.fromEntries(new FormData(form));
  [config.model_type, config.model_version] = config.profile.split(':');
  delete config.profile;
  config.endpoint = config.endpoint.trim();
  config.model = config.model.trim();
  const url = new URL(config.endpoint);
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.hash || !config.model)
    throw Error('请检查上游 HTTP(S) 地址和模型 ID。');
  for (const el of form.querySelectorAll('[type=number]')) config[el.name] = el.valueAsNumber;
  config.dict = readTerms($('terms').value);
  return config;
}
let config = readSettings();
let panel;
ModelProfile.attach({
  read: () => ({
    endpoint:field('endpoint').value.trim(), model:field('model').value.trim(),
    profile:field('profile').value, protocol:field('api_protocol').value
  }),
  apply(p) {
    if (panel !== 'modelPanel' || !$('dialog').open) return;
    field('api_key').value = '';
    field('endpoint').value = p.endpoint;
    field('model').value = p.model;
    field('api_protocol').value = p.protocol;
    field('profile').value = p.profile;
    resetLookup();
    $('problem').textContent = '';
    field('endpoint').focus();
  },
  download,
  error: text => { $('problem').textContent = text; }
});
let discovery = 0;
function resetLookup() {
  discovery++;
  $('models').replaceChildren();
  show('modelChoices',false);
  show('protocolNote',field('api_protocol').value === 'responses');
  $('listModels').disabled = false;
  $('listModels').textContent = '读取模型列表';
}
field('api_protocol').onchange = () => {
  const input = field('endpoint');
  const suffix = field('api_protocol').value === 'responses' ? 'responses' : 'chat/completions';
  if (!/[?#]/.test(input.value)) input.value = input.value.replace(/\/v1\/(?:chat\/completions|responses)\/?$/, '/v1/' + suffix);
  resetLookup();
};
field('endpoint').oninput = field('api_key').oninput = resetLookup;
$('models').onchange = () => {
  if ($('models').value) field('model').value = $('models').value;
};
$('listModels').onclick = async () => {
  resetLookup();
  const epoch = discovery;
  $('problem').textContent = '';
  $('listModels').disabled = true;
  $('listModels').textContent = '读取中…';
  try {
    const {models} = await api('models',{endpoint:field('endpoint').value.trim(), api_key:field('api_key').value});
    if (epoch !== discovery) return;
    $('models').replaceChildren(new Option('请选择 · 共 ' + models.length + ' 个',''));
    for (const model of models) $('models').append(new Option(model,model));
    show('modelChoices',true);
    $('models').focus();
  } catch (e) {
    if (epoch === discovery) $('problem').textContent = e.message;
  } finally {
    if (epoch === discovery) {
      $('listModels').disabled = false;
      $('listModels').textContent = '读取模型列表';
    }
  }
};
function showModel() {
  $('profileName').textContent = field('profile').selectedOptions[0].textContent;
  $('connection').textContent = config.model + '  ·  ' + new URL(config.endpoint).host +
    (config.api_protocol === 'responses' ? '  ·  Responses' : '');
  $('termCount').textContent = Object.keys(config.dict).length;
}
function modal(name) {
  panel = name;
  clearTerm();
  for (const id of ['modelPanel','termsPanel','trialPanel']) show(id,id === panel);
  field('profile').value = config.model_type + ':' + config.model_version;
  for (const el of form.querySelectorAll('[name]')) {
    if (Object.hasOwn(config, el.name)) el.value = config[el.name];
  }
  resetLookup();
  $('terms').value = Object.keys(config.dict).length ? JSON.stringify(config.dict,null,2) : '';
  $('discoverTerms').disabled=!data || busy || partial;
  $('discoverNote').textContent=!data?'请先打开一份游戏文本':busy || partial?'请在任务结束后提取':'仅在本机查找候选';
  $('chinese').value = '';
  $('heading').textContent = {modelPanel:'模型设置',termsPanel:'术语表',trialPanel:'单句试译'}[panel];
  $('problem').textContent = '';
  $('apply').textContent = panel === 'trialPanel' ? '开始试译' : '应用设置';
  $('dialog').showModal();
}
$('edit').onclick = $('settings').onclick = () => modal('modelPanel');
$('glossary').onclick = () => modal('termsPanel');
$('trial').onclick = () => modal('trialPanel');
$('close').onclick = () => $('dialog').close();
form.onsubmit = async event => {
  event.preventDefault();
  $('problem').textContent = '';
  if (panel !== 'trialPanel') {
    try {
      if (panel === 'termsPanel' && ['termKey','termTarget','termNote'].some(id=>$(id).value.trim()))
        throw Error('还有未写入的词条，请先点「写入词表」或清空这几个输入框。');
      config = readSettings();
      showModel();
      if (data && !busy) { refreshChecks(); render(); }
      $('dialog').close();
      message(busy || bridgeRunning ? '设置已更新，将在下次启动任务或服务时生效。' : '');
    } catch (error) { $('problem').textContent = error.message; }
    return;
  }
  $('apply').disabled = true;
  $('chinese').value = '正在请求模型…';
  try {
    const result = await api('test', {config,text:$('japanese').value});
    $('chinese').value = result.translation;
  } catch (error) {
    $('chinese').value = '';
    $('problem').textContent = error.message;
  } finally { $('apply').disabled = false; }
};

let data = null, filename = '', keys = [], page = 0, job = null, timer;
let identical = new Set();
let bridgeView = false, busy = false, dirty = false, bridgeRunning = false, partial = false;
const pageSize = 30;
let inspect, issues = new Map(), counts, lastReuse = null;
const quickFilters = [...document.querySelectorAll('[data-filter]')];

function recheck(key) {
  const prev = issues.get(key);
  if (prev) {
    counts[prev.state]--;
    if (prev.flags.length) counts.review--;
  }
  const item = inspect(key,data[key],identical.has(key));
  counts[item.state]++;
  if (item.flags.length) counts.review++;
  issues.set(key,item);
  return item;
}

function refreshChecks() {
  inspect = Review.checker(config.dict,Number($('lineLimit').value));
  issues = new Map();
  counts = {todo:0,ready:0,skip:0,review:0};
  for (const key of keys) recheck(key);
}

function showChecks() {
  if (busy || !data || !counts) return;
  for (const btn of quickFilters) {
    const name = btn.dataset.filter;
    btn.querySelector('b').textContent = counts[name];
    btn.setAttribute('aria-pressed',$('filter').value === name);
  }
  $('report').disabled = !counts.review;
  $('run').disabled = partial || !counts.todo;
  $('run').title = counts.todo ? '翻译全部待译项，筛选不影响范围' : '当前没有需要批量翻译的条目';
}
for (const btn of quickFilters) btn.onclick = () => {
  const filter = $('filter');
  filter.value = filter.value === btn.dataset.filter ? 'all' : btn.dataset.filter;
  filter.onchange();
};

$('lineLimit').onchange = () => {
  const enabled=Number($('lineLimit').value)>0;
  $('filter').querySelector('[value=width]').disabled=!enabled;
  if (!enabled && $('filter').value==='width') $('filter').value='all';
  show('widthNote',enabled);
  page=0;
  refreshChecks();
  render();
};

function reasons(item) {
  return item.flags.map(f => f === 'width' ? item.width : f === 'term'
    ? (item.termOrder ? '锁定译名位置或数量不符' : Review.labels.term) + ' · ' + item.term.join(' → ')
    : Review.labels[f]);
}
function badges(node,item) {
  node.replaceChildren();
  if (item.identical) {
    const badge = document.createElement('small');
    badge.className = 'same';
    badge.textContent = '已保留原文';
    node.append(badge);
  }
  for (const text of reasons(item)) {
    const badge = document.createElement('small');
    badge.textContent = text;
    node.append(badge);
  }
}
function layout() {
  show('hero', !bridgeView && !data);
  show('project', !bridgeView && !!data);
  show('progress', !bridgeView && !!job);
  show('workspace', !bridgeView);
  show('instructions', bridgeView);
  show('bridgeHero', bridgeView);
  show('empty', !data);
  show('table', !!data);
  show('tools', !!data);
  show('quality', !!data && !busy);
  show('memoryNote', !!lastReuse && !bridgeView && !busy);
  show('reuse', !busy && !partial);
  show('reuseLines', !busy && !partial);
  show('export', !busy);
  show('checkpoint', busy);
  show('saveProgress',!partial && !busy);
  $('checkpoint').disabled = !job;
  $('filter').disabled = busy;
  $('lineLimit').disabled = busy;
  show('run', !busy);
  $('run').disabled = partial;
  show('stop', busy);
  $('replace').disabled = $('export').disabled = busy;
  $('stop').disabled = !job || job.status !== 'running';
  $('bridge').setAttribute('aria-pressed', bridgeView);
  $('mtool').setAttribute('aria-pressed', !bridgeView);
  $('title').textContent = filename;
  $('count').textContent = keys.length;
  if (data) $('summary').textContent = partial ? '当前仅为最近的译文片段，不能作为完整文件回注' :
    busy ? '保存进度可随时续译，不会中断翻译' : '保存进度供工作台续译，导出 JSON 供 MTool 加载';
  showChecks();
}
function render() {
  if (!data) return;
  showChecks();
  const search = $('search').value.toLowerCase();
  const filter = $('filter').value;
  const indices = [];
  keys.forEach((key,i) => {
    if (!busy && filter !== 'all') {
      const item = issues.get(key);
      if (filter === 'review' ? !item.flags.length : item.state !== filter && !item.flags.includes(filter)) return;
    }
    if (!search || key.toLowerCase().includes(search) || data[key]?.toLowerCase().includes(search)) indices.push(i);
  });
  page = Math.min(page,Math.max(0, Math.ceil(indices.length / pageSize)-1));
  const start = page * pageSize;
  const rows = $('rows');
  rows.replaceChildren();
  for (const index of indices.slice(start,start+pageSize)) {
    const key = keys[index];
    const row = document.createElement('div');
    row.className = 'columns';
    const number = document.createElement('span'), source = document.createElement('span');
    number.textContent = index + 1;
    source.textContent = key;
    const cell = document.createElement('div'), flags = document.createElement('div');
    cell.className = 'translation';
    flags.className = 'flags';
    const translated = document.createElement('textarea');
    translated.setAttribute('aria-label','第 ' + (index+1) + ' 条译文');
    translated.rows = 1;
    const item = busy ? null : issues.get(key);
    translated.placeholder = item?.state === 'skip' ? '原样保留' : '待译';
    translated.readOnly = busy;
    translated.value = data[key] ?? '';
    translated.oninput = () => {
      data[key] = Review.restoreLines(key,translated.value);
      if (data[key] !== key) identical.delete(key);
      dirty = true;
      badges(flags,recheck(key));
      showChecks();
    };
    if (item) badges(flags,item);
    cell.append(translated,flags);
    const action = document.createElement('button');
    action.className = 'text redo';
    action.disabled = busy || partial || item?.state === 'skip';
    action.textContent = item?.state === 'skip' ? '跳过' : '重译';
    action.setAttribute('aria-label','重译第 ' + (index+1) + ' 条');
    action.onclick = () => compare(index);
    row.append(number,source,cell,action);
    rows.append(row);
  }
  $('range').textContent = indices.length ? (start+1) + ' – ' + Math.min(start+pageSize, indices.length) + '  /  ' + indices.length + ' 条' : '没有匹配的文本';
  $('prev').disabled = !page;
  $('next').disabled = start+pageSize >= indices.length;
}
$('prev').onclick = () => { page--; render(); };
$('next').onclick = () => { page++; render(); };
$('filter').onchange = $('search').oninput = () => { page = 0; render(); };
function load(map,name,confirmed=new Set()) {
  if (busy) throw Error('请先停止当前任务。');
  if (dirty && !confirm('当前修改还没有导出。确定要换文件吗？')) return;
  filename = name;
  data = map;
  identical = confirmed;
  keys = Object.keys(map);
  page = 0; job = null; dirty = false; partial = false; lastReuse = null;
  refreshChecks();
  $('filter').value = 'all';
  $('search').value = '';
  layout(); render();
}
async function readMap(file) {
  let raw;
  try { raw = new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer()); }
  catch { throw Error('文件读取失败，请将 MTool JSON 另存为 UTF-8 编码后再试。'); }
  const map = parseMap(raw);
  const progress = Review.openProgress(map);
  if (progress) return progress;
  if (!Object.keys(map).length || Object.values(map).some(v => v !== null && typeof v !== 'string'))
    throw Error('请导入非空 MTool JSON，译文应为字符串或 null。');
  return {data:map,identical:new Set()};
}
const openFile = guard(async file => {
  if (!file) return;
  const doc = await readMap(file);
  load(doc.data,file.name.replace(/\.progress\.json$/i,'.json'),doc.identical);
});
$('open').onclick = $('replace').onclick = () => $('file').click();
$('file').onchange = e => { openFile(e.target.files[0]); e.target.value = ''; };
window.ondragover = e => { e.preventDefault(); if (!bridgeView) document.body.classList.add('drag'); };
window.ondragleave = e => { if (!e.relatedTarget) document.body.classList.remove('drag'); };
window.ondrop = e => {
  e.preventDefault();
  document.body.classList.remove('drag');
  if (!bridgeView && !document.querySelector('dialog[open]')) openFile(e.dataTransfer.files[0]);
};
$('demo').onclick = guard(() => load({
  '「おはよう、勇者さん！」':'「早上好，勇者！」','北の森に行ってみよう。':'','\\C[2]薬草\\C[0]を手に入れた！':'',
  '星乃は空を見上げた。\n遠くに光が見える。':'','冒険を続けますか？':'','audio/bgm/森.ogg':'',
  'ミカ「星乃、見て！」\n橋の向こうだよ。':'美嘉「星乃，快看！」\n就在桥的另一边。','橋の向こうだよ。':'',
  'ﾐｶ「急いで！」':'米卡「快点！」','星乃「今行くよ！」':'星乃「这就来！」'
}, '示例故事.json'));
function download(name, value) {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([JSON.stringify(value,null,2)], {type:'application/json'}));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href),10000);
}
$('export').onclick = () => {
  if (counts.review && !confirm('仍有 ' + counts.review + ' 条需复核。要保留当前译文并导出吗？')) return;
  download(filename.replace(/\.json$/i,'') + '.translated.json',data);
  dirty = false;
};
$('saveProgress').onclick = $('checkpoint').onclick = guard(async () => {
  const name = filename.replace(/\.json$/i,'');
  const snapshot = busy ? await api('jobs/' + job.id + '/checkpoint?with_state=true') : {data,identical};
  download(name + '.progress.json',Review.progress(snapshot.data,new Set(snapshot.identical)));
  if (snapshot.data === data) dirty = false;
  message('进度文件保留文本和同文标记，可在工作台重新打开。回到游戏请使用“导出 JSON”。',true);
});
$('report').onclick = () => {
  const rows = [];
  keys.forEach((source,i) => {
    const item = issues.get(source);
    if (item.flags.length) rows.push({line:i+1,source,translation:data[source],issues:reasons(item)});
  });
  download(filename.replace(/\.json$/i,'') + '.review.json',{file:filename,rows});
};
window.onbeforeunload = e => { if (dirty && !busy) { e.preventDefault(); e.returnValue = true; } };

// A memory file is untrusted input. Only copy reviewed values into existing keys.
let memory, memoryPage, lineScan;
const memorySize = 6;
$('reuse').onclick = () => $('memoryFile').click();
$('memoryFile').onchange = guard(async event => {
  const file = event.target.files[0], destination = data;
  event.target.value = '';
  if (!file) return;
  const previous = (await readMap(file)).data;
  if (busy || partial || destination !== data || document.querySelector('dialog[open]')) return;
  memory = Review.memory(data,previous,identical);
  $('reuseTitle').textContent = '复用旧译';
  $('memoryName').textContent = '旧译文件 · ' + file.name;
  $('reuseDetails').textContent = '仅填入原文完全一致的待译项。已保留 ' + memory.conflict +
    ' 条冲突的现译，跳过 ' + memory.skipped + ' 条路径或非日文。控制符、换行或输出异常的旧译不会写入。';
  previewMemory('旧译','保留现译',memory.existing);
});
$('reuseLines').onclick = guard(async () => {
  if (!data || busy || partial) return;
  $('reuseTitle').textContent = '复用分行';
  const limit=Number($('lineLimit').value);
  if (keys.length<1024) memory=Review.fragments(data,config.dict,identical,limit);
  else {
    const scan=lineScan=Review.fragmentPlan(data,config.dict,identical,limit);
    const dialog=$('memoryDialog');
    for (const id of ['reuseStats','firstPass','memoryPager','memoryActions']) show(id,false);
    $('candidates').replaceChildren();
    $('reuseDetails').textContent='仅在本机比对。关闭窗口即可停止扫描。';
    dialog.showModal();
    let last=performance.now();
    while (dialog.open && lineScan===scan) {
      const step=scan.next();
      if (step.done) { memory=step.value; break; }
      if (performance.now()-last<20) continue;
      $('memoryName').textContent='查找重复分行 · '+Math.floor(step.value*50/keys.length)+'%';
      await new Promise(resolve=>setTimeout(resolve,0));
      last=performance.now();
    }
    if (!dialog.open || lineScan!==scan) return;
    lineScan=null;
  }
  $('memoryName').textContent = '从当前文件的多行对白中，找出另有单行记录的待译文本。';
  $('reuseDetails').textContent = '仅列出整行相同、译法唯一且通过校对的候选。跨行脚本和控制符异常的段落已排除。请核对语序及语境后勾选。';
  previewMemory('分行','译法冲突',memory.conflict);
});
function previewMemory(kind,label,count) {
  memory.kind=kind;
  memory.selected = new Set(kind==='旧译' ? memory.entries : []);
  show('reuseStats',true);
  show('memoryActions',memory.entries.length>0);
  show('memoryPager',memory.entries.length>0);
  show('firstPass',!!memory.deferred?.length);
  if (memory.deferred?.length) {
    const held=memory.deferred.length+memory.entries.length;
    $('firstPassNote').textContent='有 '+memory.deferred.length+' 条单行也出现在未译整段中。'+
      (memory.entries.length?'连同下方候选，本轮暂缓 '+held+' 条。':'本轮先跳过这些单行。')+
      '其余待译项将使用当前模型。结束后可预览分行，未采用的仍是待译项。';
    $('translateRest').textContent='开始翻译其余 '+(counts.todo-held)+' 条';
    $('translateRest').classList.toggle('primary',!memory.entries.length);
  }
  memoryPage = 0;
  $('reuseStats').replaceChildren();
  for (const [name,value] of [['可复用',memory.entries.length],[label,count],
    ['未匹配',memory.missing],['风险拦截',memory.blocked]]) {
    const cell = document.createElement('span'), b = document.createElement('b');
    b.textContent = value;
    cell.append(b,name);
    $('reuseStats').append(cell);
  }
  renderMemory();
  if (!$('memoryDialog').open) $('memoryDialog').showModal();
}
function selectedCount() {
  $('translateRest').disabled=!!memory.selected.size;
  $('confirmMemory').textContent = '应用 ' + memory.selected.size + ' 条' + memory.kind;
  $('confirmMemory').disabled = !memory.selected.size;
  $('selectMemory').textContent = memory.selected.size === memory.entries.length ? '取消全选' : '全部选中';
  $('selectMemory').disabled = !memory.entries.length;
}
function renderMemory() {
  const start = memoryPage * memorySize, total = memory.entries.length;
  const rows = $('candidates');
  rows.replaceChildren();
  for (const entry of memory.entries.slice(start,start+memorySize)) {
    const label = document.createElement('label'), box = document.createElement('input');
    box.type = 'checkbox';
    box.checked = memory.selected.has(entry);
    box.onchange = () => {
      if (box.checked) memory.selected.add(entry);
      else memory.selected.delete(entry);
      selectedCount();
    };
    label.append(box);
    for (const text of [entry.source,entry.after]) {
      const cell = document.createElement('span');
      cell.textContent = text;
      if (entry.row && text===entry.source) {
        const origin=document.createElement('small');
        origin.textContent='来源 · 第 '+entry.row+' 条，第 '+entry.line+' 行'+(entry.count>1?' · '+entry.count+' 处一致':'');
        cell.append(origin);
      }
      label.append(cell);
    }
    rows.append(label);
  }
  rows.scrollTop = 0;
  $('older').disabled = !memoryPage;
  $('newer').disabled = start + memorySize >= total;
  $('reusePage').textContent = total ? (start+1) + ' – ' + Math.min(total,start+memorySize) + ' / ' + total : '暂无可复用的'+memory.kind;
  selectedCount();
}
$('older').onclick = () => { memoryPage--; renderMemory(); };
$('newer').onclick = () => { memoryPage++; renderMemory(); };
$('selectMemory').onclick = () => {
  memory.selected = new Set(memory.selected.size === memory.entries.length ? [] : memory.entries);
  renderMemory();
};
$('closeMemory').onclick = () => $('memoryDialog').close();
$('memoryDialog').onclose = () => {
  if (!$('memoryDialog').open) { memory = lineScan = null; $('candidates').replaceChildren(); }
};
$('confirmMemory').onclick = () => {
  lastReuse = [...memory.selected];
  const changed = Review.apply(data,lastReuse);
  $('memoryDialog').close();
  $('memorySummary').textContent = '已复用 ' + changed + ' 条' + memory.kind + '。再次复用或开始翻译前可以撤销。';
  dirty = true;
  $('filter').value = 'all';
  refreshChecks(); layout(); render();
};
$('undoReuse').onclick = () => {
  const changed = Review.apply(data,lastReuse,true);
  lastReuse = null;
  dirty = true;
  refreshChecks(); layout(); render();
  message('已撤销 ' + changed + ' 条复用结果，保留了后续手工修改。',true);
};


async function chooseHistory(current,index) {
  const {context_size, context_mode, context_chars} = config;
  const choices = $('historyChoices');
  choices.replaceChildren();
  show('historyPanel',context_size > 0);
  $('historyPanel').open = false;
  if (!context_size) return;
  $('requestRedo').disabled = true;
  const summary = $('historySummary');
  summary.textContent = '正在本机筛选上文…';
  $('historyGuide').textContent = '仅在请求重译时带入选中的句子。';
  const rows = keys.slice(Math.max(0,index-5000),index).map(key => [key,data[key]]);
  try {
    const {history} = await api('context',{text:current.source,rows,context_size,context_mode,context_chars});
    if (current !== candidate) return;
    const gal = config.model_type === 'galtransl';
    current.redraw = () => {
      const selected = current.pairs.filter(item=>item.box.checked).length;
      const changed = current.sent?.some((value,i)=>value!==current.pairs[i].box.checked);
      summary.textContent = history.length ? '本次上文 · 已选 ' + selected + ' / ' + history.length :
        '未找到适用上文 · 仅重译本句';
      if (changed) summary.textContent += ' · 新选择将在下次请求生效';
    };
    for (const pair of history) {
      const label = document.createElement('label'), box = document.createElement('input');
      label.className = 'checkLine';
      box.type = 'checkbox';
      box.checked = true;
      box.onchange = current.redraw;
      const line = document.createElement('span');
      line.textContent = gal ? pair[1] : pair.join('\n');
      label.append(box,line);
      choices.append(label);
      current.pairs.push({box,pair});
    }
    $('historyGuide').textContent = history.length
      ? (gal ? 'GalTransl 只带入勾选的译文。' : 'Sakura 带入勾选的原文和译文。') + '取消勾选即可排除无关对白。'
      : '仅从前 5000 条内选取已完成、格式有效且符合当前设置的句子。';
    $('historyPanel').open = history.length > 0;
    current.redraw();
  } catch {
    if (current === candidate) {
      current.pairs = [];
      current.redraw = null;
      choices.replaceChildren();
      summary.textContent = '上文预览失败 · 仅重译本句';
    }
  } finally {
    if (current === candidate) $('requestRedo').disabled = false;
  }
}

let candidate;
function compare(index) {
  const source = keys[index];
  const soft=issues.get(source)?.flags.includes('address') ? Review.addressOverride(source,config.dict) : null;
  candidate = {source,pairs:[],soft};
  $('addressHint').checked=$('addressHint').disabled=false;
  show('addressOption',!!soft);
  if (soft) $('addressNote').textContent='本句把「'+soft.name+'」改为普通提示，发送可见原名给模型。保留词表中的锁定。';
  $('compareHeading').textContent = '重译第 ' + (index+1) + ' 条';
  $('redoSource').textContent = source;
  $('redoBefore').textContent = data[source] || '待译';
  $('keepSource').textContent = identical.has(source) ? '恢复待译' : '保留原文';
  $('redoAfter').value = '';
  $('redoAfter').readOnly = false;
  $('requestRedo').disabled = false;
  $('redoNote').textContent = (config.context_size ? '' : '上文已关闭，可在模型设置中调整。') + '采用前保留当前译文。';
  chooseHistory(candidate,index);
  $('acceptRedo').disabled = true;
  $('compareDialog').showModal();
}
function validateCandidate() {
  const value = Review.restoreLines(candidate.source,$('redoAfter').value);
  const item = inspect(candidate.source,value,true);
  $('acceptRedo').disabled = !value.trim() || Review.unsafe(item.flags);
  $('redoNote').textContent = reasons(item).join(' · ') || '确认无误后再采用。';
}
$('redoAfter').oninput = validateCandidate;
$('closeCompare').onclick = () => $('compareDialog').close();
$('compareDialog').onclose = () => {
  if ($('compareDialog').open) return;
  candidate = null;
  $('historyChoices').replaceChildren();
};
$('keepSource').onclick = () => {
  const {source} = candidate;
  if (identical.has(source)) identical.delete(source);
  else {
    if (Review.ready(source,data[source]) && !confirm('用原文替换当前译文，并在批量翻译中跳过这条？')) return;
    data[source] = source;
    identical.add(source);
  }
  dirty = true;
  recheck(source); render();
  $('compareDialog').close();
};
$('requestRedo').onclick = async () => {
  const current = candidate;
  $('requestRedo').disabled = $('acceptRedo').disabled = $('redoAfter').readOnly = true;
  $('redoNote').textContent = '正在请求模型…';
  try {
    const selected = current.pairs.map(item=>item.box.checked);
    const history = current.pairs.filter((item,i)=>selected[i]).map(item=>item.pair);
    for (const {box} of current.pairs) box.disabled = true;
    const settings=current.soft && $('addressHint').checked ? {...config,dict:current.soft.dict} : config;
    $('addressHint').disabled=true;
    const result = await api('test',{config:settings,text:current.source,history});
    if (candidate !== current) return;
    current.sent = selected;
    current.redraw?.();
    $('redoAfter').value = result.translation;
    validateCandidate();
  } catch (error) {
    if (candidate === current) {
      validateCandidate();
      $('redoNote').textContent = error.message;
    }
  } finally {
    if (candidate === current) {
      $('requestRedo').disabled = $('redoAfter').readOnly = false;
      $('addressHint').disabled=false;
      for (const {box} of current.pairs) box.disabled = false;
    }
  }
};
$('acceptRedo').onclick = () => {
  const {source} = candidate;
  data[source] = Review.restoreLines(source,$('redoAfter').value);
  if (data[source] === source) identical.add(source);
  else identical.delete(source);
  dirty = true;
  recheck(source); render();
  $('compareDialog').close();
};

function displayProgress(state) {
  const status = {running:'翻译中',stopping:'正在等待已发送的请求完成',stopped:'已停止',done:'处理完成',error:'处理异常'};
  $('state').textContent = status[state.status];
  $('stats').textContent = state.completed + ' / ' + state.total + ' 条  ·  失败 ' + state.failures + ' 条';
  if (state.deferred) $('stats').textContent+='  ·  暂缓 '+state.deferred+' 条分行';
  const progress = document.querySelector('progress');
  progress.max = Math.max(state.total,1);
  progress.value = state.completed;
  $('errors').textContent = [state.detail,...(state.errors || []).map(e => '第 ' + e.line + ' 条 · ' + e.message)].filter(Boolean).join('\n');
}

async function sync(state) {
  clearTimeout(timer);
  job = state;
  const id = state.id;
  if (!data) { data = Object.create(null); filename = '最近任务.json'; partial = true; }
  for (const {source,translation} of state.recent || []) {
    if (!Object.hasOwn(data,source)) keys.push(source);
    data[source] = translation;
  }
  displayProgress(state);
  layout(); render();
  try {
    if (state.status !== 'running' && state.status !== 'stopping') {
      const result = await api('jobs/' + id + '/result?with_state=true');
      data = result.data;
      identical = new Set(result.identical);
      keys = Object.keys(data);
      partial = false;
      busy = false;
      dirty = true;
      refreshChecks();
      layout(); render();
      if (state.deferred && state.status==='done') {
        if (!document.querySelector('dialog[open]') && !bridgeView) $('reuseLines').click();
        else message('本轮暂缓 '+state.deferred+' 条。回到 MTool 后点击「复用分行」核对候选。',true);
      }
      return;
    }
    timer = setTimeout(() => poll(id),650);
  } catch (error) { retry(id,error); }
}
function retry(id,error) {
  if (job?.id !== id || !busy) return;
  if (error.status === 404) {
    busy = false;
    job = null;
    dirty = true;
    if (partial) filename = '仅部分译文.json';
    refreshChecks();
    layout(); render();
    message('任务已失效，已保留本页收到的内容。请先导出副本，再重新导入原文件核对。');
    return;
  }
  message(error.message + ' 连接已中断，将自动重试。刷新前请确认工作台进程仍在运行。');
  timer = setTimeout(() => poll(id),3000);
}
async function poll(id) {
  try {
    const state = await api('jobs/' + id);
    if (job?.id === id && busy) { message(''); await sync(state); }
  } catch (error) { retry(id,error); }
}
$('run').onclick = guard(()=>startBatch([]));
$('translateRest').onclick = guard(async () => {
  if (busy || partial || !memory?.deferred?.length || memory.selected.size) return;
  const deferred=memory.deferred.concat(memory.entries.map(e=>e.source));
  $('memoryDialog').close();
  await startBatch(deferred);
});
async function startBatch(deferred) {
  busy = true;
  job = null;
  $('filter').value = 'all';
  layout(); render();
  try {
    const state = await api('jobs',{config,data,identical:[...identical],deferred});
    lastReuse = null;
    await sync(state);
  }
  catch (error) { busy = false; layout(); render(); throw error; }
}
$('stop').onclick = guard(async () => {
  $('stop').disabled = true;
  try {
    const state = await api('jobs/' + job.id + '/stop',{});
    if (busy && state.id === job.id) { job = state; displayProgress(state); }
  } finally { layout(); }
});

function showBridge(status) {
  bridgeRunning = status.running;
  $('url').textContent = status.url;
  $('switch').textContent = bridgeRunning ? '停止服务' : '启动服务';
  $('switch').classList.toggle('on',bridgeRunning);
  $('bridgeState').textContent = bridgeRunning ? '服务运行中' : '尚未启动';
}
$('bridge').onclick = guard(async () => {
  bridgeView = true; layout();
  showBridge(await api('bridge'));
});
$('mtool').onclick = () => { bridgeView = false; layout(); };
$('switch').onclick = guard(async () => {
  $('switch').disabled = true;
  try { showBridge(await api(bridgeRunning ? 'bridge/stop' : 'bridge/start',bridgeRunning ? {} : {config})); }
  finally { $('switch').disabled = false; }
});
$('copy').onclick = guard(async () => {
  await navigator.clipboard.writeText($('url').textContent);
  $('copy').textContent = '已复制';
  setTimeout(() => $('copy').textContent = '复制地址',1800);
});
showModel();
layout();
guard(async () => {
  const state = await api('jobs/current');
  if (state && !data) { busy = true; await sync(state); }
})();
