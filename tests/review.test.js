'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const review = require('../web/review.js');

test('reuse exact keys, preserve manual edits, require translated safe candidates', () => {
  const current = {'猫だ':'', '犬だ':'犬犬', '鳥だ':null, '朝だ':'朝だ', '犬だ！':'', 'img/猫.png':'', 'BGM':'', '海だ':''};
  const old = {'猫だ':'小猫', '犬だ':'小狗', '鳥だ':'小鸟', '朝だ':'早晨', '犬だ!':'狗！', 'img/猫.png':'img/貓.png', '海だ':'海だ', '古い':'已删除'};
  const before = {...current};
  const plan = review.memory(current,old);
  assert.deepEqual(current,before);
  assert.deepEqual(plan.entries.map(i => i.source),['猫だ','鳥だ','朝だ']);
  assert.equal(plan.conflict,1);
  assert.equal(plan.existing,1);
  assert.equal(plan.skipped,2);
  assert.equal(plan.missing,2);
  assert.equal(review.apply(current,plan.entries),3);
  current['猫だ']='手工改过';
  assert.equal(review.apply(current,plan.entries,true),2);
  assert.deepEqual(current,{...before,'猫だ':'手工改过'});
});

test('reject corrupted resources, reordered controls and invalid results, keep safe mixed line endings', () => {
  const old = {
    '猫\n犬':'猫狗', '朝\n\n夜':'早\n啊\n晚', '犬\nimg/朝.png':'狗\nimg/早.png',
    '天気':'<think>天气', '素敵':'很棒\0', '\\C[1]花\\C[0]':'\\C[2]花\\C[0]',
    '朝%1%2':'早%2%1','敵{0}':'敌人', '「花」\r\n風\r月\n雪':'「鲜花」\n风\n月\n雪'
  };
  const current = Object.fromEntries(Object.keys(old).map(s => [s,null]));
  const plan = review.memory(current,old);
  assert.equal(plan.blocked,8);
  assert.equal(plan.entries.length,1);
  assert.equal(plan.entries[0].after,'「鲜花」\r\n风\r月\n雪');
  assert.deepEqual(review.structure('猫\r\n犬','猫\n狗'),['lines']);
  assert.equal(review.restoreLines('甲\r\n乙\n丙','一\n二\n三\n四'),'一\r\n二\n三\r\n四');
});

test('check placeholders per line, including tags and Translator++ markers', () => {
  for (const token of ['\\N[1]','\\!','\\V<foo>','${dat[1]}','$dat[1]','%1','%2$04d','%s','{2:N1}','<color=#fff>','</color>','控制符【2】']) {
    const s = '森' + token + '\n夜';
    assert.deepEqual(review.structure(s,'森林' + token + '\n夜晚'),[]);
    assert.deepEqual(review.structure(s,'森林\n夜晚' + token),['control']);
  }
});

test('glossary and remaining kana produce hints, not destructive fixes', () => {
  const check = review.checker({'星乃':['星野','角色'],'薬草':'草药'});
  const item = check('星乃が薬草を拾った','星乃拿到了薬草です');
  assert.equal(item.state,'ready');
  assert.deepEqual(item.flags,['kana','term']);
  assert.deepEqual(item.term,['星乃','星野']);
  assert.equal(review.unsafe(item.flags),false);
  assert.deepEqual(check('薬草','草药').flags,[]);
  assert.deepEqual(check('「猫」','「ﾈｺ」').flags,['kana']);
  assert.deepEqual(check('花\nimg/か.png','鲜花\nimg/か.png').flags,[]);
  assert.deepEqual(check('猫\\N[ミカ]','小猫\\N[ミカ]').flags,[]);
});

test('skips do not count as pending even when a path contains kana', () => {
  const check = review.checker({});
  assert.equal(check('audio/bgm/森.ogg',null).state,'skip');
  assert.equal(check('img/あ.png','img/啊.png').flags[0],'path');
  assert.equal(check('123','').state,'skip');
  assert.equal(check('朝','朝').state,'todo');
  assert.equal(check('明日','   ').state,'todo');
  assert.equal(check('ﾊﾟﾝ',null).state,'todo');
  assert.equal(check('明日\npictures/あ.png',null).state,'todo');
});

test('resume confirmed identical translations without changing the game JSON or the pending rows', () => {
  const data = JSON.parse('{"魔法":"魔法","朝だ":"朝だ","猫":null,"format":"key","__proto__":""}');
  const saved = review.progress(data,new Set(['魔法']));
  const doc = review.openProgress(JSON.parse(JSON.stringify(saved)));
  assert.deepEqual({...doc.data},data);
  assert.deepEqual([...doc.identical],['魔法']);
  const check = review.checker({});
  assert.equal(check('魔法','魔法').state,'todo');
  assert.equal(check('魔法','魔法',true).state,'ready');
  assert.equal(check('朝だ','朝だ',true).flags[0],'kana');
  assert.equal(review.memory(data,{'魔法':'法术'},doc.identical).entries.length,0);
  assert.equal(review.openProgress({format:saved.format,rows:'string'}),null);
  for (const rows of [[],[['猫','狗',true]],[['犬',null,false],['犬','一',false]],[['猫',null,0]]])
    assert.throws(()=>review.openProgress({...saved,rows}));
});

test('new and deleted keys never leak into an update, and the second import is idempotent', () => {
  const current = JSON.parse('{"勇者":"","__proto__":"","toString":null}');
  const previous = JSON.parse('{"勇者":"勇士","古い":"删除","__proto__":"x"}');
  assert.equal(review.apply(current,review.memory(current,previous).entries),1);
  assert.equal(review.memory(current,previous).entries.length,0);
  assert.equal(current.__proto__,'');
  assert(!Object.hasOwn(current,'古い'));
});

const syntax = require('../web/game-text.js');

test('shared corpus keeps nested code opaque and display text editable', () => {
  for (const [source,expected] of require('./game-syntax.json')) {
    const result = syntax.scan(source);
    assert.equal(result.broken,false,source);
    assert.deepEqual(result.controls.filter(s=>!/^[\r\n]/.test(s)),expected,source);
  }
  assert.equal(syntax.scan('月${fn(2)').broken,true);
});
test('term matching skips calls, selects longest names and counts pins', () => {
  const lookup = syntax.dictionary({'星':'星星','星乃':['星野','女主角','lock'],'ミカ':'美嘉','HP':'体力'});
  const input = syntax.scan('星乃と星乃とﾐｶとPHP${fn("星")}');
  assert.deepEqual(lookup(input).map(x=>x[0]),['星乃','星乃','ミカ']);
  assert.deepEqual(syntax.missed(input,syntax.scan('星野和美嘉'),lookup),['星乃','星野']);
  assert.equal(syntax.missed(input,syntax.scan('星野和星野和美嘉'),lookup),null);
  assert.throws(()=>syntax.validate('星乃',['${fn()}','','lock']));
});

test('locked names stay on their own line, in order and between the same controls', () => {
  const check = review.checker({'星乃':['星野','','lock'],'鈴':['玲','','lock'],'星':['星','','lock']});
  const source = '星乃と鈴は\\V[1]へ\n星からの手紙';
  assert.deepEqual(check(source,'星野和玲前往\\V[1]\n星寄来的信').flags,[]);
  for (const target of ['玲和星野前往\\V[1]\n星寄来的信','星野前往\\V[1]玲\n星寄来的信',
                        '星野和玲前往\\V[1]星\n寄来的信','星野和玲和玲前往\\V[1]\n星寄来的信']) {
    const item = check(source,target);
    assert.deepEqual(item.flags,['term']);
    assert.equal(item.termOrder,true);
    assert.equal(review.unsafe(item.flags),false);
  }
  assert.deepEqual(check('星乃と星','星野').flags,['term']);
  assert.deepEqual(check('星乃の話\nimg/星乃.prefab','星野的故事\nimg/星乃.prefab').flags,[]);
  assert.deepEqual(check('星乃','星乃',true).term,['星乃','星野']);
  assert.equal(review.unsafe(check('森${open(', '森${open(',true).flags),true);
});

test('manual review rejects changed calls or code fences while leaving display text editable', () => {
  const check = review.checker({'星乃':['Hoshino','','lock']});
  assert.deepEqual(check('`星乃`','`Hoshino`').flags,[]);
  assert.deepEqual(review.structure('`星乃`','`Hoshino`'),[]);
  assert.ok(review.unsafe(review.structure('`星乃`','`show("Hoshino")`')));
  const source = '`朝の${actor(`月${x}`)}だ`\n```js\nopen("鍵");\n```';
  const target = source.replace('朝の','清晨的').replace('だ','啊');
  assert.deepEqual(review.structure(source,target),[]);
  for (const bad of [target.replace('月','日'),target.replace('鍵','锁'),target.slice(0,-1)])
    assert.equal(review.unsafe(review.structure(source,bad)),true);
});
