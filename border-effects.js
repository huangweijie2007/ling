/* Small transparent canvases keep glows local to the selected control and its stacking context. */
(() => {
  "use strict";
  const effects = {
    spectrum: ["多色渐变流光", "一道细虹沿边缘缓缓旋转"],
    soft: ["淡出柔光", "冰蓝轮廓在呼吸间隐入背景"],
    particles: ["粒子流光 · 消散", "细小星屑沿框游走，向外飘散"],
    nebula: ["星云流光", "青紫色雾光流动，星尘若隐若现"],
    neon: ["局部霓虹描边", "几段彩光在暗边上交替点亮"],
    orbit: ["双点环绕", "两点相隔半圈，沿边框顺时针运行"]
  };
  const selected = ':is(button,[role="button"]):is(.is-active,.is-selected,.is-filter,[aria-pressed="true"],[aria-selected="true"]):not(.border-choice,.nav-item)';
  const calendars = ':is(.study-checkin-panel,.exercise-checkin-panel,.reading-checkin-panel)';
  const selector = calendars + ',' + selected + ',[data-border-preview],.nav:has(> .nav-item.is-active) > .nav-indicator';
  const pad = 9, tau = Math.PI * 2;

  // Distance along four straight runs and four quarter circles, starting at the top left.
  function perimeter(w, h, r) {
    const x = w - 2*r, y = h - 2*r, arc = r*Math.PI/2;
    const length = 2*(x+y) + 4*arc;
    const path = new Path2D();
    path.roundRect(0,0,w,h,r);
    return { length, path, at(f) {
      let d = ((f % 1 + 1) % 1)*length;
      for (let side = 0; side < 4; side++) {
        const horizontal = side % 2 === 0, run = horizontal ? x : y;
        if (d < run) {
          if (side === 0) return [r+d, 0, 0, -1];
          if (side === 1) return [w, r+d, 1, 0];
          if (side === 2) return [w-r-d, h, 0, 1];
          return [0, h-r-d, -1, 0];
        }
        d -= run;
        if (d <= arc) {
          const angle = (side-1)*Math.PI/2 + d/r;
          const nx = Math.cos(angle), ny = Math.sin(angle);
          return [(side < 2 ? w-r : r)+r*nx, (side===1 || side===2 ? h-r : r)+r*ny,nx,ny];
        }
        d -= arc;
      }
      return [r,0,0,-1];
    }};
  }
  function cutPerimeter(w,h,cut) {
    const points=[[cut,0],[w,0],[w,h-cut],[w-cut,h],[0,h],[0,cut]];
    const path=new Path2D();
    path.moveTo(...points[0]);
    let length=0;
    const segments=points.map(([x,y],i)=>{
      const [endX,endY]=points[(i+1)%points.length];
      const dx=endX-x,dy=endY-y,run=Math.hypot(dx,dy);
      path.lineTo(endX,endY);
      length+=run;
      return {x,y,ux:dx/run,uy:dy/run,end:length,run};
    });
    path.closePath();
    return {length,path,at(f){
      const d=((f%1+1)%1)*length;
      const s=segments.find(s=>d<=s.end)||segments[0];
      const along=d-(s.end-s.run);
      // On a clipped indicator, let dust dissipate toward the visible side.
      return [s.x+along*s.ux,s.y+along*s.uy,-s.uy,s.ux];
    }};
  }
  function paint(entry, id, time) {
    const {ctx:g, w, h, route, accent, dpr} = entry;
    if (!route) return;
    g.setTransform(dpr,0,0,dpr,0,0);
    g.clearRect(0,0,w+2*pad,h+2*pad);
    g.translate(pad,pad);
    function ring(color, width=1, blur=0, glow=color) {
      g.strokeStyle=color; g.lineWidth=width;
      g.shadowBlur=blur; g.shadowColor=glow;
      g.stroke(route.path); g.shadowBlur=0;
    }
    function dot(x,y,radius,color) {
      g.fillStyle=color; g.beginPath(); g.arc(x,y,radius,0,tau); g.fill();
    }
    function halo(x,y,size,rgb,alpha) {
      const grad=g.createRadialGradient(x,y,0,x,y,size);
      grad.addColorStop(0,'rgba('+rgb+','+alpha+')');
      grad.addColorStop(1,'rgba('+rgb+',0)');
      g.fillStyle=grad; g.fillRect(x-size,y-size,size*2,size*2);
    }
    const phase=time/7;
    if (id==="orbit") {
      for (const offset of [0,.5]) {
        const [x,y]=route.at(time/3.8+offset);
        g.shadowBlur=4; g.shadowColor=accent; dot(x,y,2,accent); g.shadowBlur=0;
      }
    } else if (id==="spectrum") {
      const grad=g.createConicGradient(phase*tau,w/2,h/2);
      ["#69b7ff","#b490ff","#ff80c8","#ffcb72","#85efbf","#69b7ff"].forEach((c,i)=>grad.addColorStop(i/5,c));
      ring(grad,1.6,3,"#b0a3ee");
    } else if (id==="soft") {
      const breath=.13+.72*(1+Math.sin(time*1.45))/2;
      const grad=g.createLinearGradient(0,0,w,h);
      grad.addColorStop(0,"rgba(75,173,255,"+breath+")");
      grad.addColorStop(.68,"rgba(126,201,255,"+breath*.32+")");
      grad.addColorStop(1,"rgba(155,168,255,.08)");
      ring(grad,1.8,7,"rgba(105,188,255,"+breath+")");
    } else if (id==="particles") {
      ring("rgba(112,177,204,.23)");
      const count=Math.min(220,Math.ceil(route.length*.64));
      for(let i=0;i<count;i++){
        const seed=Math.sin(i*127.1+8.3)*43758.5453;
        const age=(time*.53+seed-Math.floor(seed))%1;
        const drift=8*age*age;
        const [x,y,nx,ny]=route.at(i/count+time*.052+age*.023);
        dot(x+nx*drift,y+ny*drift,.65+.5*(1-age),
          "hsla("+((i/count*260+time*18)%360)+",88%,69%,"+(1-age*age)+")");
      }
    } else if (id==="nebula") {
      ring("rgba(159,160,224,.31)");
      for(let i=0;i<48;i++){
        const [x,y,nx,ny]=route.at(i/48+phase*.26);
        const swell=(1+Math.sin(i*.39+time*.7))/2;
        const rgb=["176,132,249","111,220,226","245,163,219"][Math.floor(i/6)%3];
        halo(x+nx*2,y+ny*2,5+7*swell,rgb,.15+.18*swell);
        if(i%2===0)dot(x+nx*2,y+ny*2,.8,"rgba(229,230,255,"+(.25+.65*swell)+")");
      }
    } else if (id==="neon") {
      const colors=["83,219,255","255,172,56","108,245,164","255,104,195"];
      colors.forEach((rgb,i)=>{
        const f=phase*.74+i/4;
        for(let k=0;k<10;k++){
          const [x,y]=route.at(f-k*.005);
          halo(x,y,5+(10-k)*.6,rgb,.26*(1-k/10));
          dot(x,y,1.5,"rgba("+rgb+","+(1-k/10)+")");
        }
        const [x,y]=route.at(f);dot(x,y,1.6,"#fff4ed");
      });
    }
  }

  function init(initial, save, enabled, saveEnabled) {
    let current=Object.hasOwn(effects,initial)?initial:"orbit";
    const grid=document.getElementById("borderChoices");
    const buttons=[];
    function showChoice() {
      document.getElementById("settingsBorderNow").textContent=effects[current][0];
      buttons.forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.effect===current)));
    }
    for(const [id,[name,description]] of Object.entries(effects)) {
      const b=document.createElement("button");
      b.type="button"; b.className="border-choice"; b.dataset.effect=id;
      const sample=document.createElement("span");sample.className="border-stage";sample.setAttribute("aria-hidden","true");
      const frame=document.createElement("span");frame.dataset.borderPreview=id;sample.append(frame);
      const title=document.createElement("strong");title.textContent=name;
      const detail=document.createElement("small");detail.textContent=description;
      b.append(sample,title,detail);grid.append(b);buttons.push(b);
      b.onclick=()=>{if(current===id)return;current=id;showChoice();save(id);wake();};
    }
    showChoice();

    const toggle=document.getElementById("borderEnabled");
    toggle.checked=enabled!==false;
    document.body.dataset.borderEnabled=String(toggle.checked);
    toggle.addEventListener("change",()=>{
      document.body.dataset.borderEnabled=String(toggle.checked);
      saveEnabled(toggle.checked);
      wake();
    });
    const entries=new Map(), visible=new Set();
    const navIndicator=document.getElementById("navIndicator");
    const reduced=matchMedia("(prefers-reduced-motion: reduce)");
    let request=0,last=-100;
    function wake(){if(!request && visible.size && toggle.checked && !document.hidden)request=requestAnimationFrame(tick);}
    function tick(now){
      request=0;
      if(document.hidden || !toggle.checked)return;
      if(reduced.matches || now-last>=32){
        last=now;
        for(const e of visible)paint(e,e.host.dataset.borderPreview||current,reduced.matches?1.5:now/1000);
      }
      if(!reduced.matches)wake();
    }
    function size(e) {
      const w=e.host.clientWidth,h=e.host.clientHeight;
      if(w<2 || h<2){e.route=null;return;}
      const style=getComputedStyle(e.host);
      const radius=parseFloat(style.borderTopLeftRadius)||3;
      const calendar=e.host.matches(calendars);
      const cut=Math.min(calendar && document.body.dataset.theme!=="light" ? 12 : parseFloat(style.getPropertyValue("--nav-cut"))||0,w/2,h/2);
      e.w=w;e.h=h;
      e.route=cut>0 ? cutPerimeter(w,h,cut) : perimeter(w,h,Math.max(1,Math.min(w/2,h/2,radius)));
      e.dpr=Math.min(window.devicePixelRatio||1,2);
      e.canvas.width=Math.ceil((w+pad*2)*e.dpr);e.canvas.height=Math.ceil((h+pad*2)*e.dpr);
      e.accent=getComputedStyle(e.canvas).color;
    }
    const resize=new ResizeObserver(changes=>{for(const {target} of changes){const e=entries.get(target);if(e)size(e);}wake();});
    const observer=new IntersectionObserver(changes=>{
      for(const {target,isIntersecting} of changes){const e=entries.get(target);if(e){if(isIntersecting)visible.add(e);else visible.delete(e);}}
      wake();
    });
    function sync(host){
      const old=entries.get(host);
      if(old && (!host.isConnected || !host.matches(selector) || old.canvas.parentElement!==host)){
        visible.delete(old);resize.unobserve(host);observer.unobserve(host);entries.delete(host);old.canvas.remove();
      }
      if(!host.isConnected || entries.has(host) || !host.matches(selector))return;
      const canvas=document.createElement("canvas");
      canvas.className="border-render";canvas.setAttribute("aria-hidden","true");
      if(host.matches(calendars)) canvas.classList.add("calendar-border-render");
      host.append(canvas);
      const e={host,canvas,ctx:canvas.getContext("2d")};entries.set(host,e);resize.observe(host);observer.observe(host);
    }
    document.querySelectorAll(selector).forEach(sync);
    new MutationObserver(changes=>{
      for(const change of changes){
        if(change.target===document.body && ["data-section","data-palette"].includes(change.attributeName)){
          for(const e of visible)size(e);wake();continue;
        }
        sync(change.target);
        if(navIndicator && change.attributeName==="class" && change.target.matches(".nav-item"))sync(navIndicator);
        for(const n of change.addedNodes)if(n.nodeType===1 && n.tagName!=="CANVAS"){sync(n);n.querySelectorAll(selector).forEach(sync);}
      }
      for(const host of entries.keys())if(!host.isConnected)sync(host);
    }).observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:["class","aria-pressed","aria-selected","data-section","data-palette"]});
    reduced.addEventListener("change",wake);document.addEventListener("visibilitychange",wake);
  }
  window.LingBorders={init};
})();
