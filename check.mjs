import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
const read=name=>JSON.parse(readFileSync(new URL(name,import.meta.url),'utf8'));
const desc=read('subscription.json').plugins[0];
const {manifest,files}=read('packages/aptv.idjplugin');
for(const k of ['id','version','type','name','adult']) assert.equal(desc[k],manifest[k]);
const js=files[manifest.entry];
assert.equal(manifest.integrity.files[manifest.entry],'sha256-'+createHash('sha256').update(js).digest('base64'));
const {default:plugin}=await import('data:text/javascript;base64,'+Buffer.from(js).toString('base64'));
const ids=new Set();
const home=await plugin.home();
for(const g of home.categories) {
  let page=1;
  for(;;) {
    const data=await plugin.category({id:g.id,page:page++});
    assert(data.items.length>0);
    for(const c of data.items){
      assert(!ids.has(c.id));
      ids.add(c.id);
      const detail=await plugin.detail({id:c.id});
      assert.equal(detail.title,c.title);
      assert.equal(c.remarks,g.name);
      const stream=(await plugin.play({episodeId:detail.lines[0].episodes[0].id})).streams[0];
      assert.equal(stream.format,'hls');
      assert.equal(new URL(stream.url).protocol,'https:');
    }
    if(!data.hasMore)break;
  }
}
assert((await plugin.search({keyword:home.items[0].title,page:1})).items.length);
console.log('OK',manifest.version,home.categories.length,ids.size);
