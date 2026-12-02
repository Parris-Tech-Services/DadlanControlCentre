import {test} from 'node:test';import assert from 'node:assert/strict';import {mkdtempSync,mkdirSync,writeFileSync,readFileSync,rmSync,statSync} from 'node:fs';import {join} from 'node:path';import {tmpdir} from 'node:os';import {collect,commandFor} from './collect-report.mjs';
test('fixed read-only command contract',()=>{assert.deepEqual(commandFor('autopatch',[]),['autopatch']);assert.throws(()=>commandFor('patch',[]));assert.throws(()=>commandFor('forgegrid',['host']));assert.deepEqual(commandFor('forgegrid',['https://host','cert.pem','pin','login.txt']),['forgegrid','https://host','cert.pem','pin','login.txt']);});
test('atomic private receipt preserves last valid report on failure',t=>{
 const dir=mkdtempSync(join(tmpdir(),'dadlan-collector-'));t.after(()=>rmSync(dir,{recursive:true,force:true}));
 const src=join(dir,'checkout'),out=join(dir,'reports');mkdirSync(join(src,'tools'),{recursive:true});mkdirSync(out,{mode:0o700});
 const script=join(src,'tools/suite.mjs');
 writeFileSync(script,"console.log(JSON.stringify({schema_version:1,kind:'provider-import',provider:'autopatch',summary:{status:'unverified-import',counts:{pass:1}}}));");
 collect('autopatch',[],src,out);const dest=join(out,'autopatch.json'),previous=readFileSync(dest,'utf8');assert.equal(JSON.parse(previous).provider,'autopatch');if(process.platform!=='win32')assert.equal(statSync(dest).mode&0o777,0o600);
 writeFileSync(script,"process.exit(2)");assert.throws(()=>collect('autopatch',[],src,out));assert.equal(readFileSync(dest,'utf8'),previous);
 writeFileSync(script,"console.log(JSON.stringify({schema_version:1,kind:'provider-import',provider:'forgegrid'}));");assert.throws(()=>collect('autopatch',[],src,out));assert.equal(readFileSync(dest,'utf8'),previous);
});
