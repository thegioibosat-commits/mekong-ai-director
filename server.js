const http=require('http'),fs=require('fs'),path=require('path'),{spawn,execFile}=require('child_process');
const root=__dirname,port=process.env.PORT||8080;
const DATA=process.env.DATA_DIR||(fs.existsSync('/data')?'/data/director':path.join(root,'data'));
for(const d of ['', 'files','exports','tmp'])fs.mkdirSync(path.join(DATA,d),{recursive:true});
const stateFile=path.join(DATA,'state.json');
const types={'.html':'text/html; charset=utf-8','.js':'text/javascript','.css':'text/css','.json':'application/json','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.webp':'image/webp','.mp4':'video/mp4','.webm':'video/webm','.mp3':'audio/mpeg','.wav':'audio/wav','.zip':'application/zip'};
function send(res,code,body,type){res.writeHead(code,{'Content-Type':type||'application/json; charset=utf-8'});res.end(typeof body==='string'||Buffer.isBuffer(body)?body:JSON.stringify(body))}
function readBody(req,limit){return new Promise((res,rej)=>{const ch=[];let n=0;req.on('data',c=>{n+=c.length;if(n>(limit||200*1024*1024))rej(new Error('Tệp quá lớn'));ch.push(c)});req.on('end',()=>res(Buffer.concat(ch)));req.on('error',rej)})}
function safeName(s){return String(s||'file').replace(/[^a-zA-Z0-9._-]+/g,'_').slice(0,120)||'file'}
function run(cmd,args){return new Promise((res,rej)=>{execFile(cmd,args,{maxBuffer:50*1024*1024},(e,so,se)=>e?rej(new Error((se||e.message||'').slice(-2000))):res(so))})}
async function probe(file){const o=await run('ffprobe',['-v','error','-show_entries','format=duration','-show_entries','stream=codec_type,width,height','-of','json',file]);return JSON.parse(o)}
async function postprocess(body){
  const p=body.project,st=body.settings||{};
  const scenes=(p.scenes||[]).filter(s=>s.videoUrl);
  if(!scenes.length)throw new Error('Chưa có video cảnh nào để ghép');
  const tmp=path.join(DATA,'tmp','job'+Date.now());fs.mkdirSync(tmp,{recursive:true});
  const fade=[0,0.5,1].includes(+st.fade)?+st.fade:0.5;
  const norm=[];
  for(let i=0;i<scenes.length;i++){
    const src=path.join(DATA,decodeURIComponent(scenes[i].videoUrl.replace(/^\/files\//,'')));
    if(!fs.existsSync(src))throw new Error('Thiếu tệp video cảnh '+(i+1));
    const info=await probe(src);const hasAudio=(info.streams||[]).some(s=>s.codec_type==='audio');
    const out=path.join(tmp,'n'+i+'.mp4');
    const args=['-y','-i',src];
    if(!hasAudio)args.push('-f','lavfi','-i','anullsrc=channel_layout=stereo:sample_rate=44100');
    args.push('-vf','scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p','-af','aresample=44100,pan=stereo|c0=c0|c1=c0','-c:v','libx264','-preset','veryfast','-crf','18','-c:a','aac','-b:a','160k','-shortest',out);
    await run('ffmpeg',args);norm.push(out);
  }
  let joined=path.join(tmp,'joined.mp4');
  if(norm.length===1){fs.copyFileSync(norm[0],joined)}
  else{
    const durs=[];for(const f of norm){const inf=await probe(f);durs.push(parseFloat(inf.format.duration))}
    const args=['-y'];norm.forEach(f=>args.push('-i',f));
    let fc='',vlab='[0:v]',alab='[0:a]',off=0;
    for(let i=1;i<norm.length;i++){off+=durs[i-1]-fade;const vo=i===norm.length-1?'[vout]':'[v'+i+']',ao=i===norm.length-1?'[aout]':'[a'+i+']';fc+=`${vlab}[${i}:v]xfade=transition=fade:duration=${fade}:offset=${off.toFixed(3)}${vo};${alab}[${i}:a]acrossfade=d=${fade}${ao};`;vlab=vo;alab=ao}
    args.push('-filter_complex',fc.replace(/;$/,''),'-map','[vout]','-map','[aout]','-c:v','libx264','-preset','veryfast','-crf','18','-c:a','aac','-b:a','160k',joined);
    await run('ffmpeg',args);
  }
  const finalOut=path.join(DATA,'exports',safeName(p.id||'project')+'-final.mp4');
  const args=['-y','-i',joined];let idx=1;const extra=[];
  if(st.musicUrl){args.push('-i',path.join(DATA,decodeURIComponent(st.musicUrl.replace(/^\/files\//,''))));extra.push({i:idx++,vol:+st.musicVol||0.25})}
  if(st.narrationUrl){args.push('-i',path.join(DATA,decodeURIComponent(st.narrationUrl.replace(/^\/files\//,''))));extra.push({i:idx++,vol:+st.narrVol||1})}
  let logoIdx=-1;if(st.logo&&st.logoUrl){args.push('-i',path.join(DATA,decodeURIComponent(st.logoUrl.replace(/^\/files\//,''))));logoIdx=idx++}
  let fc='';let vmap='[0:v]';
  if(st.logo){if(logoIdx>=0){fc+=`[${logoIdx}:v]scale=170:-1,format=rgba,colorchannelmixer=aa=0.55[lg];[0:v][lg]overlay=24:H-h-24[vout];`;vmap='[vout]'}else{fc+=`[0:v]drawtext=text='Duy Nguyễn':fontsize=30:fontcolor=white@0.55:x=24:y=H-58[vout];`;vmap='[vout]'}}
  const origVol=st.keepAudio===false?0:(+st.origVol||1);
  fc+=`[0:a]volume=${origVol}[a0];`;const alabels=['[a0]'];
  extra.forEach((e,i)=>{fc+=`[${e.i}:a]aresample=44100,volume=${e.vol}[ax${i}];`;alabels.push('[ax'+i+']')});
  fc+=alabels.length>1?`${alabels.join('')}amix=inputs=${alabels.length}:duration=first:dropout_transition=0[aout]`:`[a0]anull[aout]`;
  args.push('-filter_complex',fc,'-map',vmap,'-map','[aout]','-c:v','libx264','-preset','veryfast','-crf','18','-pix_fmt','yuv420p','-c:a','aac','-b:a','160k','-movflags','+faststart',finalOut);
  await run('ffmpeg',args);
  const inf=await probe(finalOut);const stat=fs.statSync(finalOut);
  return{url:'/files/exports/'+path.basename(finalOut),size:stat.size,duration:parseFloat(inf.format.duration),width:1080,height:1920};
}
async function chat(body){
  const provider=body.provider,msg=String(body.message||'');const ctx=String(body.context||'');
  if(provider==='gemini'){
    const key=process.env.GEMINI_API_KEY;if(!key)throw Object.assign(new Error('Gemini API chưa được cấu hình khóa trên máy chủ'),{code:501});
    const r=await fetch('https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent',{method:'POST',headers:{'Content-Type':'application/json','x-goog-api-key':key},body:JSON.stringify({contents:[{parts:[{text:ctx+'\n\n'+msg}]}]})});
    const j=await r.json();if(!r.ok)throw new Error('Gemini API lỗi HTTP '+r.status);
    return{text:(j.candidates?.[0]?.content?.parts||[]).map(x=>x.text||'').join('')};
  }
  if(provider==='chatgpt'){
    const key=process.env.OPENAI_API_KEY;if(!key)throw Object.assign(new Error('ChatGPT API chưa được cấu hình khóa trên máy chủ'),{code:501});
    const r=await fetch('https://api.openai.com/v1/chat/completions',{method:'POST',headers:{'Content-Type':'application/json','Authorization':'Bearer '+key},body:JSON.stringify({model:process.env.OPENAI_MODEL||'gpt-4o-mini',messages:[{role:'system',content:ctx},{role:'user',content:msg}]})});
    const j=await r.json();if(!r.ok)throw new Error('ChatGPT API lỗi HTTP '+r.status);
    return{text:j.choices?.[0]?.message?.content||''};
  }
  throw Object.assign(new Error('Muse dùng cơ chế chuyển giao qua ứng dụng Muse, chưa có API trực tiếp trong tool'),{code:501});
}
const server=http.createServer(async(req,res)=>{
  try{
    const u=new URL(req.url,'http://x');const p=u.pathname;
    if(p==='/api/status'){let ff=false;try{await run('ffmpeg',['-version']);ff=true}catch(e){}return send(res,200,{ok:true,version:'1.0',persistent:DATA.startsWith('/data'),ffmpeg:ff,providers:{chatgpt:{api:!!process.env.OPENAI_API_KEY},gemini:{api:!!process.env.GEMINI_API_KEY},muse:{api:false}}})}
    if(p==='/api/state'&&req.method==='GET'){if(fs.existsSync(stateFile))return send(res,200,fs.readFileSync(stateFile,'utf8'));return send(res,200,{state:null})}
    if(p==='/api/state'&&req.method==='PUT'){const b=await readBody(req,30*1024*1024);JSON.parse(b.toString());fs.writeFileSync(stateFile,b);return send(res,200,{ok:true})}
    if(p==='/api/upload'&&req.method==='POST'){const kind=safeName(u.searchParams.get('kind')||'file');const name=safeName(u.searchParams.get('name')||'file');const dir=path.join(DATA,'files',kind);fs.mkdirSync(dir,{recursive:true});const fn=Date.now()+'-'+name;const b=await readBody(req);fs.writeFileSync(path.join(dir,fn),b);return send(res,200,{url:'/files/files/'+kind+'/'+fn,name,size:b.length})}
    if(p==='/api/postprocess'&&req.method==='POST'){const b=JSON.parse((await readBody(req,5*1024*1024)).toString());return send(res,200,await postprocess(b))}
    if(p==='/api/chat'&&req.method==='POST'){const b=JSON.parse((await readBody(req,5*1024*1024)).toString());try{return send(res,200,await chat(b))}catch(e){return send(res,e.code||500,{error:e.message})}}
    if(p==='/api/backup'&&req.method==='GET'){const zip=path.join(DATA,'tmp','backup-'+Date.now()+'.zip');await new Promise((res2,rej)=>{execFile('zip',['-r','-q',zip,'state.json','files','exports'],{cwd:DATA},e=>e?rej(new Error('Không tạo được bản sao lưu')):res2())});res.writeHead(200,{'Content-Type':'application/zip','Content-Disposition':'attachment; filename="mekong-ai-director-backup.zip"'});return fs.createReadStream(zip).pipe(res)}
    if(p==='/api/restore'&&req.method==='POST'){const b=await readBody(req);const zip=path.join(DATA,'tmp','restore.zip');fs.writeFileSync(zip,b);await run('unzip',['-o','-q',zip,'-d',DATA]);return send(res,200,{ok:true})}
    if(p.startsWith('/files/')){const f=path.join(DATA,decodeURIComponent(p.replace(/^\/files\//,'')));if(!f.startsWith(DATA)||!fs.existsSync(f))return send(res,404,{error:'Không tìm thấy tệp'});res.writeHead(200,{'Content-Type':types[path.extname(f).toLowerCase()]||'application/octet-stream'});return fs.createReadStream(f).pipe(res)}
    const f=p==='/'?path.join(root,'index.html'):path.join(root,decodeURIComponent(p));
    if(!f.startsWith(root)||!fs.existsSync(f)||fs.statSync(f).isDirectory())return send(res,404,{error:'Không tìm thấy'});
    res.writeHead(200,{'Content-Type':types[path.extname(f)]||'application/octet-stream'});fs.createReadStream(f).pipe(res);
  }catch(e){send(res,500,{error:e.message||'Lỗi máy chủ'})}
});
server.listen(port,()=>console.log('Mekong AI Director V1.0 on '+port+' data '+DATA));
