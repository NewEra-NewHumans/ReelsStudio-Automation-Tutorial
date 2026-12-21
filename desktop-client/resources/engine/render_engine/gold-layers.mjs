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
export function goldFrame(c,s,seg,t,W,H,createCanvas,prev,next,opts={}){
 const clamp=x=>Math.min(1,Math.max(0,x));
 c.save();
 if(!opts?.greenClean&&Number(s.kinetic_background_dim)>0){
  c.fillStyle='rgba(0,0,0,'+s.kinetic_background_dim+')';c.fillRect(0,0,W,H);
 }
 if(!seg){c.restore();return}
 const text=z=>String(z?.display_text||z?.text||'').trim().replace(/\s+/gu,' ');
 const gap=seg.start-prev?.end;
 const hasPrev=!!text(prev)&&gap<=.35;
 const u=clamp((t-seg.start)/Math.min(s.kinetic_pop_duration,(seg.end-seg.start)*.4));
 const a=1-(1-u)**3;
 const end=next&&next.start-seg.end<=.35?1:clamp((seg.end-t)/.12);
 const x=s.pos_x*W,y=s.pos_y*H;
 const radius=Math.round(s.kinetic_glow_blur*3.8);
 c.globalAlpha=s.kinetic_spotlight_opacity*end;
 c.drawImage(softLight(createCanvas,radius,s.kinetic_glow_color),x-radius,y-radius);
 c.textAlign='center';c.textBaseline='alphabetic';c.lineJoin='round';
 function line(str,offset,scale,opacity,old){
  if(!str)return;
  const font=n=>'700 '+n+'px "'+s.font_family+'"';
  c.font=font(s.fontsize);
  const size=s.fontsize*Math.min(1,W*s.wrap_width_percent/100/Math.max(1,c.measureText(str).width))*scale;
  c.font=font(size);const m=c.measureText(str);
  const baseline=y+offset+(m.actualBoundingBoxAscent-m.actualBoundingBoxDescent)/2;
  c.globalAlpha=opacity*end;c.fillStyle=old?s.color_text:s.color_high;
  c.shadowColor='rgba(28,7,1,0.95)';c.shadowBlur=old?12:21;c.shadowOffsetX=5;c.shadowOffsetY=9;
  if(!old)c.fillText(str,x,baseline);
  c.fillText(str,x,baseline);
 }
 if(hasPrev)line(text(prev),s.fontsize*.64*a,1-.12*a,1-(1-s.kinetic_old_word_opacity)*a,true);
 line(text(seg),-18*(1-a),.82+.18*a+.04*Math.sin(Math.PI*u),a,false);
 c.restore();
}
