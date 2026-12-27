// Общее для всех шаблонов: время слов, субтитры, концовка с закрепом, превью последним кадром, карта звуков.
const X=window.DATA,L=X.L,D=X.D,Z=X.slots,$=s=>document.querySelector(s),all=s=>[...document.querySelectorAll(s)];
const T=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])).replace(/\n/g,'<br>');
const nz=s=>String(s).normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/[^a-z0-9%$]/g,'');
const STOP=new Set('de do da dos das o a os as um uma e em no na nos nas por para que com se ao mais seu sua'.split(' '));
// время слова в строке: ищем любое значимое слово из key; не нашли — доля fr от длины строки
const w=(l,key,fr=.5)=>{const n=L[l];for(const k of String(key??'').split(/\s+/).map(nz)){if(!k||STOP.has(k))continue;const q=n.w.find(x=>nz(x[0])===k)||n.w.find(x=>k.length>3&&(nz(x[0]).startsWith(k.slice(0,Math.max(4,k.length-2)))));if(q)return q[1]}return n.a+(n.b-n.a)*fr};
const E=D-.5,A=L.map(l=>Math.max(0,l.a-.08)),SFX=[],fx=(t,k,v=.3)=>SFX.push([+Math.max(0,t).toFixed(3),k,v]);
document.documentElement.style.setProperty('--a',X.accent);document.documentElement.style.setProperty('--dim',X.dim||'#0a0c10');
const tl=gsap.timeline({paused:true});tl.set({},{},D);
const F=(s,a,b,t)=>tl.fromTo(s,a,{immediateRender:false,...b},t),
 show=(s,a,b)=>{tl.set(s,{opacity:1},a);if(b!=null)tl.set(s,{opacity:0},b)},hide=(s,t)=>tl.set(s,{opacity:0},t),
 shake=(s,t,n=16)=>F(s,{x:0},{x:n,duration:.045,yoyo:true,repeat:7},t),
 pop=(s,t,k='pop',o={})=>{tl.set(s,{opacity:0},0);F(s,{opacity:0,scale:.4,...o},{opacity:1,scale:1,x:0,y:0,duration:.26,ease:'back.out(1.7)'},t);if(k)fx(t,k,.22)},
 slam=(s,t,r=-8)=>{F(s,{opacity:0,scale:2.8,rotation:r-14},{opacity:1,scale:1,rotation:r,duration:.16,ease:'power4.in'},t-.04);fx(t+.1,'thud',.6)},
 bar=(s,t,k='thud')=>{tl.set(s,{x:-1300},0);F(s,{x:-1300},{x:0,duration:.24,ease:'power4.out'},t);fx(t+.06,k,.4)},
 cut=t=>fx(t-.1,'wh',.2);
// подгоняет размер шрифта, чтобы любой текст влез в рамку
const fit=(s,W,H,min=30)=>{(typeof s=='string'?all(s):[s]).forEach(e=>{e.style.maxWidth=W+'px';let f=parseFloat(getComputedStyle(e).fontSize),i=0;while(i++<70&&f>min&&(e.scrollWidth>W+1||e.offsetWidth>W+1||e.scrollHeight>H||e.offsetHeight>H)){f*=.96;e.style.fontSize=f+'px'}})};
const SUIT={s:'M50 5C58 22 95 42 95 64C95 78 84 84 74 84C65 84 58 80 54 73C55 84 58 90 66 95L34 95C42 90 45 84 46 73C42 80 35 84 26 84C16 84 5 78 5 64C5 42 42 22 50 5Z',h:'M50 90C10 60 5 42 5 29C5 13 17 6 28 6C38 6 46 12 50 21C54 12 62 6 72 6C83 6 95 13 95 29C95 42 90 60 50 90Z',d:'M50 3L88 50L50 97L12 50Z',c:'M50 6A21 21 0 0 1 67 40A21 21 0 1 1 56 71Q57 86 66 95H34Q43 86 44 71A21 21 0 1 1 33 40A21 21 0 0 1 50 6Z'};
const card=(id,v,s,x,y,W,p='')=>`<div class="card ${s=='s'||s=='c'?'':'r'}" id="${id}" style="left:${x}px;top:${y}px;width:${W}px;height:${W*1.4}px;${p}"><b style="font-size:${W*(v=='10'?.36:.44)}px">${v}</b><svg viewBox="0 0 100 100" fill="currentColor"><path d="${SUIT[s]}"/></svg></div>`;
const OKX={ok:c=>`<svg viewBox="0 0 100 100" width="150"><path d="M8 54L38 84L94 18" fill="none" stroke="${c}" stroke-width="15"/></svg>`,no:c=>`<svg viewBox="0 0 100 100" width="150"><path d="M12 12L88 88M88 12L12 88" fill="none" stroke="${c}" stroke-width="15"/></svg>`};
function finish(){const n=L.length-1,R=$('#root');
 R.insertAdjacentHTML('beforeend',`<div id="end"><div id="q">${T(X.question)}</div><div id="pin"><svg viewBox="0 0 24 24" fill="none" stroke="var(--a)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"><path d="M9 3h6l-1 7 4 4H6l4-4z M12 14v7"/></svg><div><b>COMENTÁRIO FIXADO</b><span id="pt">${T(X.pin)}</span></div></div></div>${X.badge?`<div id="badge">${T(X.badge)}</div>`:''}<div id="subs" class="sub${X.sub||0}"></div>`);
 if(X.thumb){$('#cover')?.remove();R.insertAdjacentHTML('beforeend','<div id="cover"><img src="thumb.jpg"></div>')}
 if(!$('#cover'))R.insertAdjacentHTML('beforeend',`<div id="cover"><img src="cover.jpg"><div class="sh"></div><div class="c1" id="c1">${T(X.cover)}</div></div>`);
 R.append($('#cover'));if($('#c1'))fit('#c1',960,900,70);if($('#badge'))fit('#badge',X.tag?600:940,80,24);fit('#q',960,460,56);fit('#pt',700,120,28);
 F('#end',{opacity:0,scale:1.12},{opacity:1,scale:1,duration:.22,ease:'power3.out'},A[n]);cut(A[n]);
 const cm=w(n,'comentários comenta comente escreva',.75)-.45;tl.set('#pin',{x:-1200},0);F('#pin',{x:-1200},{x:0,duration:.35,ease:'power3.out'},cm);fx(cm+.05,'wh',.2);fx(cm+.33,'pop',.2);
 tl.set('#cover',{opacity:1},E);
 // фон всё время в движении: на каждом плане медленный наезд или отъезд, первый план — быстрый
 (X.B||[0]).forEach((a,i,b)=>{const e=i+1<b.length?b[i+1]:D,q=i%2;F('#bg',{scale:q?1.1:i?1.01:1.22},{scale:q?1.01:i?1.1:1.04,duration:Math.max(.1,e-a-.01),ease:i?'none':'power2.out'},a)});
 const on=(s,t)=>X.sub==1?tl.set(s,{backgroundColor:X.accent,color:'#101214'},t):X.sub==2?tl.set(s,{color:X.accent,scale:1.05},t):tl.set(s,{color:X.accent},t),off=(s,t)=>tl.set(s,{color:'#fff',backgroundColor:'rgba(0,0,0,0)',scale:1},t),en=/[,:;?.!]$/;
 L.forEach((l,i)=>{const W=l.w,ch=[];let q=[];W.forEach((x,z)=>{q.push(x);if(en.test(x[0])&&q.length>1||q.length>=(W[z+1]&&en.test(W[z+1][0])?6:5)){ch.push(q);q=[]}});if(q.length)(q.length==1&&ch.length?ch[ch.length-1].push(...q):ch.push(q));
 const nx=i<n?Math.min(L[i+1].a,l.b+.5):E;ch.forEach((g,j)=>{const a=g[0][1],b=j<ch.length-1?ch[j+1][0][1]:nx;const d=document.createElement('div');d.className='ph';$('#subs').append(d);const S=g.map((x,k)=>{if(k)d.append(' ');const s=document.createElement('span');s.textContent=k==g.length-1?x[0].replace(/[:,.;]$/,''):x[0];d.append(s);return s});fit(d,960,300,48);
 tl.set(d,{opacity:1},a).set(d,{opacity:0},b);S.forEach((s,k)=>{on(s,g[k][1]);if(k<S.length-1)off(s,g[k+1][1])})})});
 window.SFX=SFX;window.__ready=true}
window.__frame=async(t,src)=>{const b=$('#bg');if(src&&b.getAttribute('src')!=src){b.src=src;await b.decode().catch(()=>{})}tl.seek(t,false);return 1};
Promise.all([document.fonts.load('50px AB'),document.fonts.load('600 50px BW')]).then(()=>{try{scene();finish()}catch(e){window.__err=String(e&&e.stack||e)}});
