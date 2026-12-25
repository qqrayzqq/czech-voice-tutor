import {readFileSync as read, writeFileSync as write, mkdirSync} from 'node:fs';
import {resolve,relative} from 'node:path';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
import {rolldown} from 'rolldown';
const source = resolve('src/czech_tutor/api/static');
const out = resolve('build/bundle');
mkdirSync(out,{recursive:true,mode:0o700});
const hash = data => createHash('sha256').update(data).digest('hex');
const original = read(source+'/profile.html','utf8');
const inputs = {};
function track(path) {
  const name=relative(source,path);
  assert.match(name,/^(?:assets\/)?[a-z0-9-]+\.(?:mjs|js|css)$/);
  const bytes=read(path);
  inputs[name]=hash(bytes);
  return bytes.toString();
}
const manifest = {original:hash(original),inputs,files:{}};
function save(data,ext) {
  const digest=hash(data);
  const name='profile-'+digest.slice(0,16)+'.'+ext;
  write(out+'/'+name,data);
  manifest.files[name]=digest;
  return './'+name;
}
const cssLinks=[...original.matchAll(/  <link rel="stylesheet" href="\.\/([a-z-]+\.css)">\n/g)];
assert.equal(cssLinks.length,8);
const css=cssLinks.map(m=>track(source+'/'+m[1])).join('\n')
  .replace('@import url("./typography.css");',()=>track(source+'/typography.css'))+'\n'+track(source+'/dialogue.css');
assert.ok(!css.includes('@import'));
const style=save(css,'css');
const bundle=await rolldown({input:source+'/profile.js',platform:'browser',onLog(level,log){throw Error(log.message)},
  plugins:[{name:'checked-source',load(path){
    let code=track(path);
    if(path===source+'/dialogue.mjs'){
      const link="  const link = el('link', '');\n  link.rel = 'stylesheet';\n  link.href = './dialogue.css';\n  document.head.append(link);";
      assert.ok(code.includes(link));
      code=code.replace(link,'');
    }
    return code;
  }}]});
const {output}=await bundle.generate({format:'esm',codeSplitting:false,minify:true,sourcemap:false});
await bundle.close();
assert.equal(output.length,1);
assert.deepEqual(output[0].imports,[]);
assert.deepEqual(output[0].dynamicImports,[]);
const script=save(output[0].code,'mjs');
const html=original.replaceAll(/  <link rel="stylesheet" href="\.\/[a-z-]+\.css">\n/g,'')
 .replace('  <script src="https://telegram.org/', '  <link rel="stylesheet" href="'+style+'">\n  <link rel="modulepreload" href="'+script+'">\n  <script src="https://telegram.org/')
 .replace('src="./profile.js"', 'src="'+script+'"');
assert.ok(html.includes('type="module" src="'+script+'"') && html.includes('href="'+style+'"'));
assert.equal(original.slice(original.indexOf('<body')),html.slice(html.indexOf('<body')));
write(out+'/profile.html',html);
manifest.updated=hash(html);
manifest.inputs=Object.fromEntries(Object.entries(inputs).sort());
write(out+'/manifest.json',JSON.stringify(manifest,null,2)+'\n');
console.log(Object.keys(inputs).length,'inputs',Object.keys(manifest.files));
