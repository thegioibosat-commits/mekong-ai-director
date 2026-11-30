const http=require('http'),fs=require('fs'),path=require('path'),{execFile}=require('child_process');
const {randomUUID,createHash,timingSafeEqual}=require('crypto');
const password=process.env.DIRECTOR_PASSWORD;
if(process.env.RAILWAY_ENVIRONMENT && !password) throw new Error('Thiếu DIRECTOR_PASSWORD');
const root=__dirname,port=process.env.PORT||8080;
const DATA=process.env.DATA_DIR||(fs.existsSync('/data')?'/data/director':path.join(root,'data'));
for(const d of ['', 'files','exports','tmp'])fs.mkdirSync(path.join(DATA,d),{recursive:true});
const stateFile=path.join(DATA,'state.json');
const types={'.html':'text/html; charset=utf-8','.js':'text/javascript','.css':'text/css','.json':'application/json','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.webp':'image/webp','.mp4':'video/mp4','.webm':'video/webm','.mp3':'audio/mpeg','.wav':'audio/wav','.zip':'application/zip'};
function send(res,code,body,type){res.writeHead(code,{'Content-Type':type||'application/json; charset=utf-8'});res.end(typeof body==='string'||Buffer.isBuffer(body)?body:JSON.stringify(body))}
async function readBody(req,limit=200*1024*1024){
  const chunks=[];let size=0;
  for await(const chunk of req){
    size+=chunk.length;
    if(size<=limit)chunks.push(chunk);
  }
  if(size>limit)throw Object.assign(new Error('Tệp quá lớn'),{status:413});
  return Buffer.concat(chunks);
}
function hash(value){return createHash('sha256').update(value).digest()}
const {createHmac}=require('crypto');
const sessionToken=password?createHmac('sha256',password).update('mekong-film-studio-session-v1').digest('hex'):'';
function parseCookies(req){const out={};for(const part of String(req.headers.cookie||'').split(';')){const i=part.indexOf('=');if(i>0)out[part.slice(0,i).trim()]=decodeURIComponent(part.slice(i+1).trim())}return out}
function hasSession(req){if(!password)return true;const t=parseCookies(req).film_session||'';return t.length===sessionToken.length&&timingSafeEqual(Buffer.from(t),Buffer.from(sessionToken))}
function passwordOk(value){if(!password)return true;const a=hash(String(value||'')),b=hash(password);return timingSafeEqual(a,b)}
const loginPage=`<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Đăng nhập MEKONG AI FILM STUDIO</title><style>body{font-family:system-ui,sans-serif;background:#f4f7f5;margin:0;display:flex;min-height:100vh;align-items:center;justify-content:center}form{background:#fff;padding:28px;border-radius:16px;box-shadow:0 8px 30px rgba(0,0,0,.12);width:min(92vw,360px)}h1{font-size:20px;margin:0 0 6px}p{color:#555;font-size:14px}input{width:100%;padding:14px;font-size:17px;border:1px solid #ccc;border-radius:10px;box-sizing:border-box;margin:10px 0}button{width:100%;padding:14px;font-size:17px;border:0;border-radius:10px;background:#177245;color:#fff;font-weight:700}.err{color:#b3261e}</style></head><body><form method="post" action="/login"><h1>MEKONG AI FILM STUDIO</h1><p>Nhập mật khẩu để vào xưởng phim. Phiên đăng nhập được lưu ổn định trên thiết bị này.</p><!--ERR--><input type="password" name="password" placeholder="Mật khẩu" autocomplete="current-password" required><button type="submit">Đăng nhập</button></form></body></html>`;
function mediaFile(url,groups=['files','exports']){
  const parts=decodeURIComponent(String(url)).split('/');
  if(parts[0]!==''||parts[1]!=='files'||!groups.includes(parts[2])||
    !parts.slice(2).every(part=>/^[\w.-]+$/.test(part)&&part!=='.'&&part!=='..')||
    parts.length!==(parts[2]==='exports'?4:5))throw new Error('Đường dẫn tệp không hợp lệ');
  const file=fs.realpathSync(path.join(DATA,...parts.slice(2)));
  if(!file.startsWith(fs.realpathSync(DATA)+path.sep)||!fs.statSync(file).isFile())throw new Error('Không tìm thấy tệp');
  return file;
}
function validState(value){
  return value&&Array.isArray(value.projects)&&value.projects.every(p=>p&&/^[\w-]+$/.test(p.id)&&Array.isArray(p.scenes)&&
    p.scenes.every(scene=>scene&&typeof scene==='object')&&(!p.characters||Array.isArray(p.characters)))&&
    (!value.lib||Array.isArray(value.lib));
}
function atomicWrite(file,data){
  const tmp=file+'.'+randomUUID();
  try{fs.writeFileSync(tmp,data,{mode:0o600});fs.renameSync(tmp,file)}
  finally{fs.rmSync(tmp,{force:true})}
}
function volume(value,fallback){
  return value===undefined||!Number.isFinite(Number(value))?fallback:Math.max(0,Math.min(1,Number(value)));
}
function safeName(s){return String(s||'file').replace(/[^a-zA-Z0-9._-]+/g,'_').slice(0,120)||'file'}
function run(cmd,args,cwd){return new Promise((res,rej)=>{execFile(cmd,args,{maxBuffer:50*1024*1024,timeout:600000,cwd},(e,so,se)=>e?rej(Object.assign(new Error((se||e.message||'').slice(-1200)),{status:422})):res(so))})}
async function probe(file){const o=await run('ffprobe',['-v','error','-protocol_whitelist','file','-format_whitelist','mov,matroska,webm,mpegts,avi,mp3,wav,aac,ogg,flac,image2,png_pipe,jpeg_pipe,webp_pipe,gif','-show_entries','format=duration','-show_entries','stream=codec_type,width,height,duration','-of','json',file]);return JSON.parse(o)}
const GRADE_FILTERS={
  nostalgic_amber:"colorbalance=rs=0.05:gs=0.015:bs=-0.055,eq=saturation=0.92:contrast=1.03",
  vintage35:"colorbalance=rs=0.04:gs=0.01:bs=-0.04,eq=saturation=0.88:contrast=1.05",
  memory_brown:"colorbalance=rs=0.06:gs=0.02:bs=-0.05,eq=saturation=0.9:contrast=1.02",
  earth_brown:"colorbalance=rs=0.03:gs=0.02:bs=-0.03,eq=saturation=0.85:contrast=1.04",
  film80:"colorbalance=rs=0.07:gs=0.01:bs=-0.06,eq=saturation=0.8:contrast=1.06",
  film90:"colorbalance=rs=0.05:gs=0.015:bs=-0.045,eq=saturation=0.9:contrast=1.03",
  iphone:"eq=saturation=1.0:contrast=1.0",
  none:""
};
function clampNum(v,lo,hi,fb){const n=Number(v);return Number.isFinite(n)?Math.max(lo,Math.min(hi,n)):fb}
async function postprocess(body){
  const p=body.project,st=body.settings||{};
  if(!p||!Array.isArray(p.scenes))throw Object.assign(new Error('Dự án không hợp lệ'),{status:400});
  const scenes=p.scenes.filter(s=>s.videoUrl);
  if(!scenes.length)throw Object.assign(new Error('Chưa có video cảnh nào để ghép'),{status:422});
  const dims={'9:16':[1080,1920],'16:9':[1920,1080],'1:1':[1080,1080]}[st.aspect]||[1080,1920];
  const W=dims[0],H=dims[1];
  const fade=[0,0.5,1,1.5,2].includes(+st.fade)?+st.fade:1;
  const grade=GRADE_FILTERS[st.colorGrade]!==undefined?GRADE_FILTERS[st.colorGrade]:GRADE_FILTERS.nostalgic_amber;
  const eq=`eq=brightness=${clampNum(st.brightness,-1,1,0)}:contrast=${clampNum(st.contrast,0,2,1)}:saturation=${clampNum(st.saturation,0,3,1)}`;
  const vfBase=`scale=${W}:${H}:force_original_aspect_ratio=decrease,pad=${W}:${H}:(ow-iw)/2:(oh-ih)/2,setsar=1,${grade?grade+',':''}${eq},fps=30,format=yuv420p`;
  const tmp=fs.mkdtempSync(path.join(DATA,'tmp','job-'));
  try{
  const norm=[];
  for(let i=0;i<scenes.length;i++){
    const src=mediaFile(scenes[i].videoUrl,['files']);
    const info=await probe(src);const hasAudio=(info.streams||[]).some(s=>s.codec_type==='audio');
    const srcDur=parseFloat(info.format.duration)||0;
    const t0=clampNum(scenes[i].trimStart,0,Math.max(0,srcDur-0.3),0);
    const t1raw=Number(scenes[i].trimEnd);const t1=(Number.isFinite(t1raw)&&t1raw>t0)?Math.min(t1raw,srcDur):srcDur;
    const clipDur=Math.max(0.3,t1-t0);
    const svol=clampNum(scenes[i].volume,0,1.5,1);
    const out=path.join(tmp,'n'+i+'.mp4');
    const args=['-y','-filter_threads','1','-protocol_whitelist','file','-format_whitelist','mov,matroska,webm,mpegts,avi,mp3,wav,aac,ogg,flac,image2,png_pipe,jpeg_pipe,webp_pipe,gif','-ss',String(t0),'-i',src];
    if(!hasAudio)args.push('-f','lavfi','-i','anullsrc=channel_layout=stereo:sample_rate=44100');
    args.push('-t',String(clipDur),'-map','0:v:0','-map',hasAudio?'0:a:0':'1:a:0','-vf',vfBase,'-af',`aresample=44100,apad,volume=${svol}`,'-ac','2','-c:v','libx264','-preset','veryfast','-crf','19','-c:a','aac','-b:a','160k','-shortest',out);
    await run('ffmpeg',args);norm.push(out);
  }
  let joined=path.join(tmp,'joined.mp4');
  if(norm.length===1){fs.copyFileSync(norm[0],joined)}
  else{
    const durs=[];for(const f of norm){const inf=await probe(f);durs.push(Number(inf.streams.find(x=>x.codec_type==='video').duration))}
    const args=['-y','-filter_complex_threads','1'];norm.forEach(f=>args.push('-i',f));
    let fc=durs.map((dur,i)=>`[${i}:a]atrim=duration=${dur},asetpts=PTS-STARTPTS[a${i}trim];`).join('');
    let vlab='[0:v]',alab='[a0trim]',off=0;
    if(!fade){
      fc+=norm.map((_,i)=>`[${i}:v][a${i}trim]`).join('')+`concat=n=${norm.length}:v=1:a=1[vout][aout]`;
    }else{
      if(durs.some(d=>d<=fade))throw Object.assign(new Error('Thời lượng mỗi cảnh phải dài hơn phần chồng mờ'),{status:422});
      for(let i=1;i<norm.length;i++){off+=durs[i-1]-fade;const vo=i===norm.length-1?'[vout]':'[v'+i+']',ao=i===norm.length-1?'[aout]':'[a'+i+']';fc+=`${vlab}[${i}:v]xfade=transition=fade:duration=${fade}:offset=${off.toFixed(3)}${vo};${alab}[a${i}trim]acrossfade=d=${fade}${ao};`;vlab=vo;alab=ao}
    }
    args.push('-filter_complex',fc.replace(/;$/,''),'-map','[vout]','-map','[aout]','-c:v','libx264','-preset','veryfast','-crf','19','-c:a','aac','-b:a','160k',joined);
    await run('ffmpeg',args);
  }
  const joinedInfo=await probe(joined);const totalDur=parseFloat(joinedInfo.format.duration)||0;
  const finalOut=path.join(DATA,'exports',safeName(p.id||'project')+'-final.mp4');
  const staged=path.join(tmp,'final.mp4');
  const args=['-y','-filter_complex_threads','1','-i',joined];let idx=1;const extra=[];
  const addAudio=(url,vol,fi,fo)=>{args.push('-protocol_whitelist','file','-format_whitelist','mov,matroska,webm,mpegts,avi,mp3,wav,aac,ogg,flac,image2,png_pipe,jpeg_pipe,webp_pipe,gif','-i',mediaFile(url,['files']));extra.push({i:idx++,vol:volume(vol,0.25),fi:clampNum(fi,0,30,0),fo:clampNum(fo,0,30,0)})};
  if(st.musicUrl)addAudio(st.musicUrl,st.musicVol,st.musicFadeIn,st.musicFadeOut);
  if(st.narrationUrl)addAudio(st.narrationUrl,st.narrVol,st.narrFadeIn,st.narrFadeOut);
  let logoIdx=-1;if(st.logo&&st.logoUrl){args.push('-protocol_whitelist','file','-format_whitelist','mov,matroska,webm,mpegts,avi,mp3,wav,aac,ogg,flac,image2,png_pipe,jpeg_pipe,webp_pipe,gif','-i',mediaFile(st.logoUrl,['files']));logoIdx=idx++}
  let fc='';let vmap='[0:v]';
  if(st.logo){
    const lsize=Math.round(clampNum(st.logoSize,40,600,170));
    const lop=clampNum(st.logoOpacity,0,1,0.55);
    const pos={bl:'24:H-h-24',br:'W-w-24:H-h-24',tl:'24:24',tr:'W-w-24:24',center:'(W-w)/2:(H-h)/2'}[st.logoPos]||'24:H-h-24';
    if(logoIdx>=0){fc+=`[${logoIdx}:v]scale=${lsize}:-1,format=rgba,colorchannelmixer=aa=${lop}[lg];[0:v][lg]overlay=${pos}[vout];`;vmap='[vout]'}
    else{fc+=`[0:v]drawtext=text='Duy Nguyễn':fontsize=30:fontcolor=white@${lop}:x=24:y=H-58[vout];`;vmap='[vout]'}
  }
  const origVol=st.keepAudio===false?0:volume(st.origVol,1);
  fc+=`[0:a]volume=${origVol}[a0];`;const alabels=['[a0]'];
  extra.forEach((e,i)=>{
    let f=`aresample=44100,volume=${e.vol}`;
    if(e.fi>0)f+=`,afade=t=in:st=0:d=${e.fi}`;
    if(e.fo>0&&totalDur>e.fo)f+=`,afade=t=out:st=${(totalDur-e.fo).toFixed(3)}:d=${e.fo}`;
    fc+=`[${e.i}:a]${f}[ax${i}];`;alabels.push('[ax'+i+']');
  });
  fc+=alabels.length>1?`${alabels.join('')}amix=inputs=${alabels.length}:duration=first:dropout_transition=0:normalize=0[aout]`:`[a0]anull[aout]`;
  args.push('-filter_complex',fc,'-map',vmap,'-map','[aout]','-c:v','libx264','-preset','veryfast','-crf','19','-pix_fmt','yuv420p','-c:a','aac','-b:a','160k','-shortest','-movflags','+faststart',staged);
  await run('ffmpeg',args);
  const inf=await probe(staged);const stat=fs.statSync(staged);
  fs.renameSync(staged,finalOut);
  return{url:'/files/exports/'+path.basename(finalOut),size:stat.size,duration:parseFloat(inf.format.duration),width:W,height:H};
  }finally{fs.rmSync(tmp,{recursive:true,force:true})}
}
async function chat(body){
  const {provider,message,context}=body;
  if(!['gemini','chatgpt'].includes(provider))throw Object.assign(new Error('Hãy mở nền tảng để chuyển giao yêu cầu'),{status:400});
  if(typeof message!=='string'||!message.trim()||message.length>20000||
    (context!==undefined&&(typeof context!=='string'||context.length>80000))){
    throw Object.assign(new Error('Yêu cầu trống hoặc vượt giới hạn độ dài'),{status:400});
  }
  const gemini=provider==='gemini';
  const name=gemini?'Gemini':'ChatGPT';
  const key=gemini?process.env.GEMINI_API_KEY:process.env.OPENAI_API_KEY;
  if(!key)throw Object.assign(new Error(name+' API chưa có khóa trên máy chủ'),{status:501});
  const model=process.env.GEMINI_MODEL||'gemini-2.5-flash';
  if(gemini&&!/^[a-zA-Z0-9._-]+$/.test(model))throw new Error('Model Gemini không hợp lệ');
  const endpoint=gemini?
    'https://generativelanguage.googleapis.com/v1beta/models/'+model+':generateContent':
    'https://api.openai.com/v1/chat/completions';
  const headers={'Content-Type':'application/json',...(gemini?{'x-goog-api-key':key}:{Authorization:'Bearer '+key})};
  const payload=gemini?{
    ...(context?{systemInstruction:{parts:[{text:context}]}}:{}),
    contents:[{role:'user',parts:[{text:message}]}],
    generationConfig:{maxOutputTokens:4096}
  }:{
    model:process.env.OPENAI_MODEL||'gpt-4o-mini',store:false,max_completion_tokens:4096,
    messages:[...(context?[{role:'system',content:context}]:[]),{role:'user',content:message}]
  };
  let response;
  try{
    response=await fetch(endpoint,{method:'POST',headers,body:JSON.stringify(payload),signal:AbortSignal.timeout(75000),redirect:'error'});
  }catch{
    throw Object.assign(new Error('Không nhận được phản hồi từ '+name+' API'),{status:502});
  }
  if(!response.ok)throw Object.assign(new Error(name+' API trả mã HTTP '+response.status),{status:502});
  const result=await response.json();
  const text=gemini?(result.candidates?.[0]?.content?.parts||[]).filter(part=>!part.thought).map(part=>part.text||'').join(''):
    result.choices?.[0]?.message?.content;
  if(!text?.trim())throw Object.assign(new Error(name+' không trả về nội dung văn bản'),{status:502});
  return{text};
}
function serveMedia(req,res,file){
  const size=fs.statSync(file).size;
  const headers={'Content-Type':types[path.extname(file).toLowerCase()]||'application/octet-stream','Accept-Ranges':'bytes'};
  if(!/^(image\/|video\/|audio\/)/.test(headers['Content-Type']))headers['Content-Disposition']='attachment';
  let start=0,end=size-1;
  if(req.headers.range){
    const match=/^bytes=(\d*)-(\d*)$/.exec(req.headers.range);
    if(match&&(match[1]||match[2])){
      start=match[1]?Number(match[1]):Math.max(0,size-Number(match[2]));
      end=match[1]&&match[2]?Math.min(end,Number(match[2])):end;
    }
    if(!match||(!match[1]&&!match[2])||start>end){
      res.writeHead(416,{'Content-Range':'bytes */'+size});return res.end();
    }
    headers['Content-Range']=`bytes ${start}-${end}/${size}`;
  }
  headers['Content-Length']=end-start+1;
  res.writeHead(req.headers.range?206:200,headers);
  if(req.method==='HEAD'||!size)return res.end();
  const stream=fs.createReadStream(file,{start,end});
  stream.on('error',()=>res.destroy());
  res.on('close',()=>stream.destroy());
  stream.pipe(res);
}
const server=http.createServer(async(req,res)=>{
  try{
    res.setHeader('Cache-Control','no-store');
    res.setHeader('X-Content-Type-Options','nosniff');
    res.setHeader('Cross-Origin-Resource-Policy','same-origin');
    res.setHeader('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'");
    const _u0=new URL(req.url,'http://x');
    if(_u0.pathname==='/login'&&req.method==='GET'){
      if(hasSession(req)){res.writeHead(302,{Location:'/'});return res.end()}
      return send(res,200,loginPage,types['.html']);
    }
    if(_u0.pathname==='/login'&&req.method==='POST'){
      const body=(await readBody(req,65536)).toString();
      const given=new URLSearchParams(body).get('password')||'';
      if(passwordOk(given)){
        res.writeHead(302,{Location:'/','Set-Cookie':'film_session='+sessionToken+'; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=2592000'});
        return res.end();
      }
      return send(res,401,loginPage.replace('<!--ERR-->','<p class="err">Mật khẩu chưa đúng, thử lại nhé.</p>'),types['.html']);
    }
    if(_u0.pathname==='/logout'){
      res.writeHead(302,{Location:'/login','Set-Cookie':'film_session=; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=0'});
      return res.end();
    }
    if(!hasSession(req)){
      if(_u0.pathname.startsWith('/api/')||_u0.pathname.startsWith('/files/'))return send(res,401,{error:'Cần đăng nhập'});
      res.writeHead(302,{Location:'/login'});return res.end();
    }
    if(!['GET','HEAD'].includes(req.method)&&
      (['cross-site','same-site'].includes(req.headers['sec-fetch-site'])||
      (req.headers.origin&&new URL(req.headers.origin).host!==req.headers.host))){
      return send(res,403,{error:'Yêu cầu phải đến từ trang Director'});
    }
    const u=new URL(req.url,'http://x');const p=u.pathname;
    if(p==='/api/status'){let ff=false;try{await run('ffmpeg',['-version']);ff=true}catch(e){}return send(res,200,{ok:true,version:'2.0',persistent:DATA.startsWith('/data'),ffmpeg:ff,providers:{chatgpt:{api:!!process.env.OPENAI_API_KEY},gemini:{api:!!process.env.GEMINI_API_KEY},muse:{api:false}}})}
    if(p==='/api/state'&&req.method==='GET'){if(fs.existsSync(stateFile))return send(res,200,fs.readFileSync(stateFile,'utf8'));return send(res,200,{state:null})}
    if(p==='/api/state'&&req.method==='PUT'){const b=await readBody(req,30*1024*1024);const state=JSON.parse(b.toString());if(!validState(state))return send(res,400,{error:'Dữ liệu dự án không hợp lệ'});atomicWrite(stateFile,b);return send(res,200,{ok:true})}
    if(p==='/api/upload'&&req.method==='POST'){
      const kind=u.searchParams.get('kind')||'file';
      if(!['image','video','audio','file'].includes(kind))return send(res,400,{error:'Loại tệp không hợp lệ'});
      const name=safeName(u.searchParams.get('name'));
      const body=await readBody(req);
      if(!body.length)return send(res,400,{error:'Tệp trống'});
      const dir=path.join(DATA,'files',kind);fs.mkdirSync(dir,{recursive:true});
      const file=randomUUID()+'-'+name;
      atomicWrite(path.join(dir,file),body);
      return send(res,200,{url:'/files/files/'+kind+'/'+file,name,size:body.length});
    }
    if(p==='/api/postprocess'&&req.method==='POST'){const b=JSON.parse((await readBody(req,5*1024*1024)).toString());return send(res,200,await postprocess(b))}
    if(p==='/api/image'&&req.method==='POST'){
      const b=JSON.parse((await readBody(req,5*1024*1024)).toString());
      const key=process.env.GEMINI_API_KEY;
      if(!key)return send(res,501,{error:'Gemini API chưa có khóa trên máy chủ. Hãy tải ảnh lên hoặc dùng quy trình sao chép yêu cầu.'});
      const prompt=String(b.prompt||'').slice(0,4000);
      if(!prompt)return send(res,400,{error:'Thiếu mô tả ảnh'});
      const model=process.env.GEMINI_IMAGE_MODEL||'gemini-2.5-flash-image';
      let response;
      try{response=await fetch('https://generativelanguage.googleapis.com/v1beta/models/'+model+':generateContent',{method:'POST',headers:{'Content-Type':'application/json','x-goog-api-key':key},body:JSON.stringify({contents:[{parts:[{text:prompt}]}],generationConfig:{responseModalities:['IMAGE']}}),signal:AbortSignal.timeout(120000),redirect:'error'})}catch{return send(res,502,{error:'Không nhận được phản hồi từ Gemini API'})}
      if(!response.ok)return send(res,502,{error:'Gemini API trả mã HTTP '+response.status});
      const result=await response.json();
      const parts=result.candidates?.[0]?.content?.parts||[];
      const img=parts.find(x=>x.inlineData&&x.inlineData.data);
      if(!img)return send(res,502,{error:'Gemini không trả về ảnh'});
      const ext=(img.inlineData.mimeType||'image/png').includes('jpeg')?'jpg':'png';
      const dir=path.join(DATA,'files','image');fs.mkdirSync(dir,{recursive:true});
      const file=randomUUID()+'-ai.'+ext;
      atomicWrite(path.join(dir,file),Buffer.from(img.inlineData.data,'base64'));
      return send(res,200,{url:'/files/files/image/'+file});
    }
    if(p==='/api/chat'&&req.method==='POST'){const b=JSON.parse((await readBody(req,5*1024*1024)).toString());try{return send(res,200,await chat(b))}catch(e){return send(res,e.status||502,{error:e.status?e.message:'Phản hồi API không hợp lệ'})}}
    if(p==='/api/backup'&&req.method==='GET'){
      const zip=path.join(DATA,'tmp','backup-'+randomUUID()+'.zip');
      try{
        const entries=['files','exports'];
        if(fs.existsSync(stateFile))entries.unshift('state.json');
        await run('zip',['-r','-q',zip,...entries],DATA);
        res.writeHead(200,{'Content-Type':'application/zip','Content-Disposition':'attachment; filename="mekong-ai-film-studio-backup.zip"'});
        const stream=fs.createReadStream(zip);
        res.on('close',()=>stream.destroy());
        stream.on('close',()=>fs.rmSync(zip,{force:true}));
        stream.on('error',()=>res.destroy());
        return stream.pipe(res);
      }catch(e){fs.rmSync(zip,{force:true});throw e}
    }
    if(p==='/api/restore'&&req.method==='POST'){
      const body=await readBody(req);
      const staging=fs.mkdtempSync(path.join(DATA,'tmp','restore-'));
      try{
        const zip=path.join(staging,'backup.zip');
        fs.writeFileSync(zip,body);
        const extracted=path.join(staging,'contents');
        await run('python3',[path.join(root,'restore.py'),zip,extracted]);
        const state=path.join(extracted,'state.json');
        if(fs.existsSync(state)&&!validState(JSON.parse(fs.readFileSync(state,'utf8'))))throw new Error('Dữ liệu dự án không hợp lệ');
        for(const group of ['files','exports']){
          const source=path.join(extracted,group);
          if(fs.existsSync(source))fs.cpSync(source,path.join(DATA,group),{recursive:true});
        }
        if(fs.existsSync(state))fs.renameSync(state,stateFile);
        return send(res,200,{ok:true});
      }finally{fs.rmSync(staging,{recursive:true,force:true})}
    }
    if(p.startsWith('/files/')&&['GET','HEAD'].includes(req.method)){
      let file;
      try{file=mediaFile(p)}catch{return send(res,404,{error:'Không tìm thấy tệp'})}
      return serveMedia(req,res,file);
    }
    if((p==='/'||p==='/index.html')&&req.method==='GET')return send(res,200,fs.readFileSync(path.join(root,'index.html')),types['.html']);
    return send(res,404,{error:'Không tìm thấy'});
  }catch(e){
    const status=e.status||(e instanceof SyntaxError?400:500);
    console.error('Director request failed:',e.name,status,String(e.message||'').slice(-1500));
    send(res,status,{error:status===500?'Không xử lý được yêu cầu. Kiểm tra tệp và thông số rồi thử lại.':(status===400?'Dữ liệu không hợp lệ':e.message)});
  }
});
server.listen(port,password?'0.0.0.0':'127.0.0.1',()=>console.log('MEKONG AI FILM STUDIO on '+port+' data '+DATA));
