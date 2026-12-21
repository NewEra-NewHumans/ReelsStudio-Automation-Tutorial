// Static spatial dithering avoids moving grain between frames.
let cache;
function softLight(create,R,color){
 const key=R+color;
 if(cache?.key===key)return cache.canvas;
 const n=2*R,canvas=create(n,n),ctx=canvas.getContext('2d');
 const im=ctx.createImageData(n,n),data=im.data,rgb=parseInt(color.slice(1),16);
 for(let y=0,k=0;y<n;y++)for(let x=0;x<n;x++,k+=4){
  const u=((x-R+.5)**2+(y-R+.5)**2)/(R*R);
  if(u>=1)continue;
  const strength=(.25*Math.exp(-39*u)+.46*Math.exp(-9*u)+.21*Math.exp(-3*u))*(1-u*u)**2;
  const z=52.982*( (x*.06711056+y*.00583715)%1 );
  data[k]=rgb>>16;data[k+1]=(rgb>>8)&255;data[k+2]=rgb&255;
  data[k+3]=Math.floor(strength*255+z%1);
 }
 ctx.putImageData(im,0,0);cache={key,canvas};return canvas;
}
export function goldFrame(c,s,seg,t,W,H,createCanvas,opts={}){
 const clamp=x=>Math.min(1,Math.max(0,x));
 c.save();
 if(!opts?.greenClean&&Number(s.kinetic_background_dim)>0){
  c.fillStyle='rgba(0,0,0,'+s.kinetic_background_dim+')';c.fillRect(0,0,W,H);
 }
 if(!seg){c.restore();return}
 const parts=String(seg.display_text||seg.text||'').trim().split(/\s+/u).filter(Boolean);
 if(!parts.length){c.restore();return}
 const dt=(seg.end-seg.start)/parts.length;
 if(!(dt>0)){c.restore();return}
 const k=Math.max(0,Math.min(parts.length-1,Math.floor((t-seg.start)/dt))),i=k%3;
 const words=parts.slice(k-i,k-i+3);
 const a=clamp((t-seg.start-k*dt)/Math.min(dt*.5,s.kinetic_pop_duration));
 const fade=clamp((seg.start+dt*(k-i+words.length)-t)/Math.min(.1,dt*.25));
 const X=s.pos_x<=1?s.pos_x*W:s.pos_x,Y=s.pos_y<=1?s.pos_y*H:s.pos_y;
 const pad=s.fontsize*s.kinetic_line_gap;
 let total=0;
 const rows=words.map((word,j)=>{
  let size=s.fontsize*(j===words.length-1?s.kinetic_scale_max:j?1:s.kinetic_scale_min);
  const font=()=> '700 '+size+'px "'+s.font_family+'"';
  c.font=font();size*=Math.min(1,W*s.wrap_width_percent/100/Math.max(1,c.measureText(word).width));
  c.font=font();const m=c.measureText(word),height=m.actualBoundingBoxAscent+m.actualBoundingBoxDescent;
  const y=total+height/2;total+=height+pad;
  const age=i-j,old=s.kinetic_old_glow_opacity;
  const glow=age===0?a:age===1?1-(1-old)*a:old*(1-.6*a);
  return {word,font:font(),y,width:m.width,base:m.actualBoundingBoxAscent-height/2,glow,opacity:age?1:a};
 }).slice(0,i+1);
 const top=Y-(total-pad)/2;
 const radius=Math.round(s.kinetic_glow_blur*3.8);
 const glow=softLight(createCanvas,radius,s.kinetic_glow_color);
 for(const r of rows){
  c.save();c.globalAlpha=r.glow*fade;
  c.drawImage(glow,X-radius,Math.round(top+r.y)-radius);
  c.restore();
 }
 c.textAlign='center';c.textBaseline='alphabetic';
 for(const r of rows){
  c.font=r.font;c.fillStyle=s.color_text;c.shadowColor=s.kinetic_glow_color;
  c.globalAlpha=fade*r.opacity;c.shadowBlur=26*r.glow;c.fillText(r.word,X,top+r.y+r.base);
 }
 c.restore();
}
