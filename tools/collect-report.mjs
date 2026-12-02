#!/usr/bin/env node
// Explicit local read-only handoff. No scheduling, endpoint writes or installs.
import {spawnSync} from 'node:child_process';
import {realpathSync,statSync,openSync,writeFileSync,closeSync,renameSync,unlinkSync} from 'node:fs';
import {isAbsolute,resolve,join,relative} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {randomUUID} from 'node:crypto';
const root=fileURLToPath(new URL('../',import.meta.url));
const max=16*1024*1024;
function inside(path,dir){const r=relative(dir,path);return r===''||(!r.startsWith('..')&&!isAbsolute(r));}
export function commandFor(id,args){
 if(id==='antislop'&&args.length===1)return ['scan',args[0]];
 if(id==='forgegrid'&&[3,4].includes(args.length))return ['forgegrid',...args];
 if(id==='autopatch'&&args.length===0)return ['autopatch'];
 if(['fedora-doctor','windows-doctor'].includes(id)&&args.length===1)return ['import',id,args[0]];
 if(id==='mac-doctor'&&args.length===0&&process.platform==='darwin')return ['doctor'];
 throw Error('Unsupported provider or argument count; Mac collection must run on macOS');
}
export function collect(id,args,checkout,reportDir){
 if(!isAbsolute(checkout??'')||!isAbsolute(reportDir??''))throw Error('Set absolute ANTISLOP_CHECKOUT and DADLAN_REPORT_DIR');
 const source=realpathSync(checkout),dir=realpathSync(reportDir);
 if(inside(dir,source)||inside(dir,realpathSync(root)))throw Error('Reports must be outside both repositories');
 const stat=statSync(dir);
 if(!stat.isDirectory()||(process.platform!=='win32'&&((stat.mode&0o077)!==0||stat.uid!==process.getuid())))throw Error('Use a private user-owned report directory (0700)');
 const cmd=commandFor(id,args);
 const env=Object.fromEntries(Object.entries(process.env).filter(([k])=>['PATH','PATHEXT','SYSTEMROOT','WINDIR','HOME','USERPROFILE','TEMP','TMP','TMPDIR','LANG','LC_ALL'].includes(k.toUpperCase())));
 const r=spawnSync(process.execPath,[join(source,'tools/suite.mjs'),...cmd],{cwd:process.cwd(),env,encoding:'utf8',timeout:180000,maxBuffer:max,shell:false,windowsHide:true});
 if(r.error||r.status!==0)throw Error('Provider failed; previous receipt retained. Run upstream directly for private details.');
 const value=JSON.parse(r.stdout);
 if(value?.schema_version!==1)throw Error('Unsupported provider schema');
 if(id==='antislop'&&value.kind!=='quality-suite')throw Error('Expected quality suite');
 if(id==='mac-doctor'&&(value.kind!=='local-doctor'||value.results?.system?.platform!=='darwin'))throw Error('Expected Mac baseline');
 if(!['antislop','mac-doctor'].includes(id)&&(value.kind!=='provider-import'||value.provider!==id))throw Error('Wrong provider report');
 const path=join(dir,id+'.json'),tmp=join(dir,'.'+id+'-'+randomUUID()+'.tmp');
 try{const fd=openSync(tmp,'wx',0o600);try{writeFileSync(fd,JSON.stringify(value,null,2)+'\n');}finally{closeSync(fd);}renameSync(tmp,path);}finally{try{unlinkSync(tmp);}catch{}}
 return id+' receipt saved; open DadLAN /systems. No health or patch approval implied.';
}
if(process.argv[1]&&pathToFileURL(resolve(process.argv[1])).href===import.meta.url){
 try{console.log(collect(process.argv[2],process.argv.slice(3),process.env.ANTISLOP_CHECKOUT,process.env.DADLAN_REPORT_DIR));}
 catch(e){console.error(e.message);process.exitCode=2;}
}
