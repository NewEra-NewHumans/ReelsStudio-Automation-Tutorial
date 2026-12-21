const clamp=x=>Math.min(1,Math.max(0,x));
export function readCues(input,id){
 const seconds=v=>v.replace(',','.').split(':').reduce((a,b)=>a*60+Number(b),0);
 const list=input.replace(/^\uFEFF/,'').replace(/\r/g,'').trim().split(/\n[ \t]*\n+/).map((block,i)=>{
  const lines=block.split('\n').map(x=>x.trim()).filter(Boolean);
  if(/^\d+$/.test(lines[0]))lines.shift();
  const match=lines.shift()?.match(/^(\d+:\d+:\d+[.,]\d+)\s*-->\s*(\d+:\d+:\d+[.,]\d+)/);
  if(!match||!lines.length)throw Error('Invalid SRT '+(i+1));
  const start=seconds(match[1]),end=seconds(match[2]);
  if(!(end>start))throw Error('Check timing '+(i+1));
  return {start,end,lines};
 });
 for(let i=0;i<list.length;i++){
  const z=list[i],prior=list[i-1],v=z.lines;
  if(id==='S-993'){z.rows=[v.join(' ')];continue}
  if(id==='S-989'){z.rows=[v.join(' ')];continue}
  if(v.length>=2){z.rows=[v[0],v.slice(1).join(' ')];continue}
  if(prior&&z.start-prior.end<=.35&&prior.lines.length===1){
   z.rows=id==='S-990'?[v[0],prior.lines[0]]:[prior.lines[0],v[0]];continue;
  }
  const words=v[0].split(/\s+/);
  if(words.length<2){z.rows=[v[0],''];continue}
  let j=Math.ceil(words.length/2);
  if(id==='S-991'&&words.some(w=>w.startsWith('(')))j=Math.max(1,words.findIndex(w=>w.startsWith('(')));
  z.rows=[words.slice(0,j).join(' '),words.slice(j).join(' ')];
 }
 return list;
}
function mark(c,symbol,x,y,alpha){
 c.save();c.translate(x,y);c.rotate(.14);c.globalAlpha=alpha*.39;
 c.strokeStyle=c.fillStyle='#FFF4DF';c.lineWidth=94;c.lineCap='butt';c.lineJoin='round';
 c.beginPath();
 if(symbol==='?'){c.moveTo(-178,-130);c.bezierCurveTo(-124,-355,197,-327,160,-132);c.bezierCurveTo(138,-35,-10,-35,-11,130)}
 else {c.moveTo(-8,-297);c.lineTo(-8,130)}
 c.stroke();c.beginPath();c.arc(-10,237,53,0,7);c.fill();c.restore()
}
function yawn(c,x,y,size){
 c.save();c.translate(x,y);c.scale(size/100,size/100);
 const disk=(x,y,r,col)=>{c.beginPath();c.arc(x,y,r,0,7);c.fillStyle=col;c.fill()};
 const g=c.createRadialGradient(-16,-24,5,0,0,49);
 g.addColorStop(0,'#FFF6A2');g.addColorStop(.7,'#FFD637');g.addColorStop(1,'#ED8B10');
 disk(0,0,48,g);c.lineWidth=5;c.strokeStyle='#4C240B';c.lineCap='round';
 for(const a of [-18,18]){c.beginPath();c.moveTo(a-9,-9);c.quadraticCurveTo(a,-18,a+9,-9);c.stroke()}
 disk(0,15,16,'#572006');
 c.rotate(-.62);disk(-5,31,17,'#FFB72D');
 for(let i=0;i<4;i++){
  c.strokeStyle='#AC590F';c.lineWidth=9;c.beginPath();c.moveTo(-10,14+i*7);c.lineTo(18-i*2,14+i*7);c.stroke();
  c.strokeStyle='#FFD54E';c.lineWidth=6;c.stroke()
 }
 c.restore()
}
export function drawStyle(c,s,id,cues,i,t,W,H,opts={}){
 c.save();
 if(!opts?.greenClean&&Number(s.kinetic_background_dim)>0){
  c.fillStyle='rgba(0,0,0,'+s.kinetic_background_dim+')';c.fillRect(0,0,W,H);
 }
 const z=cues[i];if(!z){c.restore();return}
 const X=s.pos_x*W,Y=s.pos_y*H,fs=s.fontsize;
 const u=clamp((t-z.start)/Math.min(.19,(z.end-z.start)*.45)),p=1-(1-u)**3;
 const end=clamp((z.end-t)/.1),width=W*s.wrap_width_percent/100;
 const font=n=>n+'px "'+s.font_family+'","Series Punctuation"';
 function measure(str,size,max){
  const icon=id==='S-992'&&str.includes('🥱');str=str.replace('🥱','').trim();
  c.font=font(size);
  size*=Math.min(1,max/(c.measureText(str).width+(icon?size*1.22:0)));
  c.font=font(size);const m=c.measureText(str);
  const {actualBoundingBoxAscent:A,actualBoundingBoxDescent:B}=m;
  return {str,size,h:Math.max(A+B,icon?size:0),dy:(A-B)/2,w:m.width,icon};
 }
 function line(r,x,y,col,alpha,scale=1){
  c.save();c.translate(x,y);c.scale(scale,scale);c.font=font(r.size);c.textAlign='center';c.textBaseline='alphabetic';
  c.globalAlpha=alpha*end;c.fillStyle=col;c.shadowColor='rgba(28,7,1,.95)';c.shadowBlur=21;c.shadowOffsetX=5;c.shadowOffsetY=9;
  for(let j=0;j<2;j++)c.fillText(r.str,r.icon?-r.size*.59:0,r.dy);
  c.shadowColor='transparent';if(r.icon)yawn(c,r.w/2,0,r.size*1.06);c.restore()
 }
 const zoom=.82+.18*p+.04*Math.sin(Math.PI*u);
 if(id==='S-993'){
  line(measure(z.rows[0],fs,width),X,Y,'#FFFFFF',clamp((t-z.start)/.1));
 }else if(id==='S-989'){
  const str=z.rows[0],m=str.match(/[?？!！]+(?=[။”’"')\s]*$)/u);
  if(m)mark(c,'?？'.includes(m[0].at(-1))?'?':'!',X+246,Y-50,p*end);
  line(measure(str,fs,width),X,Y-18*(1-p),s.color_text,p,zoom)
 }else{
  const a=id==='S-990',b=id==='S-991';
  const hasSecond=Boolean(String(z.rows[1]||'').trim());
  const top=measure(z.rows[0],fs*(a?1.2:b?.94:.93),width*(a?1:b?.95:.87));
  if(!hasSecond){
   line(top,X+(a||b?0:W*.085),Y-18*(1-p),a||b?s.color_high:'#FFF4C7',p,zoom);
  }else{
   const low=measure(z.rows[1],fs*(a?.72:b?.64:.98),width*(a?.84:b?.78:1));
   const gap=Math.max(21,s.line_spacing*1.5);
   const y1=Y-(low.h+gap)/2,y2=Y+(top.h+gap)/2;
   line(top,X+(a||b?0:W*.085),y1-18*(1-p),a||b?s.color_high:'#FFF4C7',p,zoom);
   line(low,X,y2-18*(1-p),a||b?s.color_text:'#FFEE90',Math.sqrt(p),.94+.06*p)
  }
 }
 c.restore()
}
